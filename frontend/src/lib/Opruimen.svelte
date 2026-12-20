<script>
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { plug } from './plugins.svelte.js'
  import { dateLocale, t } from './i18n.js'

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
      done = t('opr.icoon', { n: r.changed })
      await loadIconen()
      ondone?.()
    } catch (e) { error = e.message } finally { busy = false }
  }

  const REASON = { archief: t('opr.r_archief'), container: t('opr.r_container'), down: 'down', dubbel: t('opr.r_dubbel') }
  const when = (ts) => (ts ? new Date(ts).toLocaleDateString(dateLocale(), { dateStyle: 'short' }) : '')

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
    const names = chosen.slice(0, 12).map((c) => c.name).join(', ') + (chosen.length > 12 ? ` ${t('opr.en_meer', { n: chosen.length - 12 })}` : '')
    const cf = chosen.filter((c) => c.clusterforge).length
    const text = t('opr.vraag', { n: chosen.length, namen: names }) +
      (cf ? ` ${t('opr.vraag_cf', { n: cf })}` : '') +
      ` ${t('opr.versies')}`
    if (!(await ask(text, { title: t('opr.titel_vraag'), ok: t('opr.weghalen', { n: chosen.length }), danger: true }))) return
    busy = true
    try {
      const r = await withReauth(() => api('/opruimen', { method: 'POST', body: { ids: chosen.map((c) => c.id) } }))
      done = t('opr.weggehaald', { n: r.removed })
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
      done = t('opr.terug', { naam: c.name })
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

<Modal title={t('opr.titel')} {onclose} wide>
  {#if error}<p class="e">{error}</p>{/if}
  {#if done}<p class="ok">{done}</p>{/if}
  <p class="hint">{t('opr.uitleg')}</p>
  <div class="row">
    <label class="sm">{t('opr.down_sinds')} <input type="number" min="1" max="365" bind:value={days} onchange={load} /> {t('opr.dagen')}</label>
    <button class="mini" onclick={() => pickAll('archief')} disabled={!list.some((c) => c.reason === 'archief')}>{t('opr.heel_archief')}</button>
    <button class="mini" onclick={() => pickAll()} disabled={!list.length}>{t('cve.alles')}</button>
    <button class="mini" onclick={pickNone} disabled={!picked.size}>{t('discover.niets_k')}</button>
    <button class="mini x" onclick={go} disabled={busy || !picked.size}>{t('opr.weghalen', { n: picked.size })}…</button>
  </div>
  {#if loaded && !list.length}<p class="hint">{t('opr.niets')}</p>{/if}
  <ul class="list">
    {#each list as c (c.id)}
      <li>
        <label>
          <input type="checkbox" checked={picked.has(c.id)} onchange={() => toggle(c.id)} />
          <span class="name">{c.name}</span>
          <span class="tag {c.reason}">{REASON[c.reason]}{c.since ? ` ${t('devices.sinds', { datum: when(c.since) })}` : ''}</span>
          {#if c.clusterforge}<span class="tag">ClusterForge</span>{/if}
          <small>{c.group}{c.url ? ` · ${c.url}` : ''}{c.error ? ` · ${c.error}` : ''}</small>
          {#if c.terug}<button class="mini" onclick={(e) => { e.preventDefault(); restore(c) }}>{t('att.terugzetten')}</button>{/if}
        </label>
      </li>
    {/each}
  </ul>
  {#if auto}
    <details class="auto">
      <summary>{t('opr.vanzelf')}{auto.npm || auto.docker || auto.archive ? ` (${t('cfb.aan')})` : ''}</summary>
      <label class="chk"><input type="checkbox" bind:checked={auto.npm} onchange={saveAuto} /> {@html t('opr.auto_npm')}</label>
      <label class="chk"><input type="checkbox" bind:checked={auto.docker} onchange={saveAuto} /> {@html t('opr.auto_docker')}</label>
      <label class="chk"><input type="checkbox" bind:checked={auto.archive} onchange={saveAuto} /> {t('opr.auto_archief1')}
        <input class="d" type="number" min="1" max="365" bind:value={auto.archive_days} onchange={saveAuto} /> {t('opr.auto_archief2')}</label>
      <p class="hint">{t('opr.auto_uitleg')}</p>
    </details>
  {/if}
  {#if iconen.length}
    <details class="auto">
      <summary>{t('opr.iconen', { n: iconen.length })}</summary>
      <p class="hint">{t('opr.iconen_uitleg', { namen: iconen.slice(0, 12).map((i) => i.name).join(', ') + (iconen.length > 12 ? ` ${t('opr.en_meer', { n: iconen.length - 12 })}` : '') })}</p>
      <button class="btn alt" disabled={busy} onclick={applyIconen}>{t('opr.iconen_geven')}</button>
    </details>
  {/if}
  {#if hidden.length}
    <details>
      <summary>{t('opr.verborgen', { n: hidden.length })}</summary>
      <p class="hint">{t('opr.verborgen_uitleg')}</p>
      <ul class="list">
        {#each hidden as h (h.key)}
          <li><span class="name">{h.name}</span> <small>{h.key}</small> <button class="mini" onclick={() => unhide(h)}>{t('att.terugzetten')}</button></li>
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
