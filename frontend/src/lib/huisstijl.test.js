import { test } from 'node:test'
import assert from 'node:assert/strict'
import { hexToRgb, rgbToHex, PALET } from './huisstijl.js'

test('huisstijl: hex en rgb heen en terug', () => {
  assert.equal(hexToRgb('#1E90FF'), '30, 144, 255')
  assert.equal(hexToRgb('#12345'), null)
  assert.equal(hexToRgb('rood'), null)
  assert.equal(rgbToHex([30, 144, 255]), '#1e90ff')
  assert.equal(rgbToHex([300, -4, 'x']), '#ff0000')
  for (const c of PALET) assert.equal(rgbToHex(hexToRgb(c).split(', ')), c)
})
