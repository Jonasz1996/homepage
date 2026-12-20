<script>
  import { untrack } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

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
      msg = t('alg.bewaard')
      if (shown) search(page)
    } catch (e) { error = e.message }
  }
  async function forgetKey() {
    try {
      cfg = await api('/zoeken/settings', { method: 'PUT', body: { ...cfg, bronnen: cfg.bronnen.filter((b) => b !== 'brave'), brave_key: '' } })
    } catch (e) { error = e.message }
  }
  const fout = (f) => (f === 'niet bereikbaar' ? t('zbx.onbereikbaar') : f)
  const NAAM = { duckduckgo: 'DuckDuckGo', brave: 'Brave', searxng: 'SearXNG', google: 'Google', bing: 'Bing', mojeek: 'Mojeek' }

  // Waarom er niets is: een zoekmachine die de server weigert (botcontrole) is iets anders dan geen verbinding.
  function why(d) {
    const bad = d.bronnen.filter((b) => !b.ok)
    if (!bad.length || bad.length < d.bronnen.length) return '.'
    if (bad.some((b) => b.geblokkeerd)) {
      return `: ${t('zoek.bot')}`
    }
    if (bad.every((b) => b.fout === 'niet bereikbaar')) return `: ${t('zoek.geen_antwoord')}`
    return `: ${t('zoek.geen_resultaat')}`
  }
</script>

<Modal title={t('zoek.titel')} {onclose} wide guard={false}>
  <form class="bar" role="search" onsubmit={(e) => { e.preventDefault(); search(1) }}>
    <input type="search" bind:value={term} placeholder={t('zoek.ph')} aria-label={t('zoek.term')} autocomplete="off" enterkeyhint="search" />
    <button class="btn" disabled={busy || !term.trim()}>{busy ? t('alg.bezig') : t('zoek.zoeken')}</button>
    <button type="button" class="mini" onclick={toggleCfg} aria-expanded={open} title={t('zoek.bronnen')}>⚙</button>
  </form>

  {#if open && cfg}
    <div class="cfg" role="group" aria-label={t('zoek.bronnen')}>
      {#each cfg.keuzes as k (k.key)}
        <label class="chk"><input type="checkbox" checked={cfg.bronnen.includes(k.key)} onchange={() => flip(k.key)} aria-label={t('ipr.bron', { naam: k.naam })} /> {k.naam}</label>
      {/each}
      <label class="chk"><input type="checkbox" bind:checked={cfg.veilig} /> {t('zoek.veilig')}</label>
      <label class="chk" title={t('zoek.terugval_t')}><input type="checkbox" bind:checked={cfg.terugval} /> {t('zoek.terugval')}</label>
      {#if cfg.bronnen.includes('brave')}
        <label class="lbl" for="zk-brave">{t('zoek.brave')} {cfg.brave ? `(${t('zoek.ingesteld')})` : ''}</label>
        <div class="row">
          <input id="zk-brave" type="password" bind:value={key} placeholder={cfg.brave ? t('zoek.ongewijzigd') : 'BSA…'} autocomplete="new-password" />
          {#if cfg.brave}<button class="mini" onclick={forgetKey}>{t('dreiging.wissen')}</button>{/if}
        </div>
      {/if}
      {#if cfg.bronnen.includes('searxng')}
        <label class="lbl" for="zk-sx">{t('zoek.searxng')}</label>
        <input id="zk-sx" type="url" bind:value={cfg.searxng} placeholder="https://zoek.example.com" />
      {/if}
      <p class="hint small">{t('zoek.uitleg')}</p>
      <button class="btn alt" onclick={save}>{t('alg.bewaren')}</button>
    </div>
  {/if}

  {#if error}<p class="err">{error}</p>{/if}
  {#if msg}<p class="ok">{msg}</p>{/if}

  {#if data}
    <p class="meta">
      {#each data.bronnen as b (b.bron)}
        <span class="src" class:bad={!b.ok} title={b.ok ? t('zoek.res_ms', { n: b.n, ms: b.ms }) : fout(b.fout)}>{b.naam}{b.reserve ? ` (${t('zoek.reserve')})` : ''}{b.ok ? ` ${b.n}` : ': ' + fout(b.fout)}</span>
      {/each}
      <span class="hint small">{t('zoek.resultaten', { n: data.results.length })}{data.cache ? ` (${t('zoek.bewaard')})` : ` ${t('zoek.in_ms', { ms: data.ms })}`}</span>
    </p>
    {#if !data.results.length}
      <p class="hint">{t('zoek.niets')}{why(data)}</p>
    {/if}
    <ol class="res" aria-label={t('zoek.resultaten_k')}>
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
        {#if page > 1}<button class="mini" disabled={busy} onclick={() => search(page - 1)}>← {t('zoek.vorige')}</button>{/if}
        <span class="hint small">{t('zoek.pagina', { n: page })}</span>
        {#if page < 10}<button class="mini" disabled={busy} onclick={() => search(page + 1)}>{t('zoek.volgende')} →</button>{/if}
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
