<script>
  import { untrack } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Plugin Zoeken (Jonas, 2026-12-07): Whoogle in de homepage. De homepage vraagt DuckDuckGo, Brave, je SearXNG en
  // (optioneel) Google; hier komen de resultaten, zonder tracking of advertenties. Een link opent zonder referrer.
  // Backend: backend/app/routers/zoeken.py.
  let { q = '', onclose } = $props()

  let term = $state(untrack(() => q) || '')
  let shown = $state('')
  let page = $state(1)
  let data = $state(null)
  let busy = $state(false)
  let error = $state('')
  let cfg = $state(null)
  let open = $state(false)
  let key = $state('')
  let msg = $state('')

  async function search(p = 1) {
    const t = term.trim()
    if (!t) return
    busy = true; error = ''; page = p; shown = t
    try { data = await api(`/zoeken?q=${encodeURIComponent(t)}&pagina=${p}`) } catch (e) { error = e.message; data = null } finally { busy = false }
  }

  // Opnieuw geopend met een andere vraag (zoekbalk of ?vraag): meteen zoeken.
  $effect(() => {
    const v = q
    untrack(() => { if (v && v !== shown) { term = v; search(1) } })
  })

  async function loadCfg() {
    try { cfg = await api('/zoeken/settings') } catch (e) { error = e.message }
  }
  function toggleCfg() {
    open = !open
    if (open && !cfg) loadCfg()
  }
  function flip(b) {
    cfg.bronnen = cfg.bronnen.includes(b) ? cfg.bronnen.filter((x) => x !== b) : [...cfg.bronnen, b]
  }
  async function save() {
    msg = ''; error = ''
    try {
      const body = { bronnen: cfg.bronnen, searxng: cfg.searxng || '', taal: cfg.taal, veilig: cfg.veilig, terugval: cfg.terugval }
      if (key.trim()) body.brave_key = key.trim()
      cfg = await api('/zoeken/settings', { method: 'PUT', body })
      key = ''
      msg = 'Opgeslagen.'
      if (shown) search(page)
    } catch (e) { error = e.message }
  }
  async function forgetKey() {
    try {
      cfg = await api('/zoeken/settings', { method: 'PUT', body: { ...cfg, bronnen: cfg.bronnen.filter((b) => b !== 'brave'), brave_key: '' } })
    } catch (e) { error = e.message }
  }
  const NAAM = { duckduckgo: 'DuckDuckGo', brave: 'Brave', searxng: 'SearXNG', google: 'Google', bing: 'Bing', mojeek: 'Mojeek' }

  // Waarom er niets is: een zoekmachine die de server weigert (botcontrole) is iets anders dan geen verbinding.
  function why(d) {
    const bad = d.bronnen.filter((b) => !b.ok)
    if (!bad.length || bad.length < d.bronnen.length) return '.'
    if (bad.some((b) => b.geblokkeerd)) {
      return ': de zoekmachines weigeren zoekopdrachten van deze server (botcontrole). De homepage is wel bereikbaar. ' +
        'Zet een bron met eigen sleutel of eigen server aan via ⚙ (Brave, SearXNG).'
    }
    if (bad.every((b) => b.fout === 'niet bereikbaar')) return ': geen enkele bron antwoordde. Kan de homepage naar buiten (firewall)?'
    return ': geen enkele bron gaf resultaten.'
  }
</script>

<Modal title="zoeken" {onclose} wide guard={false}>
  <form class="bar" role="search" onsubmit={(e) => { e.preventDefault(); search(1) }}>
    <input type="search" bind:value={term} placeholder="Zoek op het web" aria-label="Zoekterm" autocomplete="off" enterkeyhint="search" />
    <button class="btn" disabled={busy || !term.trim()}>{busy ? 'Bezig…' : 'Zoeken'}</button>
    <button type="button" class="mini" onclick={toggleCfg} aria-expanded={open} title="Bronnen">⚙</button>
  </form>

  {#if open && cfg}
    <div class="cfg" role="group" aria-label="Bronnen">
      {#each cfg.keuzes as k (k.key)}
        <label class="chk"><input type="checkbox" checked={cfg.bronnen.includes(k.key)} onchange={() => flip(k.key)} aria-label="Bron {k.naam}" /> {k.naam}</label>
      {/each}
      <label class="chk"><input type="checkbox" bind:checked={cfg.veilig} /> veilig zoeken</label>
      <label class="chk" title="Leveren de gekozen bronnen niets op omdat er een weigert, dan Bing en daarna Mojeek"><input type="checkbox" bind:checked={cfg.terugval} /> terugvallen op Bing/Mojeek</label>
      {#if cfg.bronnen.includes('brave')}
        <label class="lbl" for="zk-brave">sleutel van Brave Search {cfg.brave ? '(ingesteld)' : ''}</label>
        <div class="row">
          <input id="zk-brave" type="password" bind:value={key} placeholder={cfg.brave ? 'ongewijzigd' : 'BSA…'} autocomplete="new-password" />
          {#if cfg.brave}<button class="mini" onclick={forgetKey}>wissen</button>{/if}
        </div>
      {/if}
      {#if cfg.bronnen.includes('searxng')}
        <label class="lbl" for="zk-sx">adres van je SearXNG (met format=json aan)</label>
        <input id="zk-sx" type="url" bind:value={cfg.searxng} placeholder="https://zoek.jbogaert.be" />
      {/if}
      <p class="hint small">De homepage vraagt de bronnen tegelijk en voegt de resultaten samen. DuckDuckGo stuurt een
        server soms een botcontrole: dan valt de homepage terug op Bing en Mojeek. Google weigert vaak zoekopdrachten zonder
        JavaScript; zet het aan als extra. Brave: gratis sleutel op api-dashboard.search.brave.com.</p>
      <button class="btn alt" onclick={save}>Opslaan</button>
    </div>
  {/if}

  {#if error}<p class="err">{error}</p>{/if}
  {#if msg}<p class="ok">{msg}</p>{/if}

  {#if data}
    <p class="meta">
      {#each data.bronnen as b (b.bron)}
        <span class="src" class:bad={!b.ok} title={b.ok ? `${b.n} resultaten in ${b.ms} ms` : b.fout}>{b.naam}{b.reserve ? ' (reserve)' : ''}{b.ok ? ` ${b.n}` : ': ' + b.fout}</span>
      {/each}
      <span class="hint small">{data.results.length} resultaten{data.cache ? ' (bewaard)' : ` in ${data.ms} ms`}</span>
    </p>
    {#if !data.results.length}
      <p class="hint">Niets gevonden{why(data)}</p>
    {/if}
    <ol class="res" aria-label="Resultaten">
      {#each data.results as r (r.url)}
        <li>
          <a href={r.url} target="_blank" rel="noopener noreferrer nofollow" referrerpolicy="no-referrer">
            <span class="host">{r.host}</span>
            <b>{r.title}</b>
          </a>
          {#if r.snippet}<p>{r.snippet}</p>{/if}
          <small>{r.bronnen.map((b) => NAAM[b] || b).join(' · ')}</small>
        </li>
      {/each}
    </ol>
    {#if data.results.length}
      <div class="row pages">
        {#if page > 1}<button class="mini" disabled={busy} onclick={() => search(page - 1)}>← vorige</button>{/if}
        <span class="hint small">pagina {page}</span>
        {#if page < 10}<button class="mini" disabled={busy} onclick={() => search(page + 1)}>volgende →</button>{/if}
      </div>
    {/if}
  {/if}
</Modal>

<style>
  .bar { display: flex; gap: 8px; align-items: center }
  .bar input { flex: 1; min-width: 0 }
  .cfg { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; margin: 10px 0; padding: 10px; border: 1px solid var(--line); border-radius: 9px }
  .cfg .lbl, .cfg .row, .cfg p, .cfg input[type=url] { flex-basis: 100% }
  .meta { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 10px 0 4px }
  .src { font-size: 11.5px; padding: 1px 7px; border-radius: 6px; border: 1px solid var(--line-2); color: var(--muted) }
  .src.bad { color: var(--err); border-color: var(--err) }
  .res { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 12px }
  .res a { display: flex; flex-direction: column; text-decoration: none; color: inherit }
  .res a:hover b, .res a:focus-visible b { text-decoration: underline }
  .res b { color: rgb(var(--accent, 120, 180, 255)); font-weight: 500; font-size: 15px }
  .host { font-size: 11.5px; color: var(--muted); overflow-wrap: anywhere }
  .res p { margin: 2px 0; font-size: 13px; color: var(--text) }
  .res small { font-size: 11px; color: var(--muted) }
  .pages { gap: 10px; align-items: center; margin-top: 12px }
</style>
