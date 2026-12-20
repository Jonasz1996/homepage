// Opmaak van waarden uit integraties. Een object zegt welk soort waarde het is.
import { dateLocale, t } from './i18n.js'
export function bytes(n) {
  if (n == null) return '—'
  const u = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let i = 0
  while (Math.abs(n) >= 1000 && i < u.length - 1) { n /= 1000; i++ }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`
}

export function duration(s) {
  if (s == null) return '—'
  s = Math.round(s)
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min`
  if (s < 86400) return t('alg.n_u', { n: Math.floor(s / 3600) })
  return `${Math.floor(s / 86400)} d ${t('alg.n_u', { n: Math.floor((s % 86400) / 3600) })}`
}

export const date = (epoch) => new Date(epoch * 1000).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' })

export function value(v) {
  if (v == null) return '—'
  if (typeof v === 'boolean') return v ? t('alg.ja') : t('alg.nee')
  if (typeof v === 'number') return v.toLocaleString(dateLocale())
  if (typeof v !== 'object') return String(v)
  if ('bytes' in v) return bytes(v.bytes)
  if ('uptime' in v) return duration(v.uptime)
  if ('age' in v) return t('rel.geleden', { x: duration(v.age) })
  if ('ts' in v) return v.ts ? date(v.ts) : '—'
  if ('full_at' in v) return t('fmt.vol_rond', { datum: new Date(v.full_at * 1000).toLocaleDateString(dateLocale(), { dateStyle: 'medium' }) })
  return JSON.stringify(v)
}

// Ronde 9 nr. 10: een kleur in een cel van het mini dashboard (bv. per agendafeed). Alleen #rrggbb komt in de pagina;
// al de rest (url(...), expression, een ; met eigen CSS) wordt genegeerd.
export function cellColor(c) {
  const v = c && typeof c === 'object' ? c.color : null
  return typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v) ? v : null
}
