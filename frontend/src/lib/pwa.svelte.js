// Plugin App installeren (Jonas, 2026-12-07): het dashboard als app op je gsm of pc (PWA). Chrome, Edge en Android
// geven een "beforeinstallprompt" die we bewaren tot je op Installeren drukt; Safari op iPhone heeft dat niet (daar:
// Deel → Zet op beginscherm). Installeren kan alleen via https (je adres achter NPM), niet via http://IP.
export const pwa = $state({ prompt: null, installed: false })

export function standalone() {
  try {
    return window.matchMedia?.('(display-mode: standalone)').matches || window.navigator.standalone === true
  } catch { return false }
}

export function ios() {
  const ua = navigator.userAgent || ''
  return /iPhone|iPad|iPod/.test(ua) || (ua.includes('Macintosh') && navigator.maxTouchPoints > 1)
}

/** Eén keer bij het starten (main.js): het event komt vaak vóór het dashboard er is. */
export function watchInstall() {
  if (typeof window === 'undefined') return
  pwa.installed = standalone()
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault()
    pwa.prompt = e
  })
  window.addEventListener('appinstalled', () => {
    pwa.prompt = null
    pwa.installed = true
  })
}

/** 'accepted', 'dismissed' of null (geen prompt). */
export async function install() {
  const p = pwa.prompt
  if (!p) return null
  pwa.prompt = null
  p.prompt()
  const r = await p.userChoice
  return r?.outcome || null
}
