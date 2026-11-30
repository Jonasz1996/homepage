<script>
  import { api } from './api.js'
  import CopyCmd from './CopyCmd.svelte'
  import Modal from './Modal.svelte'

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
      names = Object.fromEntries(cfg.tiles.map((t) => [t.id, t.name]))
      secties = Object.fromEntries(cfg.tiles.map((t) => [t.id, t.sectie || '']))
    } catch (e) { error = e.message }
  }
  load()

  const shown = $derived(services.filter((s) => !filter || s.name.toLowerCase().includes(filter.toLowerCase())))
  function toggle(id) {
    const s = new Set(picked)
    s.has(id) ? s.delete(id) : s.add(id)
    picked = s
  }

  async function save(e) {
    e?.preventDefault()
    msg = ''
    try {
      const tiles = services.filter((s) => picked.has(s.id)).map((s) => ({ id: s.id, name: (names[s.id] || '').trim(), sectie: (secties[s.id] || '').trim() }))
      cfg = await api('/statuspagina', { method: 'PUT', body: { enabled: cfg.enabled, title: cfg.title, intro: cfg.intro, tiles, bericht: cfg.bericht, bericht_niveau: cfg.bericht_niveau, indexeren: cfg.indexeren } })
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
    op de pagina kan je een sectie geven (een kop, zoals de groepen bij Uptime Kuma). Per tegel is er ook een badge (status en uptime) voor een README of wiki, en de storingen staan ook in een feed:
    <code>/api/openbaar/status.atom</code>.</p>
  {#if error}<p class="e">{error}</p>{/if}
  {#if cfg}
    <form onsubmit={save}>
      <label class="chk"><input type="checkbox" bind:checked={cfg.enabled} /> statuspagina aan</label>
      <label class="chk"><input type="checkbox" bind:checked={cfg.indexeren} /> mag in zoekmachines (Google, ...); standaard niet</label>
      <div class="row">
        <label class="lbl">Titel <input bind:value={cfg.title} maxlength="80" /></label>
        <label class="lbl grow">Uitleg bovenaan (optioneel) <input bind:value={cfg.intro} maxlength="500" /></label>
      </div>
      <div class="row">
        <label class="lbl grow">Bericht bovenaan (bv. gepland onderhoud; leeg: geen) <input bind:value={cfg.bericht} maxlength="500" /></label>
        <label class="lbl">soort <select bind:value={cfg.bericht_niveau}><option value="info">info</option><option value="onderhoud">onderhoud</option><option value="storing">storing</option></select></label>
      </div>
      <div class="row">
        <input type="search" placeholder="tegels filteren" bind:value={filter} aria-label="Tegels filteren" />
        <span class="hint">{picked.size} gekozen</span>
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
                <img src="/api/openbaar/badge/{s.id}.svg" alt="status" /> <img src="/api/openbaar/badge/{s.id}/uptime.svg" alt="uptime" /> <img src="/api/openbaar/badge/{s.id}/ping.svg" alt="ping" />
                <CopyCmd cmd={`![status](${origin}/api/openbaar/badge/${s.id}.svg) ![uptime](${origin}/api/openbaar/badge/${s.id}/uptime.svg) ![ping](${origin}/api/openbaar/badge/${s.id}/ping.svg)`} />
              </div>
            {/if}
          </li>
        {/each}
      </ul>
      <datalist id="sp-secties">{#each bestaand as x (x)}<option value={x}></option>{/each}</datalist>
      {#if msg}<p class="ok">{msg}</p>{/if}
      <button class="btn">Opslaan</button>
    </form>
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
  .badge { flex: 1 1 100%; display: grid; gap: 6px }
</style>
