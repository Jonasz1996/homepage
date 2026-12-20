import { test } from 'node:test'
import assert from 'node:assert/strict'
import { statusChanges } from './announce.js'
import nl from './i18n/nl.json' with { type: 'json' }
import { useDict } from './i18n.js'

// De verwachte teksten hieronder zijn Nederlands.
useDict('nl', nl)

const names = { 1: 'NAS', 2: 'Plex', 3: 'Wiki', 4: 'A', 5: 'B', 6: 'C' }

test('eerste keer laden: niets', () => {
  assert.equal(statusChanges({}, { 1: { status: 'down' } }, names), '')
})

test('down en weer bereikbaar', () => {
  const prev = { 1: { status: 'up' }, 2: { status: 'down' }, 3: { status: 'up' } }
  const next = { 1: { status: 'down' }, 2: { status: 'up' }, 3: { status: 'up' } }
  assert.equal(statusChanges(prev, next, names), 'NAS is down. Plex werkt weer.')
})

test('gepauzeerd of in onderhoud telt niet, veel tegels samengevat', () => {
  const prev = { 1: { status: 'up' }, 2: { status: 'up' } }
  assert.equal(statusChanges(prev, { 1: { status: 'down', paused: true }, 2: { status: 'down', maintenance_until: 'x' } }, names), '')
  const up = Object.fromEntries([1, 2, 3, 4, 5].map((i) => [i, { status: 'up' }]))
  const down = Object.fromEntries([1, 2, 3, 4, 5].map((i) => [i, { status: 'down' }]))
  assert.equal(statusChanges(up, down, names), 'NAS, Plex, Wiki en 2 meer zijn down.')
})
