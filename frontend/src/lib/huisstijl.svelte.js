// Plugins Huisstijl en Loginscherm (Jonas, 2026-12-07): eigen logo, naam en accentkleur. De backend staat in
// backend/app/routers/huisstijl.py. De kleur komt op <body> als --accent ("r, g, b", zoals app.css), zodat ze voorgaat
// op het thema van cssthema (dat op <html> staat) en terugvalt zodra de plugin uit staat.
import { api } from './api.js'
import { hexToRgb } from './huisstijl.js'

export { hexToRgb, rgbToHex, PALET } from './huisstijl.js'

export const stijl = $state({ logo: null, titel: null, accent: null })

export function applyHuisstijl(cfg) {
  const on = cfg && (cfg.actief ?? cfg.aan)
  const rgb = on ? hexToRgb(cfg.accent) : null
  if (typeof document !== 'undefined') {
    if (rgb) document.body.style.setProperty('--accent', rgb)
    else document.body.style.removeProperty('--accent')
  }
  stijl.accent = on ? cfg.accent || null : null
  stijl.titel = on ? cfg.titel || null : null
  if (stijl.titel && typeof document !== 'undefined') document.title = stijl.titel
  stijl.logo = on ? (typeof cfg.logo === 'string' ? cfg.logo : cfg.logo?.url) || null : null
}

/** In het dashboard (met login). */
export async function loadHuisstijl() {
  try { applyHuisstijl(await api('/huisstijl')) } catch { applyHuisstijl(null) }
}

/** Op het loginscherm (zonder login): alleen als de plugin Loginscherm aan staat. */
export async function loadLoginstijl() {
  try { applyHuisstijl(await api('/openbaar/huisstijl')) } catch { applyHuisstijl(null) }
}
