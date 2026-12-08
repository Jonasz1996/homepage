<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Plugin Actieve bans (Jonas, 2026-12-08): wat CrowdSec nu blokkeert, via de LAPI met een bouncer-sleutel (alleen
  // lezen). Backend: backend/app/routers/bans.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let busy = $state(false)
  let lapi = $state('')
  let key = $state('')
  let ok = $state('')

  const fill = (x) => { d = x; lapi = x.instellingen.lapi || '' }
  onMount(async () => { try { fill(await api('/bans')) } catch (e) { error = e.message } })

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { fill(await fn()); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const vernieuw = () => run(() => api('/bans/vernieuwen', { method: 'POST' }))
  const bewaar = () => run(async () => {
    const body = { lapi: lapi.trim() }
    if (key.trim()) body.bouncer_key = key.trim()
    const r = await api('/bans/settings', { method: 'PUT', body })
    key = ''
    return r
  }, 'Bewaard.')
  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
  const n = (x) => x?.toLocaleString('nl-BE')
  const unsaved = () => !!d && (!!key.trim() || lapi.trim() !== (d.instellingen.lapi || ''))
</script>

<Modal title="actieve bans" {onclose} guard={unsaved}>
  <p class="hint">Wat CrowdSec nu blokkeert, via de lokale API (LAPI) met een bouncer-sleutel. Die mag alleen lezen:
    vanaf hier kan je niets bannen of vrijgeven.</p>
  {#if d}
    {#if d.data}
      <p class="meta"><span class="big">{n(d.data.bans)}</span> actieve bans
        <span class="hint small">({n(d.data.aantal)} beslissingen, {n(d.data.eigen)} uit eigen detectie · {when(d.ts)})</span>
        {#if d.verouderd}<span class="tag">verouderd</span>{/if}
        <button class="mini" disabled={busy} onclick={vernieuw}>{busy ? 'Bezig…' : 'Vernieuwen'}</button></p>
      <div class="cols">
        <div><h3 class="h">Herkomst</h3><ul>{#each d.data.herkomst as h (h.key)}<li>{h.naam} <b>{n(h.n)}</b></li>{/each}</ul></div>
        <div><h3 class="h">Scenario's (eigen)</h3><ul>{#each d.data.scenarios as s (s.naam)}<li>{s.naam} <b>{n(s.n)}</b></li>{:else}<li class="hint">geen</li>{/each}</ul></div>
        {#if d.data.landen.length}<div><h3 class="h">Landen</h3><ul>{#each d.data.landen as l (l.naam)}<li>{l.naam} <b>{n(l.n)}</b></li>{/each}</ul></div>{/if}
      </div>
      {#if d.data.nieuwste.length}
        <h3 class="h">Nieuwste eigen beslissingen</h3>
        <ul class="lst">{#each d.data.nieuwste as b, i (i)}<li><code>{b.waarde}</code> · {b.type} · {b.scenario}{b.duur ? ` · nog ${b.duur}` : ''}</li>{/each}</ul>
      {/if}
      <p class="hint small">Een bouncer-sleutel geeft geen land per IP: alleen bans op een heel land staan onder Landen.</p>
    {/if}
    {#if d.fout}<p class="err small">Laatste poging mislukt{d.fout_ts ? ` (${when(d.fout_ts)})` : ''}: {d.fout}</p>{/if}
    <h3 class="h">Instellingen</h3>
    <label class="lbl" for="bn-lapi">adres van de LAPI</label>
    <input id="bn-lapi" type="url" bind:value={lapi} placeholder="http://192.168.x.x:8080" autocomplete="off" />
    <label class="lbl" for="bn-key">bouncer-sleutel {d.instellingen.bouncer_key ? `(${d.instellingen.bouncer_key})` : ''}</label>
    <input id="bn-key" type="password" bind:value={key} placeholder={d.instellingen.bouncer_key ? 'leeg laten = ongewijzigd' : 'cscli bouncers add homepage-dashboard'} autocomplete="new-password" />
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>Bewaren</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">Laden…</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline }
  .big { font-size: 22px; color: var(--text-h) }
  .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px }
  .cols ul, .lst { margin: 0; padding-left: 16px; font-size: 12.5px }
  .h { margin: 12px 0 4px; font-size: 14px; color: var(--text-h) }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--mid); color: var(--mid); border-radius: 5px }
  .small { font-size: 12px }
  .good { color: var(--ok, #8fd6a4) }
</style>
