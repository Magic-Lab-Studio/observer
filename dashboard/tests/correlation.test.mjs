import test from 'node:test';
import assert from 'node:assert/strict';
import { listFilters, pairRows, tracesHref, versionSummary, withListFilters } from '../src/helpers/correlation.ts';

const FULL = '4f2c9a81d0b3e5f67a8c9d0e1f2a3b4c5d6e7f80';

test('pairRows keeps the backend order, one row per value, and cuts only a long commit hash', () => {
  const rows = pairRows({ 'observer.build': ['9e8d7c6'], zeta: ['z'], 'vcs.commit': [FULL], job_id: ['job-1', 'job-2'] });
  assert.deepEqual(rows.map((r) => [r.key, r.value, r.display]), [
    ['job_id', 'job-1', 'job-1'],
    ['job_id', 'job-2', 'job-2'],
    ['vcs.commit', FULL, FULL.slice(0, 12)],
    ['observer.build', '9e8d7c6', '9e8d7c6'],
    ['zeta', 'z', 'z'],
  ]);
  assert.equal(rows[0].label, 'Trabajo');
  assert.equal(rows[4].label, 'zeta');
});

test('pairRows tolerates missing, malformed and empty values', () => {
  assert.deepEqual(pairRows(undefined), []);
  assert.deepEqual(pairRows(null), []);
  assert.deepEqual(pairRows({ job_id: 'not a list', run_id: ['', 3, 'r-1'] }).map((r) => r.value), ['r-1']);
});

test('tracesHref encodes the value', () => {
  assert.equal(tracesHref('correlation_id', 'job 1&x'), '/traces?correlation_id=job+1%26x');
  assert.equal(tracesHref('version', 'main'), '/traces?version=main');
});

test('the list filters round-trip through the URL and keep unrelated params', () => {
  assert.deepEqual(listFilters('?correlation_id=%20job-1%20&other=1'), { correlation_id: 'job-1', version: '' });
  assert.equal(withListFilters('other=1&version=old', { correlation_id: 'job-1', version: ' ' }), 'other=1&correlation_id=job-1');
  assert.equal(withListFilters('', { correlation_id: '', version: '' }), '');
});

test('versionSummary prefers the commit, then the service version, then the branch, never the build', () => {
  assert.equal(versionSummary({ 'vcs.commit': [FULL], 'service.version': ['1.2'] }), FULL.slice(0, 7));
  assert.equal(versionSummary({ 'service.version': ['1.2'], 'vcs.branch': ['main'] }), '1.2');
  assert.equal(versionSummary({ 'vcs.branch': ['main'], 'observer.build': ['9e8d7c6'] }), 'main');
  assert.equal(versionSummary({ 'observer.build': ['9e8d7c6'] }), '');
  assert.equal(versionSummary(undefined), '');
});
