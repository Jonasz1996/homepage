<script>
  import { api } from './api.js'
  import CopyCmd from './CopyCmd.svelte'
  import Modal from './Modal.svelte'
  import { allTags, serviceMatches, tagKey } from './tags.js'

  // ⚙ → Openbare statuspagina: welke tegels op /status staan, zonder login (BACKLOG ronde 1 nr. 2).
  let { services = [], onclose } = $props()

  let cfg = $state(null)
  let names = $state({})
  let secties = $state({})
  const bestaand = $derived([...new Set(Object.values(secties).map((x) => (x || '').trim()).filter(Boolean))])
  let picked = $state(new Set())
  let filter = $state('')
  let error = $state('')
  let msg = $state('')
  let badgeFor = $state(null)
  const origin = location.origin
  const saved = $derived(new Set((cfg?.tiles || []).map((t) => t.id)))

  async function load() {
    try {
      cfg = await api('/statuspagina')
      picked = new Set(cfg.tiles.map((t) => t.id))
      uitleg = Object.fromEntries((cfg.storingen || []).map((x) => [x.key, x.uitleg || '']))
      names = Object.fromEntries(cfg.tiles.map((t) => [t.id, t.name]))
      secties = Object.fromEntries(cfg.tiles.map((t) => [t.id, t.sectie || '']))
    } catch (e) { error = e.message }
  }
  load()

  const shown = $derived(services.filter((s) => !filter.trim() || serviceMatches(s, filter)))
  // Ronde 23 nr. 3: alle tegels met een tag in één keer kiezen.
  const tagList = $derived(allTags(services))
  let addTag = $state('')
  // Ronde 24 nr. 8: of in één keer weer uitvinken. Hoofdletters en spatie/_ tellen niet, zoals in het zoekveld.
  function pickTag(on = true) {
    const t = tagKey(addTag)
    if (!t) return
    const s = new Set(picked)
    let n = 0
    for (const x of services) {
      if (!(x.tags || []).some((y) => tagKey(y) === t) || s.has(x.id) === on) continue
      on ? s.add(x.id) : s.delete(x.id)
      n++
    }
    picked = s
    msg = `${n} tegels met #${addTag} ${on ? 'erbij gekozen' : 'uitgevinkt'} (nog niet opgeslagen).`
  }
  function toggle(id) {
    const s = new Set(picked)
    s.has(id) ? s.delete(id) : s.add(id)
    picked = s
  }

  // Uitleg bij een storing (ronde 6 nr. 4): op de pagina en in de feed.
  let uitleg = $state({})
  let uitlegMsg = $state('')
  async function saveUitleg(x) {
    uitlegMsg = ''
    try {
      const r = await api('/statuspagina/uitleg', { method: 'PUT', body: { key: x.key, tekst: (uitleg[x.key] ?? '').trim() } })
      x.uitleg = r.uitleg
      uitlegMsg = r.uitleg ? `Uitleg bij ${x.name} bewaard.` : `Uitleg bij ${x.name} weg.`
    } catch (err) { error = err.message }
  }
  const when = (t) => new Date(t).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' })

  async function save(e) {
    e?.preventDefault()
    msg = ''
    try {
      const tiles = services.filter((s) => picked.has(s.id)).map((s) => ({ id: s.id, name: (names[s.id] || '').trim(), sectie: (secties[s.id] || '').trim() }))
      cfg = await api('/statuspagina', { method: 'PUT', body: { enabled: cfg.enabled, title: cfg.title, intro: cfg.intro, tiles, bericht: cfg.bericht, bericht_niveau: cfg.bericht_niveau, indexeren: cfg.indexeren, responstijd: cfg.responstijd } })
      msg = cfg.enabled ? `Opgeslagen: ${tiles.length} tegels op /status.` : 'Opgeslagen (de pagina staat uit).'
      error = ''
    } catch (err) { error = err.message }
  }
</script>

<Modal title="openbare statuspagina" {onclose} wide>
  <p class="hint">Een pagina zonder login op <a href="/status" target="_blank" rel="noopener">/status</a>, zoals de
    statuspagina van Uptime Kuma: per gekozen tegel alleen een naam, werkt/storing/onderhoud en de uptime over 24 uur en
    7 dagen. Geen adressen, fouten of notities. Staat Authentik als forward-auth voor het dashboard in NPM, zet daar dan
    een uitzondering voor <code>/status</code>, <code>/api/openbaar/</code> en <code>/assets/</code> als het ook zonder
    login moet (zie de handleiding <code>docs/statuspagina.md</code>). Per tegel
    op de pagina kan je een sectie geven (een kop, zoals de groepen bij Uptime Kuma). Per tegel zijn er ook badges (status, uptime, ping en certificaat) voor een README of wiki, en de storingen staan ook in een feed:
    <code>/api/openbaar/status.atom</code>.</p>
  {#if error}<p class="e">{error}</p>{/if}
  {#if cfg}
    <form onsubmit={save}>
      <label class="chk"><input type="checkbox" bind:checked={cfg.enabled} /> statuspagina aan</label>
      <label class="chk"><input type="checkbox" bind:checked={cfg.indexeren} /> mag in zoekmachines (Google, ...); standaard niet</label>
      <label class="chk"><input type="checkbox" bind:checked={cfg.responstijd} /> gemiddelde responstijd van 24 uur tonen</label>
      <div class="row">
        <label class="lbl">Titel <input bind:value={cfg.title} maxlength="80" /></label>
        <label class="lbl grow">Uitleg bovenaan (optioneel) <input bind:value={cfg.intro} maxlength="500" /></label>
      </div>
      <div class="row">
        <label class="lbl grow">Bericht bovenaan (bv. gepland onderhoud; leeg: geen) <input bind:value={cfg.bericht} maxlength="500" /></label>
        <label class="lbl">soort <select bind:value={cfg.bericht_niveau}><option value="info">info</option><option value="onderhoud">onderhoud</option><option value="storing">storing</option></select></label>
      </div>
      <div class="row">
        <input type="search" placeholder="tegels filteren (ook #tag)" bind:value={filter} aria-label="Tegels filteren" />
        <span class="hint">{picked.size} gekozen</span>
        {#if tagList.length}
          <select bind:value={addTag} aria-label="Tag om te kiezen">
            <option value="">tag…</option>
            {#each tagList as t (t.tag)}<option value={t.tag}>#{t.tag} ({t.n})</option>{/each}
          </select>
          <button type="button" class="mini" disabled={!addTag} onclick={() => pickTag(true)}>alle met die tag kiezen</button>
          <button type="button" class="mini" disabled={!addTag} onclick={() => pickTag(false)}>uitvinken</button>
        {/if}
      </div>
      <ul class="list">
        {#each shown as s (s.id)}
          <li>
            <label><input type="checkbox" checked={picked.has(s.id)} onchange={() => toggle(s.id)} /> {s.name}</label>
            {#if picked.has(s.id)}
              <input class="pub" placeholder="naam op de pagina (leeg: {s.name})" bind:value={names[s.id]} maxlength="80"
                     aria-label="Openbare naam voor {s.name}" />
              <input class="sct" placeholder="sectie (optioneel)" bind:value={secties[s.id]} maxlength="60" list="sp-secties"
                     aria-label="Sectie voor {s.name}" />
              {#if cfg.enabled && saved.has(s.id)}
                <button type="button" class="mini" onclick={() => (badgeFor = badgeFor === s.id ? null : s.id)}>badge</button>
              {/if}
            {/if}
            {#if badgeFor === s.id}
              <div class="badge">
                <img src="/api/openbaar/badge/{s.id}.svg" alt="status" /> <img src="/api/openbaar/badge/{s.id}/uptime.svg" alt="uptime" /> <img src="/api/openbaar/badge/{s.id}/ping.svg" alt="ping" /> <img src="/api/openbaar/badge/{s.id}/certificaat.svg" alt="certificaat" />
                <CopyCmd cmd={`![status](${origin}/api/openbaar/badge/${s.id}.svg) ![uptime](${origin}/api/openbaar/badge/${s.id}/uptime.svg) ![ping](${origin}/api/openbaar/badge/${s.id}/ping.svg) ![certificaat](${origin}/api/openbaar/badge/${s.id}/certificaat.svg)`} />
                <p class="help">Met <code>?label=</code> een eigen tekst links; uptime ook over <code>?dagen=7</code> of <code>30</code>, ping over <code>?uur=24</code>.</p>
              </div>
            {/if}
          </li>
        {/each}
      </ul>
      <datalist id="sp-secties">{#each bestaand as x (x)}<option value={x}></option>{/each}</datalist>
      {#if msg}<p class="ok">{msg}</p>{/if}
      <button class="btn">Opslaan</button>
    </form>
    {#if cfg.storingen?.length}
      <h4 class="sh">Storingen van de week: uitleg</h4>
      <p class="hint">Een korte uitleg bij een storing ("schijf vervangen, werkt weer") staat op de pagina en in de feed.</p>
      <ul class="list">
        {#each cfg.storingen as x (x.key)}
          <li>
            <span class="inc">{x.name} · {when(x.van)}{x.tot ? '' : ', loopt nog'}</span>
            <input class="pub" placeholder="uitleg (leeg: geen)" bind:value={uitleg[x.key]} maxlength="300"
                   aria-label="Uitleg bij {x.name} van {when(x.van)}" />
            <button type="button" class="mini" onclick={() => saveUitleg(x)}>bewaren</button>
          </li>
        {/each}
      </ul>
      {#if uitlegMsg}<p class="ok">{uitlegMsg}</p>{/if}
    {/if}
  {/if}
</Modal>

<style>
  .hint { color: var(--muted); font-size: 12px }
  .e { color: var(--err); font-size: 13px }
  .ok { color: var(--ok, #7fd99a); font-size: 13px }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 13px; margin: 8px 0 }
  .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; margin: 8px 0 }
  .lbl { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--muted) }
  .grow { flex: 1 1 260px }
  .list { list-style: none; padding: 0; margin: 6px 0 12px; max-height: 46vh; overflow: auto }
  .list li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 5px 8px; border-radius: 8px; margin-bottom: 3px; background: var(--fill); font-size: 13px }
  .list label { display: flex; gap: 6px; align-items: center; cursor: pointer; flex: 1 1 200px }
  .pub { flex: 1 1 200px; font-size: 12px }
  .sct { flex: 0 1 150px; font-size: 12px }
  .sh { margin: 14px 0 2px; font-size: 13px }
  .inc { flex: 0 1 220px; font-size: 12.5px }
  .badge { flex: 1 1 100%; display: grid; gap: 6px }
</style>
