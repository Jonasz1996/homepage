import { test } from 'node:test'
import assert from 'node:assert/strict'
import { liveLevel, withLive } from './livestatus.js'
import nl from './i18n/nl.json' with { type: 'json' }
import { useDict } from './i18n.js'

// De verwachte teksten hieronder zijn Nederlands.
useDict('nl', nl)

const zbxBad = { level: 'err', hosts: [{ name: 'nas', level: 'err', down: true, problems: [] }] }
const cfOk = { fields: [{ label: 'status', value: 'gezond', level: 'ok' }] }
const cfDown = { fields: [{ label: 'status', value: 'down', level: 'err' }] }

test('geen bron: niets', () => {
  assert.equal(liveLevel({ type: 'http' }, null, null), null)
  assert.equal(liveLevel({ type: 'http' }, null, cfDown), null) // alleen tegels van ClusterForge
})

test('Zabbix rood wint van ClusterForge groen', () => {
  const l = liveLevel({ type: 'clusterforge' }, zbxBad, cfOk)
  assert.equal(l.level, 'err')
  assert.equal(l.bron, 'Zabbix')
  assert.match(l.why, /nas onbereikbaar/)
})

test('ClusterForge alleen', () => {
  assert.deepEqual(liveLevel({ type: 'clusterforge' }, null, cfDown), { level: 'err', bron: 'ClusterForge', why: 'down' })
  assert.equal(liveLevel({ type: 'clusterforge' }, null, { fields: [{ label: 'status', value: 'x', level: 'warn' }] }), null)
})

test('kleur van de tegel', () => {
  assert.equal(withLive(null, { level: 'ok' }), 'up')
  assert.equal(withLive('unknown', { level: 'err' }), 'down')
  assert.equal(withLive('up', { level: 'err' }), 'down')
  assert.equal(withLive('down', { level: 'ok' }), 'down') // eigen check down blijft down
  assert.equal(withLive('maint', { level: 'err' }), 'maint')
  assert.equal(withLive('up', null), 'up')
})
