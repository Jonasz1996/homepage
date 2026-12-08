<script>
  import { api, withReauth } from './api.js'
  import { dash } from './dash.svelte.js'
  import { plug } from './plugins.svelte.js'
  import { ask, askText } from './dialog.svelte.js'
  import { flash, RED, storm } from './fx.js'
  import { WINDOWS } from './windows.js'
  import Card from './Card.svelte'
  import ServiceTile from './ServiceTile.svelte'
  import { allTags, isSuggestions, onlyTags, parseQuery, pickTag, serviceMatches, tagKey, tagSuggestions } from './tags.js'

  // Ctrl+K: tegels, snelle acties, vensters van het dashboard, en alles wat de server vindt (notities, cronjobs,
  // SSH-hosts, apparaten, configuratie, logregels, IP/MAC).
  let { query = $bindable(''), onlogs, onpick } = $props()

  // Begint de zoekterm met ?, dan zoekt Enter op het web (DuckDuckGo) naar de rest (BACKLOG ronde 4 nr. 6), zoals de
  // zoek-widget van homepage.dev. Tot je Enter drukt gaat er niets naar buiten, ook niet naar de eigen zoek-API.
  const web = $derived(query.trimStart().startsWith('?'))
  const webTerm = $derived(web ? query.trimStart().slice(1).trim() : '')
  // Welke zoekmachine (ronde 5 nr. 5, Instellingen → Weergave); tot ze geladen is: DuckDuckGo.
  let engine = $state({ naam: 'DuckDuckGo', url: 'https://duckduckgo.com/?q=' })
  let engineAsked = false
  function loadEngine() {
    if (engineAsked) return
    engineAsked = true
    api('/zoekmachine').then((e) => { if (e?.url) engine = e }).catch(() => { /* oudere backend: DuckDuckGo */ })
  }
  $effect(() => { if (web) loadEngine() })
  // Een publiek IPv4-adres (geen 10/8, 172.16/12, 192.168/16, 127/8, 169.254/16, 100.64/10) of een IPv6-adres.
  function publicIp(t) {
    const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(t)
    if (m) {
      const [a, b] = [+m[1], +m[2]]
      if ([m[1], m[2], m[3], m[4]].some((x) => +x > 255)) return false
      return !(a === 10 || a === 127 || a === 0 || a >= 224 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) ||
        (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127))
    }
    return /^[0-9a-f:]+$/i.test(t) && t.includes(':') && t.length > 6 && !/^(fe80|fc|fd|::1$)/i.test(t)
  }
  function openWeb(term) {
    if (plug.zoeken) dash.open('zoeken', { q: term })
    else window.open(`${engine.url}${encodeURIComponent(term)}`, '_blank', 'noopener,noreferrer')
    query = ''
  }
  export function webSearch() {
    if (webTerm) openWeb(webTerm)
  }

  let results = $derived.by(() => {
    if (!query.trim() || web) return []
    // #media: tegels met die tag (ronde 21), de rest van de tekst zoekt zoals altijd, ook in de tags.
    return dash.services.filter((s) => serviceMatches(s, query, found.service_ids, dash.status)).slice(0, 40)
  })

  // Ronde 22 nr. 2: na # de tags om aan te vullen (alleen # = allemaal, met hun aantal).
  let tagHits = $derived(web ? [] : tagSuggestions(dash.services, query))
  let isHits = $derived(web ? [] : isSuggestions(query))
  // Ronde 25 nr. 8: "help" toont wat de zoekbalk allemaal kan, met voorbeelden om aan te klikken.
  const HELP = [
    ['#media', 'tegels met die tag (meer tags: allemaal); alleen # toont alle tags'],
    ['#media -#test', 'met -# sluit je een tag uit'],
    ['is:down', 'op de stand: is:down, is:up, is:onderhoud, is:pauze, is:zondercheck'],
    ['#media is:down', 'alles samen, ook met gewone tekst erbij'],
    ['?proxmox backup', 'met ? vooraan zoekt Enter op het web'],
  ]
  let helpMode = $derived(!web && query.trim().toLowerCase() === 'help')
  function tryExample(q) {
    query = q.startsWith('?') ? q : `${q} `
    queueMicrotask(() => document.querySelector('input.search')?.focus())
  }
  function chooseIs(f) {
    const words = query.trim().split(/\s+/)
    words.pop()
    query = [...words, `is:${f}`].join(' ') + ' '
    queueMicrotask(() => document.querySelector('input.search')?.focus())
  }
  function chooseTag(tag) {
    query = pickTag(query, tag)
    queueMicrotask(() => document.querySelector('input.search')?.focus())
  }

  // Ronde 23 nr. 1: precies één bestaande #tag: onderhoud voor al die tegels in één keer.
  let maintTag = $derived.by(() => {
    if (web || !onlyTags(query)) return null
    const { tags, not, is } = parseQuery(query)
    if (tags.length !== 1 || not.length || is.length) return null
    return allTags(dash.services).find((t) => tagKey(t.tag) === tags[0]) || null
  })
  let maintMsg = $state('')
  async function tagMaintenance(minutes) {
    const t = maintTag
    if (!t) return
    try {
      const r = await withReauth(() => api(`/tags/${encodeURIComponent(t.tag)}/maintenance`, { method: 'POST', body: { minutes } }))
      maintMsg = minutes ? `✓ ${r.services} tegels in onderhoud` : `✓ onderhoud gestopt voor ${r.services} tegels`
      dash.refresh(['status'])
    } catch (e) { maintMsg = `✕ ${e.message}` }
  }
  $effect(() => { if (!maintTag) maintMsg = '' })

  // Ronde 24 nr. 1: dezelfde tag hernoemen of weghalen bij alle tegels (een versie, dus terug te zetten).
  async function tagRename(remove) {
    const t = maintTag
    if (!t) return
    let naar = ''
    if (remove) {
      if (!await ask(`Tag #${t.tag} weghalen bij ${t.n} tegels? De tegels zelf blijven.`, { ok: 'Weghalen', danger: true })) return
    } else {
      naar = await askText(`Nieuwe naam voor #${t.tag} (${t.n} tegels)`, { value: t.tag, ok: 'Hernoemen' })
      if (naar === null || !naar.trim() || naar.trim() === t.tag) return
    }
    try {
      const r = await api(`/tags/${encodeURIComponent(t.tag)}/rename`, { method: 'POST', body: { naar } })
      const skip = r.overgeslagen ? ` (${r.overgeslagen} van ClusterForge blijven)` : ''
      await dash.loadLayout()
      if (r.naar && r.services) query = `#${tagKey(r.naar)}`
      tagMsg = { q: query.trim(), text: r.naar ? `✓ #${t.tag} heet nu #${r.naar} bij ${r.services} tegels${skip}` : `✓ #${t.tag} weg bij ${r.services} tegels${skip}` }
    } catch (e) { tagMsg = { q: query.trim(), text: `✕ ${e.message}` } }
  }
  // Ronde 24 nr. 2: alleen de tegels met die tag als YAML (importeren zet ze als nieuwe pagina's terug).
  async function tagExport() {
    const t = maintTag
    if (!t) return
    try {
      const text = await api(`/export?tag=${encodeURIComponent(tagKey(t.tag))}`)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/yaml' }))
      a.download = `homepage-export-${tagKey(t.tag).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'tag'}.yaml`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) { tagMsg = { q: query.trim(), text: `✕ ${e.message}` } }
  }
  // Blijft staan zolang de zoekterm dezelfde is, ook als de tag weg is (dan is er geen rij voor onderhoud meer).
  let tagMsg = $state(null)

  const NONE = { groups: [], service_ids: [] }
  let found = $state.raw(NONE)
  let searchGen = 0
  let searchTimer
  $effect(() => {
    const q = query.trim()
    clearTimeout(searchTimer)
    const my = ++searchGen
    // Alleen #tags: dat weet het dashboard zelf, de server hoeft niets te zoeken.
    if (q.length < 2 || web || onlyTags(q)) { found = NONE; return }
    searchTimer = setTimeout(async () => {
      try {
        const r = await api(`/search?q=${encodeURIComponent(q)}`)
        if (my === searchGen) found = r
      } catch { /* de zoekbalk werkt verder op wat het dashboard zelf weet */ }
    }, 250)
  })
  let foundGroups = $derived(query.trim().length >= 2 ? found.groups : [])
  // Niets gevonden: dan pas de zoekmachine ophalen (bij de eigen API) voor de knop "op het web zoeken".
  $effect(() => { if (query.trim() && !web && !results.length && !actionResults.length && !foundGroups.length) loadEngine() })

  function openFound(kind, it) {
    const k = it.kind || kind
    if (k === 'note') {
      const svc = dash.services.find((s) => s.id === it.service_id)
      if (svc) dash.open('detail', { service: svc })
    } else if (k === 'cron') dash.open('cron', { job: it.job_id })
    else if (k === 'host') dash.open('terminal', { hostId: it.host_id })
    else if (k === 'device') dash.open('network', { tab: 'apparaten', q: it.mac })
    else if (k === 'config') dash.open('configs', { item: it.item })
    else if (k === 'log') onlogs(it.host, found.ip || found.mac || query.trim())
    else if (k === 'npm' && it.url) window.open(it.url, '_blank', 'noopener')
  }

  // Commando's van het dashboard zelf: elk venster (met zijn oude korte naam, zodat "hw" of "df" nog werkt) en een
  // paar tabbladen die je vaak zoekt.
  const COMMANDS = [
    { label: 'aandacht: alles wat nu mis is', run: () => dash.open('attention') },
    { label: 'meldingen: gebeurtenissen (de bel)', run: () => dash.open('notifications') },
    ...WINDOWS.filter((w) => w.menu && (!w.plugin || plug[w.plugin])).map((w) => ({
      label: `${w.label.toLowerCase()}${w.code ? ` (${w.code})` : ''}: ${w.hint.toLowerCase()}`,
      run: () => dash.open(w.id, w.id === 'logs' ? { keep: true } : {}),
    })),
    { label: 'van buitenaf: wat mag er via cloudflare (terminal, updates, acties)', run: () => dash.open('security', { tab: 'outside' }) },
    { label: 'veiligheidscheck: 2fa, tokens, sessies, ssh-sleutel', run: () => dash.open('health', { tab: 'beveiliging' }) },
    { label: 'firewall: welke poorten het dashboard gebruikt', run: () => dash.open('network', { tab: 'firewall' }) },
    { label: 'publiek: welke namen van buitenaf bereikbaar zijn, met of zonder login', run: () => dash.open('network', { tab: 'publiek' }) },
    { label: 'weekrapport', run: () => dash.open('history', { tab: 'report' }) },
    { label: 'apparaten op het netwerk, poortscan', run: () => dash.open('network', { tab: 'apparaten' }) },
    { label: 'netwerkkaart: wat valt er mee uit', run: () => dash.open('network', { tab: 'kaart' }) },
    { label: 'cluster: quorum, versies, qdevice, ha, replicatie', run: () => dash.open('health', { tab: 'cluster' }) },
    { label: "back-updekking: welke vm/ct op hoeveel pbs'en, pbs-sync", run: () => dash.open('health', { tab: 'backups' }) },
    { label: 'nodes van het dashboard: versie, klok, schijf, vip, secret.key', run: () => dash.open('health', { tab: 'homepage' }) },
    { label: 'huisstijl: logo, naam en accentkleur (plugins)', run: () => dash.open('huisstijl') },
    { label: 'widgets: taken, alarmen, back-ups, NAS, weer, agenda (plugin)', run: () => dash.open('widgets') },
    { label: 'bewerken aan/uit', run: () => (dash.editing = !dash.editing) },
    { label: 'alleen problemen: tegels die down zijn of twijfelen', run: () => (dash.problemsOnly = !dash.problemsOnly) },
    { label: 'effecten aan/uit (achtergrond, gloed, vuur, bliksem, ...)', run: () => { dash.setFx(!dash.fx); if (dash.fx) storm() } },
  ]
  let quick = $state([])
  let quickAt = 0
  let quickMsg = $state('')
  let quickBusy = $state(false)
  async function loadQuick() {
    if (Date.now() - quickAt < 60000) return
    quickAt = Date.now()
    try { quick = await api('/actions') } catch { quickAt = 0 }
  }
  $effect(() => { if (query.trim() && !web) loadQuick(); else quickMsg = '' })
  let actionResults = $derived.by(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
    if (!words.length || web) return []
    const hit = (text) => words.every((w) => text.toLowerCase().includes(w))
    return [
      ...COMMANDS.filter((c) => hit(c.label)).map((c) => ({ ...c, kind: 'cmd' })),
      ...quick.filter((a) => hit(`${a.service} ${a.label} ${a.target || ''} ${a.id}`)).map((a) => ({ ...a, kind: 'act' })),
    ].slice(0, 8)
  })
  async function runQuick(a) {
    if (a.kind === 'cmd') {
      query = ''
      a.run()
      return
    }
    const what = `${a.label} ${a.target || ''}`.trim()
    if (a.confirm && !(await ask(`${a.service}: ${what}?`, { ok: 'Uitvoeren', danger: !!a.danger }))) return
    quickBusy = true
    try {
      const r = await withReauth(() => (a.endpoint
        ? api(a.endpoint, { method: 'POST' })
        : api(`/services/${a.service_id}/integration/action`, { method: 'POST', body: { action: a.id, params: a.params } })))
      quickMsg = `✓ ${a.service}: ${r.message}`
      storm()
      quickAt = 0
      setTimeout(() => { dash.refresh(['widgets']); if (query.trim()) loadQuick() }, 1500)
    } catch (e) {
      quickMsg = `✕ ${a.service}: ${e.message}`
      flash(RED)
    } finally {
      quickBusy = false
    }
  }

  /** Enter in de zoekbalk: de eerste tegel, actie of vondst. */
  // Ronde 26 nr. 6: met de pijltjes door de resultaten. ↓ uit het zoekveld komt op het eerste, ↑ op het eerste gaat
  // terug naar het zoekveld, Escape ook.
  let root = $state()
  const focusables = () => [...(root?.querySelectorAll('a[href], button:not([disabled])') || [])]
    .filter((el) => el.offsetParent !== null)
  const toInput = () => document.querySelector('input.search')?.focus()
  export function focusFirst() {
    focusables()[0]?.focus()
  }
  $effect(() => {
    if (!root) return
    const nav = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); toInput(); return }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      const all = focusables()
      const i = all.indexOf(document.activeElement)
      if (i < 0) return
      e.preventDefault()
      if (e.key === 'ArrowUp' && i === 0) toInput()
      else all[Math.max(0, Math.min(all.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]?.focus()
    }
    root.addEventListener('keydown', nav)
    return () => root.removeEventListener('keydown', nav)
  })

  export function first() {
    if (web) return webSearch()
    if (results[0]?.url) window.open(results[0].url, '_blank', 'noopener')
    else if (actionResults[0]) runQuick(actionResults[0])
    else if (foundGroups[0]) openFound(foundGroups[0].kind, foundGroups[0].items[0])
  }
</script>

{#snippet foundGroup(g)}
  <div class="fgrp">
    <span class="lbl">{g.label}{g.more ? ` · nog ${g.more}` : ''}</span>
    {#each g.items as it, i (i)}
      <button class="frow" onclick={() => openFound(g.kind, it)}>
        <span class="ft" class:e={it.severity <= 3 || it.status === 'fout'} class:w={it.severity === 4 || it.status === 'gemist'}>{it.title}</span>
        {#if it.sub}<small>{it.sub}</small>{/if}
      </button>
    {/each}
  </div>
{/snippet}

<!-- Ronde 30 nr. 4: elke klik op een resultaat of actie onthoudt de zoekopdracht (Dashboard: recent). -->
<div class="sp" bind:this={root} onclickcapture={(e) => { if (e.target.closest?.('button, a')) onpick?.() }}>
{#if web}
<Card title="zoeken op het web" class="results">
  <div class="pad web">
    {#if webTerm}
      <button class="act" onclick={webSearch}><span class="src">{plug.zoeken ? 'zoeken' : engine.naam}</span>{webTerm}</button>
      <p class="hint">{plug.zoeken ? 'Enter zoekt via de homepage (DuckDuckGo en je andere bronnen), zonder tracking.' : `Enter opent ${engine.naam} in een nieuw tabblad.`} Pas dan gaat de zoekterm naar buiten.</p>
    {:else}
      <p class="hint">Typ na het vraagteken wat je op het web wil zoeken, en druk Enter.</p>
    {/if}
  </div>
</Card>
{:else}
<Card title={`grep -i "${query.trim()}"`} class="results">
  {#if helpMode}
    <div class="pad help" role="group" aria-label="zoektips">
      {#each HELP as [q, uitleg] (q)}
        <p><button class="act" onclick={() => tryExample(q)}><code>{q}</code></button> <span class="hint">{uitleg}</span></p>
      {/each}
      <p class="hint">Gewone tekst zoekt in namen, adressen, notities, cronjobs, SSH-hosts, apparaten en logregels.</p>
    </div>
  {/if}
  {#if maintTag}
    <div class="acts" role="group" aria-label="onderhoud voor #{maintTag.tag}">
      <span class="src">onderhoud voor #{maintTag.tag} ({maintTag.n})</span>
      {#each [[30, '30 min'], [60, '1 u'], [240, '4 u'], [1440, '1 dag'], [0, 'stoppen']] as [m, l] (m)}
        <button class="act" onclick={() => tagMaintenance(m)}>{l}</button>
      {/each}
      {#if !dash.viewer}
        <button class="act" onclick={tagExport} title="Alleen de tegels met deze tag als YAML">export</button>
        <button class="act" onclick={() => tagRename(false)}>hernoemen…</button>
        <button class="act danger" onclick={() => tagRename(true)}>tag weghalen</button>
      {/if}
      {#if maintMsg}<span class="qmsg" class:bad={maintMsg.startsWith('✕')}>{maintMsg}</span>{/if}
    </div>
  {/if}
  {#if tagMsg && tagMsg.q === query.trim()}
    <p class="qmsg tagmsg" class:bad={tagMsg.text.startsWith('✕')} role="status">{tagMsg.text}</p>
  {/if}
  {#if isHits.length}
    <div class="acts tagrow" role="group" aria-label="filters">
      {#each isHits as f (f)}<button class="act" onclick={() => chooseIs(f)}>is:{f}</button>{/each}
    </div>
  {/if}
  {#if tagHits.length}
    <div class="acts tagrow" role="group" aria-label="tags">
      {#each tagHits as t (t.tag)}
        <button class="act" onclick={() => chooseTag(t.tag)}>#{t.tag} <span class="src">{t.n}</span></button>
      {/each}
    </div>
  {/if}
  {#if actionResults.length || quickMsg}
    <div class="acts">
      {#each actionResults as a}
        <button class="act" class:danger={a.danger} disabled={quickBusy} onclick={() => runQuick(a)}>
          {#if a.kind === 'cmd'}<span class="src">dashboard</span>{a.label}
          {:else}<span class="src">{a.service}</span>{a.label} <b>{a.target || ''}</b>{/if}
        </button>
      {/each}
      {#if quickMsg}<span class="qmsg" class:bad={quickMsg.startsWith('✕')}>{quickMsg}</span>{/if}
    </div>
  {/if}
  {#each foundGroups.filter((g) => g.kind === 'lookup') as g (g.kind)}{@render foundGroup(g)}{/each}
  {#if plug.ipreputatie && publicIp(query.trim())}
    <!-- Plugin IP-reputatie: een publiek IP-adres in het zoekveld, dan meteen nagaan bij CrowdSec, AbuseIPDB en GreyNoise. -->
    <div class="pad"><button class="act" onclick={() => { dash.open('ipreputatie', { ip: query.trim() }); query = '' }}><span class="src">reputatie</span>{query.trim()}</button></div>
  {/if}
  <div class="tiles pad">
    {#each results as s (s.id)}
      <ServiceTile service={s} status={dash.status[s.id]} widget={dash.widgets[s.id]} updates={dash.updates.by_service[s.id]}
                   zbx={dash.zbx[s.id]} editing={dash.editing} onedit={(svc) => dash.open('service', { service: svc })}
                   ondetail={(svc) => dash.open('detail', { service: svc })} />
    {:else}
      {#if !actionResults.length && !foundGroups.length && !tagHits.length && !isHits.length && !helpMode}
        <!-- Ronde 6 nr. 9: niets gevonden, dan de tip dat ?vraag op het web zoekt, met een knop die het meteen doet.
             De zoekterm gaat pas naar buiten na de klik. -->
        <div class="none">
          <p class="hint">Niets gevonden. Tip: begin met <code>?</code> om op het web te zoeken, of typ <code>help</code> voor alle zoektips.</p>
          <button class="act" onclick={() => openWeb(query.trim())}><span class="src">{plug.zoeken ? 'zoeken' : engine.naam}</span>{query.trim()}</button>
        </div>
      {/if}
    {/each}
  </div>
  {#each foundGroups.filter((g) => g.kind !== 'lookup') as g (g.kind)}{@render foundGroup(g)}{/each}
</Card>
{/if}
</div>

<style>
  .sp { display: contents }
  :global(.results) { margin-top: 18px }
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(165px, 1fr)); gap: 8px }
  .pad { padding: 12px }
  .acts { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 12px 12px 0 }
  .act { display: inline-flex; gap: 8px; align-items: baseline; padding: 6px 10px; border-radius: 9px; cursor: pointer;
         background: var(--fill); border: 1px solid var(--line-2); color: var(--text); font-size: 12.5px; text-align: left }
  .act:hover { background: var(--fill-h); color: #fff }
  .act.danger:hover { border-color: var(--err); color: var(--err) }
  .act:disabled { opacity: .5; cursor: progress }
  .act .src { color: var(--muted); font-size: 11.5px }
  .act b { font-weight: 500; color: var(--text-h) }
  .qmsg { font-size: 12px; color: var(--ok); margin-left: 4px }
  .none { grid-column: 1 / -1; display: flex; flex-direction: column; gap: 8px; align-items: flex-start }
  .qmsg.bad { color: var(--err) }
  .tagmsg { margin: 4px 0 8px }
  .help p { margin: 4px 0 }
  .fgrp { padding: 10px 12px 0; display: flex; flex-direction: column }
  .frow { all: unset; cursor: pointer; display: flex; gap: 10px; align-items: baseline; padding: 5px 8px; border-radius: 8px;
          border-top: 1px solid var(--line); min-width: 0 }
  .frow:hover, .frow:focus-visible { background: var(--fill-h) }
  .ft { color: var(--text-h); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 55% }
  .ft.e { color: var(--err) }
  .ft.w { color: var(--mid) }
  .frow small { color: var(--muted); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0 }
  @media (max-width: 640px) {
    .frow { flex-direction: column; gap: 1px }
    .ft { max-width: 100% }
    .frow small { max-width: 100% }
  }
  @media (max-width: 560px) {
    .tiles { grid-template-columns: repeat(auto-fill, minmax(138px, 1fr)) }
  }
</style>
