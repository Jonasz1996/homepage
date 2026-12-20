// Plugin Live status (Jonas, 2026-12-07): groen of rood op elke tegel via Zabbix of ClusterForge, ook op tegels zonder
// eigen check. Zabbix: de hosts achter de tegel (dash.zbx). ClusterForge: het veld "status" van de tegel (cluster, node
// of app), zoals de API van ClusterForge het geeft.
import { t } from './i18n.js'

/** {level: 'ok'|'err', bron: 'Zabbix'|'ClusterForge', why} of null als geen van beide iets over de tegel weet. */
export function liveLevel(service, zbx, widget) {
  const out = []
  if (zbx?.level) {
    const bad = (zbx.hosts || []).filter((h) => h.level === 'err')
    out.push({ level: zbx.level === 'err' ? 'err' : 'ok', bron: 'Zabbix',
      why: bad.map((h) => (h.down ? t('live.onbereikbaar', { naam: h.name }) : `${h.name}: ${(h.problems || []).map((p) => p.name).join(', ')}`)).join(' · ') })
  }
  if (service?.type === 'clusterforge') {
    const f = (widget?.fields || []).find((x) => String(x.label).toLowerCase() === 'status' && x.level)
    if (f && (f.level === 'err' || f.level === 'ok')) out.push({ level: f.level, bron: 'ClusterForge', why: String(f.value ?? '') })
  }
  if (!out.length) return null
  return out.find((x) => x.level === 'err') || out[0]
}

/** De kleur van de tegel met live status erbij: alleen null/unknown (geen eigen oordeel) en up kunnen veranderen. */
export function withLive(health, live) {
  if (!live) return health
  if (health === null || health === undefined || health === 'unknown') return live.level === 'err' ? 'down' : 'up'
  if (health === 'up' && live.level === 'err') return 'down'
  return health
}
