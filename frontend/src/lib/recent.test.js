import { test } from 'node:test'
import assert from 'node:assert/strict'
import { addRecent, clearRecent, loadRecent, saveRecent, KEY } from './recent.js'

test('nieuwste eerst, geen dubbels, hoogstens vijf', () => {
  let l = []
  for (const q of ['nas', 'plex', 'NAS ', 'a1', 'a2', 'a3', 'a4']) l = addRecent(l, q)
  assert.deepEqual(l, ['a4', 'a3', 'a2', 'a1', 'NAS'])
})

test('te kort of web-zoekopdracht: niet bewaard', () => {
  assert.deepEqual(addRecent(['x1'], ' a '), ['x1'])
  assert.deepEqual(addRecent(['x1'], '?wat is dns'), ['x1'])
})

test('opslag kapot of afwezig: lege lijst, geen fout', () => {
  const kapot = { getItem: () => { throw new Error('geblokkeerd') }, setItem: () => { throw new Error('vol') } }
  assert.deepEqual(loadRecent(kapot), [])
  saveRecent(['nas'], kapot)
  assert.deepEqual(loadRecent(undefined), [])
  const m = new Map()
  const store = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) }
  saveRecent(['nas', 'plex'], store)
  assert.equal(m.get(KEY), '["nas","plex"]')
  assert.deepEqual(loadRecent(store), ['nas', 'plex'])
  m.set(KEY, '{"geen":"lijst"}')
  assert.deepEqual(loadRecent(store), [])
})

test('wissen: lege lijst en niets meer in de opslag, ook als de opslag kapot is', () => {
  const m = new Map([[KEY, '["nas"]']])
  const store = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) }
  assert.deepEqual(clearRecent(store), [])
  assert.deepEqual(loadRecent(store), [])
  assert.deepEqual(clearRecent({ removeItem: () => { throw new Error('geblokkeerd') } }), [])
})
