// Welke plugins aan staan (Instellingen → Huisstijl), voor het hele dashboard. Backend: backend/app/plugins.py.
import { api } from './api.js'

export const plug = $state({})

export async function loadPlugins() {
  try {
    const rows = await api('/plugins')
    for (const k of Object.keys(plug)) delete plug[k]
    for (const p of rows) plug[p.key] = !!p.aan
  } catch { /* kijker of geen verbinding: alles blijft zoals het was */ }
}
