<script>
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { plug } from './plugins.svelte.js'

  // Tegels opruimen in bulk: alles in het archief (weg in ClusterForge) en wat al dagen down is. Aanvinken, één keer
  // bevestigen, weg. Een ClusterForge-tegel blijft daarna weg bij de sync (onderaan terug te zetten).
  let { onclose, ondone } = $props()

  let days = $state(7)
  let list = $state([])
  let hidden = $state([])
  let picked = $state(new Set())
  let error = $state('')
  let done = $state('')
  let busy = $state(false)
  let loaded = $state(false)
  let auto = $state(null)
  // Plugin Iconen raden: tegels zonder icoon waarvoor we er een kennen.
  let iconen = $state([])
  async function loadIconen() {
    if (!plug.autoicoon) { iconen = []; return }
    try { iconen = (await api('/opruimen/iconen')).items } catch { iconen = [] }
  }
  $effect(() => { loadIconen() })
  async function applyIconen() {
    busy = true
    try {
      const r = await api('/opruimen/iconen', { method: 'POST' })
      done = `${r.changed} tegel${r.changed === 1 ? '' : 's'} kreeg een icoon.`
      await loadIconen()
      ondone?.()
    } catch (e) { error = e.message } finally { busy = false }
  }

  const REASON = { archief: 'archief', container: 'container weg', down: 'down', dubbel: 'dubbel' }
  const when = (t) => (t ? new Date(t).toLocaleDateString('nl-BE', { dateStyle: 'short' }) : '')

  async function load() {
    try {
      const r = await api(`/opruimen?days=${Number(days) || 7}`)
      list = r.candidates
      hidden = r.hidden
      auto ??= r.auto
      picked = new Set([...picked].filter((id) => list.some((c) => c.id === id)))
      error = ''
    } catch (e) { error = e.message }
    loaded = true
  }
  load()

  function toggle(id) {
    const s = new Set(picked)
    s.has(id) ? s.delete(id) : s.add(id)
    picked = s
  }
  const pickAll = (reason) => (picked = new Set([...picked, ...list.filter((c) => !reason || c.reason === reason).map((c) => c.id)]))
  const pickNone = () => (picked = new Set())

  async function go() {
    const chosen = list.filter((c) => picked.has(c.id))
    if (!chosen.length) return
    const names = chosen.slice(0, 12).map((c) => c.name).join(', ') + (chosen.length > 12 ? ` en ${chosen.length - 12} meer` : '')
    const cf = chosen.filter((c) => c.clusterforge).length
    const text = `${chosen.length} tegels weghalen: ${names}.` +
      (cf ? ` ${cf} daarvan komen uit ClusterForge; die maakt de sync niet opnieuw tot je ze hier terugzet.` : '') +
      ' Via Versies kan je de indeling van daarvoor terugzetten.'
    if (!(await ask(text, { title: 'tegels opruimen', ok: `${chosen.length} weghalen`, danger: true }))) return
    busy = true
    try {
      const r = await withReauth(() => api('/opruimen', { method: 'POST', body: { ids: chosen.map((c) => c.id) } }))
      done = `${r.removed} tegels weggehaald.`
      picked = new Set()
      await load()
      ondone?.()
    } catch (e) { error = e.message }
    busy = false
  }

  async function saveAuto() {
    try { auto = await api('/opruimen/auto', { method: 'PUT', body: { ...auto, archive_days: Number(auto.archive_days) || 14 } }) }
    catch (e) { error = e.message }
  }

  async function restore(c) {
    try {
      await api(`/opruimen/terug/${c.id}`, { method: 'POST' })
      done = `${c.name} staat terug in zijn groep.`
      await load()
      ondone?.()
    } catch (e) { error = e.message }
  }

  async function unhide(h) {
    try {
      await api(`/opruimen/verborgen/${encodeURIComponent(h.key)}`, { method: 'DELETE' })
      hidden = hidden.filter((x) => x.key !== h.key)
    } catch (e) { error = e.message }
  }
</script>

<Modal title="opruimen" {onclose} wide>
  {#if error}<p class="e">{error}</p>{/if}
  {#if done}<p class="ok">{done}</p>{/if}
  <p class="hint">Tegels in het archief (weg in ClusterForge), tegels uit Docker-labels waarvan de container weg is, tegels
    die al lang down zijn (zonder onderhoud of pauze) en
    tegels met dezelfde link als een andere. Vink aan wat weg mag en bevestig één keer. Wijst een tegel naar de verkeerde
    app, pas dan liever zijn link aan (✎ op de tegel).</p>
  <div class="row">
    <label class="sm">down sinds minstens <input type="number" min="1" max="365" bind:value={days} onchange={load} /> dagen</label>
    <button class="mini" onclick={() => pickAll('archief')} disabled={!list.some((c) => c.reason === 'archief')}>heel het archief</button>
    <button class="mini" onclick={() => pickAll()} disabled={!list.length}>alles</button>
    <button class="mini" onclick={pickNone} disabled={!picked.size}>niets</button>
    <button class="mini x" onclick={go} disabled={busy || !picked.size}>{picked.size} weghalen…</button>
  </div>
  {#if loaded && !list.length}<p class="hint">Niets op te ruimen.</p>{/if}
  <ul class="list">
    {#each list as c (c.id)}
      <li>
        <label>
          <input type="checkbox" checked={picked.has(c.id)} onchange={() => toggle(c.id)} />
          <span class="name">{c.name}</span>
          <span class="tag {c.reason}">{REASON[c.reason]}{c.since ? ` sinds ${when(c.since)}` : ''}</span>
          {#if c.clusterforge}<span class="tag">ClusterForge</span>{/if}
          <small>{c.group}{c.url ? ` · ${c.url}` : ''}{c.error ? ` · ${c.error}` : ''}</small>
          {#if c.terug}<button class="mini" onclick={(e) => { e.preventDefault(); restore(c) }}>terugzetten</button>{/if}
        </label>
      </li>
    {/each}
  </ul>
  {#if auto}
    <details class="auto">
      <summary>vanzelf{auto.npm || auto.docker || auto.archive ? ' (aan)' : ''}</summary>
      <label class="chk"><input type="checkbox" bind:checked={auto.npm} onchange={saveAuto} /> een nieuwe proxy host in NPM
        wordt vanzelf een tegel (groep <i>Nieuw</i>)</label>
      <label class="chk"><input type="checkbox" bind:checked={auto.docker} onchange={saveAuto} /> een container in Portainer
        met het label <code>homepage.name</code> wordt een tegel (ook <code>homepage.group</code>, <code>.href</code>,
        <code>.icon</code>, <code>.description</code>)</label>
      <label class="chk"><input type="checkbox" bind:checked={auto.archive} onchange={saveAuto} /> een tegel die al
        <input class="d" type="number" min="1" max="365" bind:value={auto.archive_days} onchange={saveAuto} /> dagen down is
        vanzelf naar het archief</label>
      <p class="hint">Elk half uur, met een melding en een versie. Nodes van Proxmox en PBS blijven staan. Een tegel in het
        archief zet je hierboven terug, of haal je echt weg.</p>
    </details>
  {/if}
  {#if iconen.length}
    <details class="auto">
      <summary>iconen raden ({iconen.length})</summary>
      <p class="hint">{iconen.slice(0, 12).map((i) => i.name).join(', ')}{iconen.length > 12 ? ` en ${iconen.length - 12} meer` : ''} hebben
        nog geen icoon; we kennen er een voor hun naam of adres.</p>
      <button class="btn alt" disabled={busy} onclick={applyIconen}>Iconen geven</button>
    </details>
  {/if}
  {#if hidden.length}
    <details>
      <summary>verborgen voor de ClusterForge-sync ({hidden.length})</summary>
      <p class="hint">Deze tegels haalde je weg terwijl ClusterForge ze nog kent. Zet je er een terug, dan maakt de volgende sync hem opnieuw.</p>
      <ul class="list">
        {#each hidden as h (h.key)}
          <li><span class="name">{h.name}</span> <small>{h.key}</small> <button class="mini" onclick={() => unhide(h)}>terugzetten</button></li>
        {/each}
      </ul>
    </details>
  {/if}
</Modal>

<style>
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 10px 0 }
  .sm { font-size: 12px; color: var(--muted) }
  .sm input { width: 64px }
  .list { list-style: none; padding: 0; margin: 6px 0 }
  .list li { padding: 6px 8px; border-radius: 8px; margin-bottom: 4px; background: var(--fill) }
  .list label { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; cursor: pointer }
  .name { font-weight: 600 }
  .tag { font-size: 11px; padding: 1px 6px; border-radius: 6px; background: var(--fill-h); color: var(--muted) }
  .tag.down { color: var(--err) }
  .tag.container { color: var(--warn, #ffcf6e) }
  .tag.dubbel { color: var(--warn, #ffcf6e) }
  small { color: var(--dim); font-size: 12px; word-break: break-all }
  details { margin-top: 12px }
  .chk { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 13px; margin: 6px 0 }
  .chk .d { width: 56px }
  summary { cursor: pointer; font-size: 13px }
  .e { color: var(--err); font-size: 13px }
  .ok { color: var(--ok, #7fd99a); font-size: 13px }
  .hint { color: var(--muted); font-size: 12px }
</style>
