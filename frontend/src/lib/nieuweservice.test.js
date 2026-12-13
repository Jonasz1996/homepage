// Tests voor de knop "opruimen…" bij een tegel: npm test (node --test).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { inZone } from './nieuweservice.js'

test('alleen <label>.<domein>', () => {
  assert.equal(inZone('https://jellyfin.example.com', 'example.com'), true)
  assert.equal(inZone('http://Jellyfin.Example.com:8096/web/', 'example.com'), true)
  assert.equal(inZone('https://example.com', 'example.com'), false)
  assert.equal(inZone('https://a.b.example.com', 'example.com'), false)
  assert.equal(inZone('https://x.example.org', 'example.com'), false)
  assert.equal(inZone('https://192.168.40.5:8006', 'example.com'), false)
  assert.equal(inZone('https://-x.example.com', 'example.com'), false)
  assert.equal(inZone('geen url', 'example.com'), false)
  assert.equal(inZone('https://jellyfin.example.com', null), false)
})
