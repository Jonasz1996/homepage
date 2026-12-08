<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dash } from './dash.svelte.js'
  import Modal from './Modal.svelte'

  // Plugin Certificaten en domein (Jonas, 2026-12-08): geldige certificaten uit de CT-logs (crt.sh), alarm bij een
  // onbekende uitgever, en de vervaldatum van het domein (RDAP, uit Gezondheid). Backend: backend/app/routers/certdomein.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let busy = $state(false)
  let domeinen = $state('')
  let uitgevers = $state('')
  let melden = $state(true)
  let ok = $state('')

  const fill = (x) => { d = x; domeinen = x.instellingen.domeinen.join(', '); uitgevers = x.instellingen.uitgevers.join(', '); melden = x.instellingen.melden }
  onMount(async () => { try { fill(await api('/certdomein')) } catch (e) { error = e.message } })

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { fill(await fn()); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const split = (s) => s.split(',').map((x) => x.trim()).filter(Boolean)
  const vernieuw = () => run(() => api('/certdomein/vernieuwen', { method: 'POST' }))
  const bewaar = () => run(() => api('/certdomein/settings', { method: 'PUT', body: { domeinen: split(domeinen), uitgevers: split(uitgevers), melden } }), 'Bewaard.')
  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
  const unsaved = () => !!d && (domeinen !== d.instellingen.domeinen.join(', ') || uitgevers !== d.instellingen.uitgevers.join(', ') || melden !== d.instellingen.melden)
</script>

<Modal title="certificaten en domein" {onclose} wide guard={unsaved}>
  <p class="hint">Alle geldige certificaten voor je domein uit de openbare Certificate Transparency-logs (crt.sh), om de
    6 uur. Een certificaat van een uitgever die niet in je lijst staat, is een rode melding.
    <button class="mini" disabled={busy} onclick={vernieuw}>{busy ? 'Bezig (crt.sh is traag)…' : 'Vernieuwen'}</button></p>
  {#if d}
    {#each d.domeinen as x (x.domein)}
      <section class="dom">
        <h3 class="h">{x.domein} {#if x.verouderd}<span class="tag">verouderd</span>{/if}</h3>
        {#if x.rdap}
          <p class="small">Domein verloopt {x.rdap.expires ? `op ${x.rdap.expires} (over ${x.rdap.days_left} dagen)` : 'op een onbekende datum (vul ze in bij Gezondheid → Domeinen)'}{x.rdap.registrar ? ` · ${x.rdap.registrar}` : ''}
            · <button class="lnk" onclick={() => dash.open('health')}>Gezondheid</button></p>
        {:else}
          <p class="hint small">Vervaldatum: de eerste RDAP-ronde van Gezondheid → Domeinen loopt nog.</p>
        {/if}
        {#if x.fout}<p class="err small">crt.sh{x.fout_ts ? ` (${when(x.fout_ts)})` : ''}: {x.fout}</p>{/if}
        {#if x.data}
          <p>{x.data.aantal} geldige certificaten voor {x.data.aantal_namen} namen · {x.data.uitgevers.map((u) => `${u.naam} ${u.n}`).join(' · ')}
            <span class="hint small">· {when(x.ts)}</span></p>
          {#if x.data.eerst_verloopt}<p class="hint small">Eerst verloopt: {x.data.eerst_verloopt.naam} op {x.data.eerst_verloopt.tot}.</p>{/if}
          {#if x.data.vreemd.length}
            <p class="err">Onbekende uitgever:</p>
            <ul class="lst bad">
              {#each x.data.vreemd as c (c.id)}<li><a href={c.url} target="_blank" rel="noopener noreferrer">{c.naam}</a> · {c.uitgever} · {c.vanaf} tot {c.tot}</li>{/each}
            </ul>
          {/if}
          <p class="small">Nieuwste:</p>
          <ul class="lst">
            {#each x.data.nieuwste as c (c.id)}<li><a href={c.url} target="_blank" rel="noopener noreferrer">{c.naam}</a> · {c.uitgever} · {c.vanaf} tot {c.tot}</li>{/each}
          </ul>
        {/if}
      </section>
    {/each}
    <h3 class="h">Instellingen</h3>
    <label class="lbl" for="cd-dom">domeinen (met komma's)</label>
    <input id="cd-dom" bind:value={domeinen} autocomplete="off" />
    <label class="lbl" for="cd-uit">bekende uitgevers (organisatie in het certificaat bevat de naam)</label>
    <input id="cd-uit" bind:value={uitgevers} autocomplete="off" />
    <label class="chk"><input type="checkbox" bind:checked={melden} /> melden bij een onbekende uitgever</label>
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>Bewaren</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">Laden…</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .dom { border: 1px solid var(--line); border-radius: 9px; padding: 4px 10px 8px; margin-top: 8px }
  .dom p { margin: 3px 0 }
  .h { margin: 8px 0 4px; font-size: 14px; color: var(--text-h); display: flex; gap: 6px; align-items: center }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--mid); color: var(--mid); border-radius: 5px }
  .lst { margin: 0; padding-left: 18px; font-size: 12.5px }
  .lst.bad li { color: var(--err) }
  .lnk { all: unset; cursor: pointer; text-decoration: underline }
  .small { font-size: 12px }
  .good { color: var(--ok, #8fd6a4) }
</style>
