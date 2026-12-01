// Tests voor tags.js: npm test (node --test).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hasTag, onlyTags, parseQuery, serviceMatches } from './tags.js'

const plex = { id: 1, name: 'Plex', url: 'http://plex', tags: ['media', 'Film'] }
const nas = { id: 2, name: 'NAS', description: 'opslag', tags: ['opslag'] }
const kaal = { id: 3, name: 'Kaal' }

test('zoekterm splitsen in tags en tekst', () => {
  assert.deepEqual(parseQuery('  #Media plex '), { tags: ['media'], text: 'plex' })
  assert.deepEqual(parseQuery('#'), { tags: [], text: '' })
  assert.deepEqual(parseQuery(''), { tags: [], text: '' })
  assert.equal(onlyTags('#media #film'), true)
  assert.equal(onlyTags('#media plex'), false)
  assert.equal(onlyTags('plex'), false)
  assert.equal(onlyTags('#'), false)
})

test('#tag vindt de tegels met die tag, ook tijdens het typen', () => {
  assert.equal(serviceMatches(plex, '#media'), true)
  assert.equal(serviceMatches(plex, '#MED'), true)
  assert.equal(serviceMatches(plex, '#film'), true)
  assert.equal(serviceMatches(nas, '#media'), false)
  assert.equal(serviceMatches(kaal, '#media'), false)
  assert.equal(hasTag(null, 'x'), false)
})

test('meer tags: allemaal; met tekst erbij: beide', () => {
  assert.equal(serviceMatches(plex, '#media #film'), true)
  assert.equal(serviceMatches(plex, '#media #opslag'), false)
  assert.equal(serviceMatches(plex, '#media plex'), true)
  assert.equal(serviceMatches(plex, '#media nas'), false)
  assert.equal(serviceMatches(nas, '#opslag', []), true)
})

test('gewone tekst zoekt ook in de tags, en ids van de server tellen mee', () => {
  assert.equal(serviceMatches(plex, 'film'), true)
  assert.equal(serviceMatches(nas, 'opslag'), true)
  assert.equal(serviceMatches(kaal, 'iets', [3]), true)
  assert.equal(serviceMatches(kaal, '#x', [3]), false)
  assert.equal(serviceMatches(kaal, ''), false)
})
