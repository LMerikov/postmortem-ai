import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  clockSeconds, elapsedLabel, evidenceLines, incidentCode, logsPlot, parseRootCause, timelinePlot,
} from './incident.js'

test('catalog codes are stable and use a placeholder when there is no hex', () => {
  assert.equal(incidentCode('3ea533b4-0012'), '3EA5')
  assert.equal(incidentCode(null), '0000')
  assert.equal(incidentCode('?!'), '0000')
})

test('UTC-looking and wall-clock timestamps produce seconds; missing times stay unknown', () => {
  assert.equal(clockSeconds('2026-12-01T14:32:10Z'), 52330)
  assert.equal(clockSeconds('8:02'), 28920)
  assert.equal(clockSeconds('not recorded'), null)
  assert.equal(elapsedLabel(null, 0), null)
})

test('elapsed label crosses midnight without moving backwards', () => {
  assert.equal(elapsedLabel(clockSeconds('00:00:10'), clockSeconds('23:58:00')), 'T+00:02:10')
  assert.equal(elapsedLabel(0, 0), 'T+00:00:00')
})

test('timeline marks only the first failure and separates simultaneous entries', () => {
  const timeline = timelinePlot([
    { time: '23:58:00', type: 'detection' },
    { time: '23:58:00', type: 'ERROR' },
    { time: '00:01:00', type: 'critical' },
  ], 12)

  assert.equal(timeline.first, clockSeconds('23:58:00'))
  assert.deepEqual(timeline.marks.map(({ label, tone }) => [label, tone]), [
    ['1', 'event'], ['2', 'fail'], ['3', 'event'],
  ])
  const [start, simultaneous, finish] = timeline.marks.map(({ bin }) => bin)
  assert.ok(start < simultaneous && simultaneous < finish)
  assert.equal(timeline.values[finish], 1)
})

test('log bins keep the highest severity and ignore whitespace-only lines', () => {
  const plot = logsPlot('INFO queued\n\nERROR worker stopped\n  \nWARN retry later', 1)
  assert.deepEqual(plot, { values: [0.82], marks: [], lines: 3, errors: 1, warnings: 1 })
  assert.deepEqual(logsPlot(' \n\t ', 2), { values: [0, 0], marks: [], lines: 0, errors: 0, warnings: 0 })
})

test('labelled root-cause excerpts normalize labels in English and Spanish', () => {
  assert.deepEqual(parseRootCause('TRIGGER INICIAL: Queue stalled\nCascada: Backlog grew\nEVIDENCE: Retry paused\nConclusión: Recover gradually'), [
    { key: 'trigger', body: 'Queue stalled' },
    { key: 'cascade', body: 'Backlog grew' },
    { key: 'evidence', body: 'Retry paused' },
    { key: 'conclusion', body: 'Recover gradually' },
  ])
  assert.equal(parseRootCause('A plain-text explanation.'), null)
  assert.equal(parseRootCause('TRIGGER:'), null)
})

test('evidence supports JSON arrays and bracket-prefixed excerpts without guessing plain prose', () => {
  assert.deepEqual(evidenceLines('[" first ", "", "second"]'), ['first', 'second'])
  assert.deepEqual(evidenceLines('[08:00] first; [08:01] second;'), ['[08:00] first', '[08:01] second'])
  assert.deepEqual(evidenceLines('Only prose; not separate log entries.'), [])
})
