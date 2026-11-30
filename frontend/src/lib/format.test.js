// Tests voor format.js: npm test (node --test).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cellColor } from './format.js'

test('kleur van een cel: alleen #rrggbb', () => {
  assert.equal(cellColor({ v: 'Sonarr', color: '#5ec8ff' }), '#5ec8ff')
  assert.equal(cellColor({ color: '#ABCDEF' }), '#ABCDEF')
  for (const bad of ['red', '#fff', '#5ec8ff;background:url(x)', 'url(https://x/y.png)', 'expression(alert(1))', 12, null]) {
    assert.equal(cellColor({ color: bad }), null, String(bad))
  }
  assert.equal(cellColor({ v: 'x' }), null)
  assert.equal(cellColor(null), null)
  assert.equal(cellColor('#5ec8ff'), null)
})
