import assert from 'node:assert/strict';
import { test } from 'node:test';
import { typeScriptProblem } from '../scripts/check-node.mjs';

test('MAG-209: a Node without TypeScript support is named before the tests crash', () => {
  const msg = typeScriptProblem({ typescript: false }, 'v22.22.1');
  assert.ok(msg, 'a Node without TypeScript must be reported');
  assert.match(msg, /v22\.22\.1/);
  assert.match(msg, /22\.12/);
  assert.match(msg, /node22\/bin/);
});

test('MAG-209: a Node with TypeScript support passes the preflight', () => {
  assert.equal(typeScriptProblem({ typescript: 'strip' }, 'v22.23.3'), null);
  assert.equal(typeScriptProblem({ typescript: 'transform' }, 'v22.12.0'), null);
});

// Without the flag, Node 22.12 (the CI version) reports typescript=false too; the flag is what
// enables it. So the preflight must run under the same flag as the tests.
test('MAG-209: npm test runs the preflight with the flag that enables TypeScript', async () => {
  const { readFile } = await import('node:fs/promises');
  const pkg = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
  assert.match(pkg.scripts.test, /^node --experimental-strip-types scripts\/check-node\.mjs/);
});

test('MAG-209: a Node with the flag runs the preflight and exits 0', async () => {
  const { execFileSync } = await import('node:child_process');
  const out = execFileSync(process.execPath,
    ['--experimental-strip-types', new URL('../scripts/check-node.mjs', import.meta.url).pathname],
    { encoding: 'utf8' });
  assert.equal(out, '');
});
