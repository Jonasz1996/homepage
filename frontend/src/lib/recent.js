// Ronde 30 nr. 4: Ctrl+K onthoudt je laatste zoekopdrachten, in deze browser (localStorage). Alleen een gemak: lukt de
// opslag niet (privévenster, geblokkeerd), dan is de lijst gewoon leeg.
export const KEY = 'hp-recent-zoek'
export const MAX = 5

export function addRecent(list, q) {
  const t = String(q || '').trim().slice(0, 100)
  // Te kort, of een zoekopdracht op het web (?vraag): niet bewaren, die gaat naar buiten.
  if (t.length < 2 || t.startsWith('?')) return list
  return [t, ...list.filter((x) => x.toLowerCase() !== t.toLowerCase())].slice(0, MAX)
}

export function loadRecent(store = globalThis.localStorage) {
  try {
    const v = JSON.parse(store?.getItem(KEY) || '[]')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string').slice(0, MAX) : []
  } catch { return [] }
}

export function saveRecent(list, store = globalThis.localStorage) {
  try { store?.setItem(KEY, JSON.stringify(list.slice(0, MAX))) } catch { /* geen opslag: niet erg */ }
}

// Ronde 31 nr. 7: de lijst wissen (knopje "wis" in de rij).
export function clearRecent(store = globalThis.localStorage) {
  try { store?.removeItem(KEY) } catch { /* geen opslag: niet erg */ }
  return []
}
