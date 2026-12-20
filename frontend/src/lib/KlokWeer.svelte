<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dateLocale, t } from './i18n.js'

  // Klok en weer bovenaan (ronde 3 nr. 8): één regel, alleen als het aan staat (Instellingen → Weergave).
  let cfg = $state(null)
  let now = $state(new Date())

  async function load() {
    try { cfg = await api('/klokweer') } catch { /* oudere backend of geen verbinding: niets tonen */ }
  }
  onMount(() => {
    load()
    const tick = setInterval(() => (now = new Date()), 15000)
    const weer = setInterval(() => { if (!document.hidden) load() }, 900000)
    const changed = () => load()
    window.addEventListener('hp:klokweer', changed)
    return () => { clearInterval(tick); clearInterval(weer); window.removeEventListener('hp:klokweer', changed) }
  })

  const time = $derived(now.toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' }))
  const date = $derived(now.toLocaleDateString(dateLocale(), { weekday: 'long', day: 'numeric', month: 'long' }))
  const nu = $derived(cfg?.weer ? cfg.nu : null)
</script>

{#if cfg && (cfg.klok || cfg.weer)}
  <div class="kw" aria-label={t('klokweer.label')}>
    {#if cfg.klok}<span class="t">{time}</span><span class="d">{date}</span>{/if}
    {#if nu && !nu.error}
      <span class="w" title="Open-Meteo{nu.at ? `, ${nu.at.replace('T', ' ')}` : ''}">{cfg.plaats ? `${cfg.plaats}: ` : ''}{Math.round(nu.temp)}°C, {nu.tekst}{nu.min != null && nu.max != null ? ` · ${Math.round(nu.min)}–${Math.round(nu.max)}°` : ''}{nu.regen != null ? ` · ${t('klokweer.regen', { n: nu.regen })}` : ''}{nu.wind != null ? ` · ${t('klokweer.wind', { n: Math.round(nu.wind) })}` : ''}</span>
    {:else if nu?.error}
      <span class="w dim" title={nu.error}>{t('klokweer.niet_bereikbaar')}</span>
    {/if}
  </div>
{/if}

<style>
  .kw { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; padding: 2px 2px 8px; font-size: 13px; color: var(--muted) }
  .t { font-size: 18px; font-weight: 600; color: var(--text-h); font-variant-numeric: tabular-nums }
  .d { text-transform: lowercase }
  .w { margin-left: auto }
  .dim { opacity: .6 }
  @media (max-width: 560px) { .w { margin-left: 0 } }
</style>
