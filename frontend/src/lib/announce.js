// Ronde 26 nr. 4: wat een schermlezer hoort als tegels van stand veranderen (aria-live op het hoofdscherm).
// Alleen down en weer bereikbaar; niet bij het eerste laden, en niet voor gepauzeerde tegels of tegels in onderhoud.
import { t } from './i18n.js'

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
  const list = (a) => (a.length > 3 ? t('announce.meer', { namen: a.slice(0, 3).join(', '), n: a.length - 3 }) : a.join(', '))
  const parts = []
  if (down.length) parts.push(t(down.length === 1 ? 'announce.is_down' : 'announce.zijn_down', { namen: list(down) }))
  if (up.length) parts.push(t(up.length === 1 ? 'announce.werkt' : 'announce.werken', { namen: list(up) }))
  return parts.join(' ')
}
