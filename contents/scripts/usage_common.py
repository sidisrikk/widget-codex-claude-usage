"""
usage_common.py - Shared helpers for the Codex, Claude and Antigravity usage fetchers.
Stdlib only; each fetcher prints exactly one finite JSON object via run().
"""

import os
import sys
import json
import time
import socket
import tempfile
import urllib.parse
import urllib.request
import urllib.error
import ssl
import math
import http.client
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from usage_windows import (  # noqa: E402,F401
    ensure_window_tags,
    format_relative_time,
    format_time_left,
    number,
    valid_reset,
    valid_window,
    valid_windows_snapshot,
    window_entry,
    window_tag,
    windows_snapshot,
)


def parse_iso_time(iso_str):
    try:
        # Handles 2026-10-05T04:21:09.385270Z
        clean_iso = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_iso)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    expired_message: str
    denied_message: str


def load_json_cache(path, validator=valid_windows_snapshot, migrate=None):
    """Load, optionally migrate, enforce finite JSON, and validate a cached snapshot."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if migrate is not None:
            data = migrate(data)
            if data is None:
                return None
        ensure_window_tags(data)
        json.dumps(data, allow_nan=False)
        return data if validator(data) else None
    except Exception:
        return None


def write_json_atomic(path, data):
    """Write a cache file via fsynced temporary file and atomic replace; warn on stderr."""
    temporary_path = None
    try:
        cache_directory = os.path.dirname(path) or "."
        os.makedirs(cache_directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=cache_directory,
                prefix=f".{os.path.basename(path)}.", suffix=".tmp",
                delete=False) as f:
            temporary_path = f.name
            json.dump(data, f, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    except Exception as e:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
        sys.stderr.write(f"Warning: Failed to write cache: {e}\n")


def parse_retry_after(value):
    """Return finite nonnegative seconds, or None for an invalid header."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        if value.isascii() and value.isdigit():
            seconds = int(value)
            return seconds if math.isfinite(seconds) else None
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, math.ceil(dt.timestamp() - time.time()))
    except (ValueError, TypeError, OverflowError):
        return None


def failure(cached, status, message, retryable=False, retry_after=None):
    result = dict(cached) if cached else {"updated_at": None, "updated_formatted": None}
    result.update(status=status, error_message=message, cached=bool(cached),
                  has_data=bool(cached), retryable=retryable,
                  retry_after_seconds=retry_after, attempted_at=int(time.time()))
    return result


def _has_ipv4_default_route(path="/proc/net/route"):
    try:
        with open(path, "r", encoding="utf-8") as f:
            next(f, None)
            for line in f:
                fields = line.split()
                if len(fields) >= 8:
                    iface, dest, flags, mask = fields[0], fields[1], int(fields[3], 16), fields[7]
                    if iface != "lo" and dest == "00000000" and mask == "00000000" and (flags & 1):
                        return True
        return False
    except (OSError, ValueError):
        return None


def _has_ipv6_default_route(path="/proc/net/ipv6_route"):
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                fields = line.split()
                if len(fields) >= 10:
                    dest, prefix, flags, iface = fields[0], fields[1], int(fields[8], 16), fields[9]
                    if iface != "lo" and dest == "0" * 32 and prefix == "00" and (flags & 1):
                        return True
        return False
    except (OSError, ValueError):
        return None


def has_default_route(ipv4_path="/proc/net/route", ipv6_path="/proc/net/ipv6_route"):
    """Return True if a non-loopback IPv4/IPv6 default route exists, False if none, None if unreadable."""
    v4 = _has_ipv4_default_route(ipv4_path)
    v6 = _has_ipv6_default_route(ipv6_path)
    if v4 is None and v6 is None:
        return None
    return bool(v4 or v6)


def ensure_online(host, port=443, timeout=3.0):
    """Fail fast with OSError when offline so providers return 'offline' before HTTP or CLI calls."""
    proxies = urllib.request.getproxies()
    proxy_url = (proxies.get("https") or proxies.get("all")) if not urllib.request.proxy_bypass(host) else None
    if proxy_url:
        parsed = urllib.parse.urlparse(proxy_url)
        probe_host = parsed.hostname
        probe_port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if probe_host:
            if probe_host not in ("localhost", "127.0.0.1", "::1") and has_default_route() is False:
                raise OSError("No default network route")
            with socket.create_connection((probe_host, probe_port), timeout=timeout):
                return
    if has_default_route() is False:
        raise OSError("No default network route")
    with socket.create_connection((host, port), timeout=timeout):
        return


def request_json(url, headers, ctx, timeout):
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    json.dumps(data, allow_nan=False)
    return data


def execute(load_cache, fetch_result, expired_message, denied_message):
    """Classify failures and return one JSON-serializable result dict."""
    cached = None
    try:
        cached = load_cache()
        result = fetch_result(cached)
    except urllib.error.HTTPError as e:
        retryable = e.code in (408, 429) or 500 <= e.code <= 599
        retry_after = parse_retry_after(e.headers.get("Retry-After")) if e.code == 429 and e.headers else None
        message = f"HTTP Error {e.code}"
        if e.code == 401:
            message = expired_message
        elif e.code == 403:
            message = denied_message
        status = "auth_expired" if e.code == 401 else "auth_error" if e.code == 403 else "error"
        result = failure(cached, status, message, retryable, retry_after)
    except (http.client.IncompleteRead, ssl.SSLEOFError):
        result = failure(cached, "offline", "Network connection interrupted.", True)
    except (ssl.SSLError, ssl.CertificateError):
        result = failure(cached, "error", "TLS verification failed.")
    except urllib.error.URLError as e:
        permanent = (isinstance(e.reason, (ssl.SSLError, ssl.CertificateError))
                     and not isinstance(e.reason, ssl.SSLEOFError))
        result = failure(cached, "error" if permanent else "offline",
                         "TLS verification failed." if permanent else "Network unreachable.", not permanent)
    except (TimeoutError, ConnectionError, OSError):
        result = failure(cached, "offline", "Network unreachable or timed out.", True)
    except Exception:
        result = failure(cached, "error", "Invalid response or unexpected fetch failure.")
    return result


def run(load_cache, fetch_result, expired_message, denied_message):
    """Classify failures and print one JSON result for the frontend."""
    result = execute(load_cache, fetch_result, expired_message, denied_message)
    print(json.dumps(result, allow_nan=False))


def execute_provider(spec, fetch_result, load_cache=None):
    return execute(load_cache or (lambda: None), fetch_result,
                   spec.expired_message, spec.denied_message)


def run_provider(spec, load_cache, fetch_result):
    run(load_cache, fetch_result, spec.expired_message, spec.denied_message)
