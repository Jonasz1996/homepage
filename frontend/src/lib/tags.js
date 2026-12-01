// Zoeken op tag (BACKLOG ronde 21 nr. 2): `#media` in de zoekbalk (Ctrl+K) toont de tegels met die tag. Alles in de
// browser, op wat /api/layout al meegeeft: geen extra vraag naar de server.

/**
 * Een tag zoals je hem typt (ronde 23 nr. 7): kleine letters, en een spatie wordt _ (`#media_server` voor de tag
 * "media server"), want de zoekterm splitst op spaties.
 */
export function tagKey(tag) {
  return String(tag ?? '').toLowerCase().replace(/\s+/g, '_')
}

/**
 * Splitst de zoekterm in tags (woorden met # ervoor, zonder #), uitgesloten tags (`-#test`, ronde 24 nr. 5) en gewone
 * tekst.
 */
export function parseQuery(query) {
  const tags = []
  const not = []
  const words = []
  for (const w of String(query || '').trim().toLowerCase().split(/\s+/).filter(Boolean)) {
    if (w.startsWith('-#')) { if (w.length > 2) not.push(w.slice(2)) } else if (w.startsWith('#')) { if (w.length > 1) tags.push(w.slice(1)) } else words.push(w)
  }
  return { tags, not, text: words.join(' ') }
}

/** Alleen (uitgesloten) tags, en minstens één: dan heeft de zoek-API van de server niets toe te voegen. */
export function onlyTags(query) {
  const { tags, not, text } = parseQuery(query)
  return tags.length + not.length > 0 && !text
}

/** Heeft de tegel een tag die zo heet, of zo begint (tijdens het typen: #med vindt media)? */
export function hasTag(service, tag) {
  return (service?.tags || []).some((t) => tagKey(t).startsWith(tag))
}

/**
 * Past de tegel bij de zoekterm? Elke #tag moet kloppen; de rest van de tekst zoekt in naam, beschrijving, url,
 * notities en tags. `extra` (ids die de server vond) telt alleen voor de tekst.
 */
export function serviceMatches(service, query, extra = []) {
  const { tags, not, text } = parseQuery(query)
  if (!tags.length && !not.length && !text) return false
  if (!tags.every((t) => hasTag(service, t))) return false
  if (not.some((t) => hasTag(service, t))) return false
  if (!text) return true
  if (extra.includes(service.id)) return true
  return [service.name, service.description, service.url, service.notes, ...(service.tags || [])]
    .some((v) => v && String(v).toLowerCase().includes(text)) ||
    (service.tags || []).some((t) => tagKey(t).includes(text))
}

/** Alle tags met hun aantal tegels, meest gebruikt eerst (ronde 22 nr. 2). Hoofdletters tellen niet. */
export function allTags(services) {
  const count = new Map()
  for (const s of services || []) {
    for (const t of s?.tags || []) {
      const k = tagKey(t)
      const cur = count.get(k)
      count.set(k, { tag: cur?.tag || String(t), n: (cur?.n || 0) + 1 })
    }
  }
  return [...count.values()].sort((a, b) => b.n - a.n || a.tag.localeCompare(b.tag))
}

/**
 * Tags om aan te vullen: begint het laatste woord met #, dan de tags die zo beginnen (alleen # = allemaal), zonder
 * wat al gekozen is. Leeg als het laatste woord geen # heeft of de zoekterm met een spatie eindigt.
 */
export function tagSuggestions(services, query, max = 40) {
  const q = String(query || '')
  if (!q.trim() || /\s$/.test(q)) return []
  const words = q.trim().toLowerCase().split(/\s+/)
  const last = words.pop().replace(/^-#/, '#')
  if (!last.startsWith('#')) return []
  const prefix = last.slice(1)
  const chosen = new Set(words.filter((w) => /^-?#/.test(w)).map((w) => w.replace(/^-?#/, '')))
  return allTags(services).filter((t) => tagKey(t.tag).startsWith(prefix) && !chosen.has(tagKey(t.tag)))
    .slice(0, max)
}

/** De zoekterm met het laatste woord vervangen door #tag (of -#tag), en een spatie zodat de lijst sluit. */
export function pickTag(query, tag) {
  const words = String(query || '').trim().split(/\s+/).filter(Boolean)
  const not = (words.pop() || '').startsWith('-#') ? '-' : ''
  return [...words, `${not}#${tagKey(tag)}`].join(' ') + ' '
}
