<script>
  import { t } from './i18n.js'
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dash } from './dash.svelte.js'
  import { plug } from './plugins.svelte.js'

  // Plugin Webzoeken (Jonas, 2026-12-07): een eigen zoekbalk voor het web naast het gewone zoekveld (dat zoekt in je
  // apps, Ctrl+K). De zoekmachine kies je in Instellingen → Weergave. Pas bij Enter opent de browser de zoekmachine;
  // het dashboard zelf stuurt de zoekterm nergens heen.
  let engine = $state({ naam: 'DuckDuckGo', url: 'https://duckduckgo.com/?q=' })
  let term = $state('')

  onMount(() => {
    api('/zoekmachine').then((e) => { if (e?.url) engine = e }).catch(() => { /* standaard DuckDuckGo */ })
  })

  function go(e) {
    e.preventDefault()
    const t = term.trim()
    if (!t) return
    // Plugin Zoeken: via de homepage zelf, met de resultaten in een eigen venster.
    if (plug.zoeken) dash.open('zoeken', { q: t })
    else window.open(`${engine.url}${encodeURIComponent(t)}`, '_blank', 'noopener,noreferrer')
    term = ''
  }
</script>

<form class="web" role="search" onsubmit={go}>
  <input class="search" type="search" bind:value={term} placeholder={plug.zoeken ? t('dash.web.homepage') : t('dash.web.engine', { naam: engine.naam })}
    aria-label={t('a11y.webzoek')} autocomplete="off" enterkeyhint="search" />
</form>

<style>
  .web { width: 100%; max-width: 260px }
  .web .search { width: 100% }
  @media (max-width: 760px) { .web { max-width: none } }
</style>
