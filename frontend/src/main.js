import { mount } from 'svelte'
import './app.css'
import App from './App.svelte'
import { startBackground } from './lib/background.js'
import { install as watchErrors } from './lib/errorring.js'
import { startRipples, startTilt } from './lib/fx.js'
import { bootThema } from './lib/thema.js'
import { watchInstall } from './lib/pwa.svelte.js'
import { initI18n, t } from './lib/i18n.js'
import { localize } from './lib/windows.js'

// Eerst: de laatste fouten in deze browser bijhouden, voor de diagnose.
watchErrors(window)
// Het thema uit cssthema dat dit toestel nog weet: meteen, ook op de inlogpagina (geen flits van de standaardkleuren).
bootThema()
startBackground(document.getElementById('bg'))

// Na een update bestaan de oude stukjes code niet meer: dan de pagina één keer herladen in plaats van niets te doen.
window.addEventListener('vite:preloadError', (e) => {
  e.preventDefault()
  if (sessionStorage.getItem('hp-reloaded')) return
  try { sessionStorage.setItem('hp-reloaded', '1') } catch { /* privévenster */ }
  location.reload()
})
setTimeout(() => { try { sessionStorage.removeItem('hp-reloaded') } catch { /* */ } }, 10000)
startRipples()
startTilt()

watchInstall()

// Service worker (installeerbaar als app, opent ook bij een slechte verbinding). Alleen in de build.
if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => {
    // Stond er al een service worker en neemt een nieuwe het over, dan is er een update geïnstalleerd: melden
    // (UpdateToast), niet zelf herladen (open terminals en halve formulieren blijven).
    const had = !!navigator.serviceWorker.controller
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (had) window.dispatchEvent(new CustomEvent('hp-nieuwe-versie'))
    })
    navigator.serviceWorker.register('/sw.js').then((reg) => {
      // Lang open tabblad (wandscherm): elk uur kijken of er een nieuwe versie is.
      setInterval(() => reg.update().catch(() => {}), 3600_000)
    }).catch(() => {})
  })
}

// /status: de openbare statuspagina, zonder login en zonder de rest van het dashboard.
// Eerst de taal (i18n.js), dan pas het dashboard tonen: zo verandert er achteraf niets meer van taal.
const target = document.getElementById('app')
export default initI18n().then(() => {
  localize(t)
  return location.pathname.replace(/\/$/, '') === '/status'
    ? import('./lib/StatusPage.svelte').then((m) => mount(m.default, { target }))
    : mount(App, { target })
})
