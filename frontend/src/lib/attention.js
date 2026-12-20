// Aandacht: welke knop een punt krijgt (fix.window → tekst) en hoe een gebied heet.
import { lazy, t } from './i18n.js'
import { byId, NAMES, resolve } from './windows.js'

// Waar de naam van het venster niet volstaat: een tegel, of een venster binnen de terminal of de logs.
const SPECIAL = {
  detail: 'fix.detail', edit: 'fix.edit', 'ssh-keys': 'fix.keys', 'ssh-defaults': 'fix.defaults', 'ssh-discover': 'fix.discover',
  'logs-setup': 'fix.logsetup',
}
// Bij het lezen: de namen van de vensters zijn pas na initI18n vertaald (windows.js, localize).
export const FIX_LABEL = new Proxy({}, {
  get: (_, w) => (typeof w !== 'string' ? undefined : SPECIAL[w] ? t(SPECIAL[w]) : NAMES.includes(w) ? byId[resolve(w)?.id]?.label : undefined),
})

export const AREA = lazy({
  services: 'area.services', checks: 'area.checks', 'back-ups': 'area.backups', cluster: 'area.cluster', hardware: 'area.hardware', opslag: 'area.opslag', netwerk: 'area.netwerk',
  homepage: 'area.homepage', zabbix: 'area.zabbix', cron: 'area.cron', updates: 'area.updates', certificaten: 'area.certificaten',
  domeinen: 'area.domeinen', integraties: 'area.integraties', cloud: 'area.cloud', publiek: 'area.publiek', beveiliging: 'area.beveiliging', apparaten: 'area.apparaten', snapshots: 'area.snapshots',
  onderhoud: 'area.onderhoud',
})
