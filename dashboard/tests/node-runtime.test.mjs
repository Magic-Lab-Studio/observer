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
