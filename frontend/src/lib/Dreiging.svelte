<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Plugin Dreigingsfeeds (Jonas, 2026-12-08): tellers uit abuse.ch, Spamhaus DROP en de Tor-exitlijst, en of je
  // publieke IP erop staat. Backend: backend/app/routers/dreiging.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let busy = $state(false)
  let key = $state('')
  let aan = $state([])
  let melden = $state(true)
  let ok = $state('')

  const fill = (x) => { d = x; aan = [...x.instellingen.feeds]; melden = x.instellingen.melden }
  onMount(async () => { try { fill(await api('/dreiging')) } catch (e) { error = e.message } })

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { fill(await fn()); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const vernieuw = () => run(() => api('/dreiging/vernieuwen', { method: 'POST' }))
  const bewaar = () => run(async () => {
    const body = { feeds: aan, melden }
    if (key.trim()) body.abusech_key = key.trim()
    const r = await api('/dreiging/settings', { method: 'PUT', body })
    key = ''
    return r
  }, 'Bewaard.')
  const wis = () => run(() => api('/dreiging/settings', { method: 'PUT', body: { feeds: aan, melden, abusech_key: '' } }))
  const flip = (f) => { aan = aan.includes(f) ? aan.filter((x) => x !== f) : [...aan, f] }
  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
  const n = (x) => x?.toLocaleString('nl-BE')
  const unsaved = () => !!d && (!!key.trim() || melden !== d.instellingen.melden || aan.join() !== d.instellingen.feeds.join())
</script>

<Modal title="dreigingsfeeds" {onclose} wide guard={unsaved}>
  <p class="hint">Tellers uit openbare dreigingsfeeds, om de 6 uur. Staat je publieke IP{d?.wan ? ` (${d.wan})` : ''} op
    Feodo, Spamhaus DROP of de Tor-lijst, dan krijg je een melding.
    <button class="mini" disabled={busy} onclick={vernieuw}>{busy ? 'Bezig…' : 'Vernieuwen'}</button></p>
  {#if d}
    <div class="cards">
      {#each d.feeds.filter((f) => f.aan) as f (f.feed)}
        <div class="card" class:hit={f.data?.wan_erop} class:old={f.verouderd}>
          <p class="t"><b>{f.naam}</b>{#if f.verouderd}<span class="tag">verouderd</span>{/if}</p>
          {#if f.data}
            <p class="big">{n(f.data.aantal)}</p>
            <p class="hint small">{f.uitleg}{f.data.online != null ? `, ${n(f.data.online)} online` : ''}</p>
            {#if f.data.top?.length}<p class="small">{f.data.top.map((t) => `${t.naam} ${t.n}`).join(' · ')}</p>{/if}
            {#if f.data.wan_erop}<p class="err small">Je publieke IP staat op deze lijst.</p>
            {:else if f.data.wan_erop === false}<p class="good small">Je publieke IP staat er niet op.</p>{/if}
            <p class="hint small">{when(f.ts)}</p>
          {/if}
          {#if f.fout}<p class="err small">{f.fout}</p>{/if}
        </div>
      {/each}
    </div>
    <h3 class="h">Instellingen</h3>
    <div class="row wrap">
      {#each d.feeds as f (f.feed)}<label class="chk"><input type="checkbox" checked={aan.includes(f.feed)} onchange={() => flip(f.feed)} aria-label="Feed {f.naam}" /> {f.naam}</label>{/each}
    </div>
    <label class="lbl" for="dr-key">Auth-Key van abuse.ch (gratis, auth.abuse.ch) {d.instellingen.abusech_key ? `(${d.instellingen.abusech_key})` : ''}</label>
    <div class="row">
      <input id="dr-key" type="password" bind:value={key} placeholder={d.instellingen.abusech_key ? 'leeg laten = ongewijzigd' : 'plakken'} autocomplete="new-password" />
      {#if d.instellingen.abusech_key}<button class="mini" onclick={wis}>wissen</button>{/if}
    </div>
    <label class="chk"><input type="checkbox" bind:checked={melden} /> melden als mijn publieke IP op een lijst staat</label>
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>Bewaren</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">Laden…</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px; margin-top: 8px }
  .card { border: 1px solid var(--line); border-left: 3px solid var(--ok, #3c9); border-radius: 9px; padding: 8px 10px }
  .card.old { border-left-color: var(--mid) } .card.hit { border-left-color: var(--err) }
  .card p { margin: 2px 0 }
  .t { display: flex; gap: 6px; align-items: center }
  .big { font-size: 20px; color: var(--text-h) }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--mid); color: var(--mid); border-radius: 5px }
  .h { margin: 14px 0 4px; font-size: 14px; color: var(--text-h) }
  .wrap { flex-wrap: wrap; gap: 4px 14px }
  .small { font-size: 12px }
  .good { color: var(--ok, #8fd6a4) }
</style>
