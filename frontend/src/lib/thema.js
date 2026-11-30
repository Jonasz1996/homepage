// Thema uit cssthema (Instellingen → Weergave). De server haalt het thema op en geeft alleen de --alg-*-tokens terug;
// hier zet de browser ze op <html> en laat de eigen variabelen van app.css ernaar wijzen. Zo krijgt alles wat al met
// var(--text), var(--card) ... werkt de kleuren van cssthema, zonder de regels van cssthema zelf (die zijn voor andere
// apps). Tokens die het thema niet heeft, houden de standaard van app.css.
import { api } from './api.js'

const KEY = 'hp-thema'

// eigen variabele → token van cssthema (themes/modules/alg-kern.css in de repo cssthema)
export const MAP = {
  '--bg': '--alg-achtergrond',
  '--btn': '--alg-knop',
  '--btn-h': '--alg-knop-hover',
  '--text': '--alg-tekst',
  '--text-h': '--alg-tekst-sterk',
  '--muted': '--alg-gedempt',
  // --alg-zwak is alleen decoratief; kleine tekst moet leesbaar blijven.
  '--dim': '--alg-gedempt',
  '--accent': '--alg-accent',
  '--ok': '--alg-ok',
  '--err': '--alg-fout',
  '--mid': '--alg-waarschuwing',
  '--card': '--alg-glas',
  '--line': '--alg-rand',
  '--line-2': '--alg-rand-sterk',
  '--fill': '--alg-rij',
  '--fill-h': '--alg-rij-hover',
  '--radius': '--alg-radius-groot',
  '--mono': '--alg-font',
}

let applied = []
let fx = null

/** De kleur van de zwevende punten (background.js): het accent van het thema, wat lichter. null = de gewone. */
export const fxRgb = () => fx

function lighter(rgb) {
  const m = /^\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*$/.exec(rgb || '')
  if (!m) return null
  return m.slice(1, 4).map((v) => Math.round(+v + (255 - +v) * 0.3)).join(',')
}

export function applyThema(cfg) {
  const root = document.documentElement
  for (const p of applied) root.style.removeProperty(p)
  applied = []
  const t = cfg?.aan ? cfg.tokens || {} : {}
  for (const [name, value] of Object.entries(t)) {
    if (!/^--alg-[a-z0-9-]+$/.test(name)) continue
    root.style.setProperty(name, value)
    applied.push(name)
  }
  for (const [own, token] of Object.entries(MAP)) {
    if (!(token in t)) continue
    // --accent is "r, g, b" (rgb(var(--accent))), net als --alg-accent; een andere vorm laten we liggen.
    if (own === '--accent' && !lighter(t[token])) continue
    root.style.setProperty(own, `var(${token})`)
    applied.push(own)
  }
  // Het thema zet --alg-achtergrond-kleur onder de gradiënt: de adresbalk op de gsm en het overscrollen.
  root.classList.toggle('thema', applied.length > 0)
  fx = applied.length ? lighter(t['--alg-accent']) : null
  try {
    if (applied.length) localStorage.setItem(KEY, JSON.stringify({ aan: true, tokens: t }))
    else localStorage.removeItem(KEY)
  } catch { /* geen opslag */ }
  window.dispatchEvent(new Event('hp:fx'))
}

/** Bij het opstarten, nog voor het aanmelden: wat dit toestel nog weet (de tokens zijn geen geheim). */
export function bootThema() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || 'null')
    if (saved) applyThema(saved)
  } catch { /* geen opslag */ }
}

/** Na het aanmelden: wat de server zegt (die haalt het thema elk uur opnieuw bij cssthema). */
export async function loadThema() {
  try {
    applyThema(await api('/thema'))
  } catch { /* de server even weg: laten zoals het is */ }
}

/** Na een fabrieksreset: terug naar de standaardstijl, ook op dit toestel. */
export function forgetThema() {
  applyThema(null)
}
