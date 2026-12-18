import test from 'node:test';
import assert from 'node:assert/strict';
import { senderLosses, silenceText, silenceTone, splitDormant } from '../src/helpers/ingest.ts';

test('silenceText speaks in the right unit', () => {
  assert.equal(silenceText(null), '–');
  assert.equal(silenceText(0.3), '<1 min');
  assert.equal(silenceText(12.4), '12 min');
  assert.equal(silenceText(180), '3 h');
  assert.equal(silenceText(3000), '2 d');
});

test('recent traffic is ok, fresh silence warns, long silence after activity is bad', () => {
  assert.equal(silenceTone(2, 5), 'ok');
  assert.equal(silenceTone(30, 4), 'warn');
  assert.equal(silenceTone(120, 4), 'bad');
});

test('an already idle project is neutral, not an alarm', () => {
  assert.equal(silenceTone(500, 0), 'neutral');
  assert.equal(silenceTone(null, 0), 'neutral');
});

test('projects silent for over a week are set apart, never-sent ones stay listed', () => {
  const { active, dormant } = splitDormant([
    { id: 'a', silence_minutes: 5 },
    { id: 'b', silence_minutes: 125808 },
    { id: 'c', silence_minutes: null },
  ]);
  assert.deepEqual(active.map((p) => p.id), ['a', 'c']);
  assert.deepEqual(dormant.map((p) => p.id), ['b']);
});

test('senderLosses says only what was lost, and lost spans outrank waiting ones', () => {
  assert.equal(senderLosses(null), null);
  assert.equal(senderLosses({ not_delivered: 0, rejected: 0, pending: 0 }), null);
  assert.deepEqual(senderLosses({ not_delivered: 0, rejected: 0, pending: 4 }), { parts: [['{n} en espera', 4]], tone: 'warn' });
  assert.deepEqual(senderLosses({ not_delivered: 6, rejected: 0, pending: 4 }),
    { parts: [['{n} sin entregar', 6], ['{n} en espera', 4]], tone: 'bad' });
  assert.equal(senderLosses({ not_delivered: 0, rejected: 2, pending: 0 })?.tone, 'bad');
});
