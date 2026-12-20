// Gedeelde opmaak voor de cronweergave.
import { dateLocale, lang, lazy, t } from './i18n.js'
export const KIND = lazy({
  cron: 'cron.k_cron', timer: 'cron.k_timer', periodic: 'cron.k_periodic', 'pve-backup': 'cron.k_backup', 'pve-repl': 'cron.k_repl',
  'pbs-sync': 'cron.k_sync', 'pbs-verify': 'cron.k_verify', 'pbs-prune': 'cron.k_prune', 'pbs-gc': 'cron.k_gc',
})

export const STATUS = lazy({
  ok: 'cron.s_ok', fout: 'cron.s_fout', gemist: 'cron.s_gemist', gestart: 'cron.s_gestart', bezig: 'cron.s_bezig', gestopt: 'cron.s_gestopt',
})

export const STATUS_HINT = lazy({
  gestart: 'cron.h_gestart',
  gemist: 'cron.h_gemist',
})

// "over 12 min", "3 u geleden", "gisteren 03:00", "za 01:00"
export function rel(ts, now = Date.now()) {
  if (!ts) return '—'
  const ms = new Date(ts).getTime()
  const d = (ms - now) / 1000
  const a = Math.abs(d)
  if (a < 60) return d > 0 ? t('rel.zo') : t('rel.net')
  if (a < 3600) return t(d > 0 ? 'rel.over' : 'rel.geleden', { x: `${Math.round(a / 60)} min` })
  if (a < 6 * 3600) return t(d > 0 ? 'rel.over' : 'rel.geleden', { x: t('alg.n_u', { n: Math.round(a / 3600) }) })
  const day = new Date(ms)
  const today = new Date(now)
  const diff = Math.round((new Date(day.toDateString()) - new Date(today.toDateString())) / 86400000)
  const hm = day.toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })
  if (diff === 0) return t('rel.vandaag', { tijd: hm })
  if (diff === 1) return t('rel.morgen', { tijd: hm })
  if (diff === -1) return t('rel.gisteren', { tijd: hm })
  if (Math.abs(diff) < 7) return `${day.toLocaleDateString(dateLocale(), { weekday: 'short' })} ${hm}`
  return `${day.toLocaleDateString(dateLocale(), { day: '2-digit', month: '2-digit' })} ${hm}`
}

export function dur(s) {
  if (s == null) return ''
  if (s < 60) return `${Math.max(0, Math.round(s))} s`
  if (s < 3600) return `${Math.floor(s / 60)} min${s % 60 >= 1 && s < 600 ? ` ${Math.round(s % 60)} s` : ''}`
  return `${t('alg.n_u', { n: Math.floor(s / 3600) })} ${Math.round((s % 3600) / 60)} min`
}

export const hm = (ts) => new Date(ts).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })
export const full = (ts) => (ts ? new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' }) : '—')

export function wsUrl(path) {
  return `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/api${path}${path.includes('?') ? '&' : '?'}taal=${lang()}`
}
