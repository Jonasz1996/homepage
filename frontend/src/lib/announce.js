// Ronde 26 nr. 4: wat een schermlezer hoort als tegels van stand veranderen (aria-live op het hoofdscherm).
// Alleen down en weer bereikbaar; niet bij het eerste laden, en niet voor gepauzeerde tegels of tegels in onderhoud.

const counts = (s) => s && !s.paused && !s.maintenance_until

/** prev, next: { [id]: {status, paused, maintenance_until} }; names: { [id]: naam }. Geeft een zin, of ''. */
export function statusChanges(prev, next, names = {}) {
  if (!prev || !Object.keys(prev).length) return ''
  const down = []
  const up = []
  for (const [id, s] of Object.entries(next || {})) {
    const p = prev[id]
    if (!p || !counts(s) || !names[id]) continue
    if (s.status === 'down' && p.status !== 'down') down.push(names[id])
    else if (s.status === 'up' && p.status === 'down') up.push(names[id])
  }
  const list = (a) => (a.length > 3 ? `${a.slice(0, 3).join(', ')} en ${a.length - 3} meer` : a.join(', '))
  const parts = []
  if (down.length) parts.push(`${list(down)} ${down.length === 1 ? 'is' : 'zijn'} down.`)
  if (up.length) parts.push(`${list(up)} ${up.length === 1 ? 'werkt' : 'werken'} weer.`)
  return parts.join(' ')
}
