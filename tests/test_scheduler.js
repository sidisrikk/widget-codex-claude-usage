// Execute the production QML JavaScript, with only Qt objects and time mocked.
const { registerCoreTests } = require('./scheduler_core_tests');
const { registerProviderTests } = require('./scheduler_provider_tests');

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

registerCoreTests(test);
registerProviderTests(test);

for (const [name, fn] of tests) { fn(); console.log(`PASS ${name}`); }
console.log(`${tests.length} focused scheduler tests passed (production functions/handlers).`);
