// Tests voor tags.js: npm test (node --test).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hasTag, onlyTags, parseQuery, pickTag, serviceMatches, tagSuggestions } from './tags.js'

const plex = { id: 1, name: 'Plex', url: 'http://plex', tags: ['media', 'Film'] }
const nas = { id: 2, name: 'NAS', description: 'opslag', tags: ['opslag'] }
const kaal = { id: 3, name: 'Kaal' }

test('zoekterm splitsen in tags en tekst', () => {
  assert.deepEqual(parseQuery('  #Media plex '), { tags: ['media'], not: [], text: 'plex' })
  assert.deepEqual(parseQuery('#'), { tags: [], not: [], text: '' })
  assert.deepEqual(parseQuery(''), { tags: [], not: [], text: '' })
  assert.deepEqual(parseQuery('#media -#Test -#'), { tags: ['media'], not: ['test'], text: '' })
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

test('alle tags met hun aantal, en aanvullen na #', async () => {
  const { allTags, pickTag, tagSuggestions } = await import('./tags.js')
  const svcs = [plex, nas, kaal, { id: 4, name: 'Jelly', tags: ['Media'] }]
  assert.deepEqual(allTags(svcs), [{ tag: 'media', n: 2 }, { tag: 'Film', n: 1 }, { tag: 'opslag', n: 1 }])
  assert.deepEqual(tagSuggestions(svcs, '#').map((t) => t.tag), ['media', 'Film', 'opslag'])
  assert.deepEqual(tagSuggestions(svcs, '#o').map((t) => t.tag), ['opslag'])
  assert.deepEqual(tagSuggestions(svcs, '#media #').map((t) => t.tag), ['Film', 'opslag'])
  assert.deepEqual(tagSuggestions(svcs, '#media '), [])
  assert.deepEqual(tagSuggestions(svcs, 'plex'), [])
  assert.deepEqual(tagSuggestions(svcs, ''), [])
  assert.equal(pickTag('#', 'media'), '#media ')
  assert.equal(pickTag('plex #fi', 'Film'), 'plex #film ')
})

test('een tag met een spatie: #media_server', async () => {
  const { pickTag, tagKey, tagSuggestions } = await import('./tags.js')
  const svc = { id: 9, name: 'Emby', tags: ['Media server', 'kelder'] }
  assert.equal(tagKey('Media  server'), 'media_server')
  assert.equal(serviceMatches(svc, '#media_server'), true)
  assert.equal(serviceMatches(svc, '#media_s'), true)
  assert.equal(serviceMatches(svc, 'media_server'), true)
  assert.deepEqual(tagSuggestions([svc], '#me').map((t) => t.tag), ['Media server'])
  assert.equal(pickTag('#me', 'Media server'), '#media_server ')
})

test('-#tag sluit uit (ronde 24 nr. 5)', () => {
  const test1 = { id: 4, name: 'Plex test', tags: ['media', 'test'] }
  assert.equal(serviceMatches(plex, '#media -#test'), true)
  assert.equal(serviceMatches(test1, '#media -#test'), false)
  assert.equal(serviceMatches(nas, '-#media'), true)
  assert.equal(serviceMatches(plex, '-#media'), false)
  assert.equal(serviceMatches(test1, 'plex -#test'), false)
  assert.equal(onlyTags('-#test'), true)
  assert.equal(onlyTags('-#'), false)
  // Aanvullen werkt ook na -#, en houdt het minteken.
  assert.deepEqual(tagSuggestions([plex, test1], '#media -#te').map((t) => t.tag), ['test'])
  assert.equal(pickTag('#media -#te', 'test'), '#media -#test ')
  assert.deepEqual(tagSuggestions([plex, test1], '-#test #').map((t) => t.tag), ['media', 'Film'])
})
