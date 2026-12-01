// Tests voor icons.js (ronde 16 nr. 7): npm test (node --test).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { iconIsMono, iconUrl } from './icons.js'

const DASH = 'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons'

test('leeg', () => {
  assert.equal(iconUrl(''), null)
  assert.equal(iconUrl(null), null)
  assert.equal(iconUrl(undefined), null)
})

test('adressen en paden blijven zoals ze zijn', () => {
  assert.equal(iconUrl('https://x.example/i.png'), 'https://x.example/i.png')
  assert.equal(iconUrl('HTTP://x.example/i.svg'), 'HTTP://x.example/i.svg')
  assert.equal(iconUrl('  /icons/eigen.png '), '/icons/eigen.png')
})

test('protocol-relatief is geen pad op dit dashboard', () => {
  assert.equal(iconUrl('//evil.example/x.png'), null)
  assert.equal(iconUrl('/\\evil.example/x.png'), null)
})

test('mdi-, si- en sh-', () => {
  assert.equal(iconUrl('mdi-nas'), 'https://cdn.jsdelivr.net/npm/@mdi/svg/svg/nas.svg')
  assert.equal(iconUrl('si-proxmox'), 'https://cdn.jsdelivr.net/npm/simple-icons/icons/proxmox.svg')
  assert.equal(iconUrl('sh-jellyfin'), 'https://cdn.jsdelivr.net/gh/selfhst/icons/png/jellyfin.png')
  assert.equal(iconUrl('sh-jellyfin.png'), 'https://cdn.jsdelivr.net/gh/selfhst/icons/png/jellyfin.png')
  assert.equal(iconUrl('sh-jellyfin.svg'), 'https://cdn.jsdelivr.net/gh/selfhst/icons/svg/jellyfin.svg')
})

test('dashboard-icons, met of zonder extensie', () => {
  assert.equal(iconUrl('plex'), `${DASH}/png/plex.png`)
  assert.equal(iconUrl('plex.png'), `${DASH}/png/plex.png`)
  assert.equal(iconUrl('plex.svg'), `${DASH}/svg/plex.svg`)
  assert.equal(iconUrl('home-assistant.webp'), `${DASH}/webp/home-assistant.webp`)
})

test('mono: alleen mdi en si', () => {
  assert.equal(iconIsMono('mdi-nas'), true)
  assert.equal(iconIsMono(' si-proxmox'), true)
  assert.equal(iconIsMono('sh-jellyfin'), false)
  assert.equal(iconIsMono('plex'), false)
  assert.equal(iconIsMono(''), false)
  assert.equal(iconIsMono(null), false)
})
