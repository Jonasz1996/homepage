// Kleuren van de plugin Huisstijl, zonder Svelte (ook te testen met node --test).

/** "#1e90ff" -> "30, 144, 255", of null. */
export function hexToRgb(hex) {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || '')
  return m ? m.slice(1).map((h) => parseInt(h, 16)).join(', ') : null
}

/** [r, g, b] (0-255) -> "#rrggbb". */
export function rgbToHex(rgb) {
  return '#' + rgb.map((v) => Math.max(0, Math.min(255, Math.round(+v || 0))).toString(16).padStart(2, '0')).join('')
}

/** Een palet om snel uit te kiezen; de kleurkiezer kan elke andere kleur. */
export const PALET = ['#aaaaaa', '#1e90ff', '#22c3a6', '#8fd65a', '#f2c14e', '#f28c38', '#e5484d', '#d65db1', '#8b6cf0']
