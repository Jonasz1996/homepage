// Zoeken op tag (BACKLOG ronde 21 nr. 2): `#media` in de zoekbalk (Ctrl+K) toont de tegels met die tag. Alles in de
// browser, op wat /api/layout al meegeeft: geen extra vraag naar de server.

/** Splitst de zoekterm in tags (woorden met # ervoor, zonder #) en gewone tekst. */
export function parseQuery(query) {
  const tags = []
  const words = []
  for (const w of String(query || '').trim().toLowerCase().split(/\s+/).filter(Boolean)) {
    if (w.startsWith('#')) { if (w.length > 1) tags.push(w.slice(1)) } else words.push(w)
  }
  return { tags, text: words.join(' ') }
}

/** Alleen tags (en minstens één): dan heeft de zoek-API van de server niets toe te voegen. */
export function onlyTags(query) {
  const { tags, text } = parseQuery(query)
  return tags.length > 0 && !text
}

/** Heeft de tegel een tag die zo heet, of zo begint (tijdens het typen: #med vindt media)? */
export function hasTag(service, tag) {
  return (service?.tags || []).some((t) => String(t).toLowerCase().startsWith(tag))
}

/**
 * Past de tegel bij de zoekterm? Elke #tag moet kloppen; de rest van de tekst zoekt in naam, beschrijving, url,
 * notities en tags. `extra` (ids die de server vond) telt alleen voor de tekst.
 */
export function serviceMatches(service, query, extra = []) {
  const { tags, text } = parseQuery(query)
  if (!tags.length && !text) return false
  if (!tags.every((t) => hasTag(service, t))) return false
  if (!text) return true
  if (extra.includes(service.id)) return true
  return [service.name, service.description, service.url, service.notes, ...(service.tags || [])]
    .some((v) => v && String(v).toLowerCase().includes(text))
}
