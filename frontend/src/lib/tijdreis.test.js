import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

// Ronde 34 nr. 4: scripts/tijdreis.mjs verschuift de klok, maar een vaste datum blijft vast.
test('tijdreis: Date.now en new Date() schuiven op, vaste datums niet', () => {
  const pre = fileURLToPath(new URL('../../scripts/tijdreis.mjs', import.meta.url))
  const code = 'console.log(JSON.stringify([Date.now(), new Date().getTime(), new Date(0).getTime(), new Date(2026, 0, 1).getFullYear()]))'
  const r = spawnSync(process.execPath, ['--import', pre, '-e', code], { env: { ...process.env, TIJDREIS_DAGEN: '10' }, encoding: 'utf8' })
  assert.equal(r.status, 0, r.stderr)
  const [now, nieuw, nul, jaar] = JSON.parse(r.stdout)
  const dag = 86400000
  const echt = performance.timeOrigin + performance.now() // ook juist als deze test zelf in een tijdreis draait
  assert.ok(Math.abs(now - echt - 10 * dag) < 60000)
  assert.ok(Math.abs(nieuw - echt - 10 * dag) < 60000)
  assert.equal(nul, 0)
  assert.equal(jaar, 2026)
})
