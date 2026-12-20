<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

  // Plugin CVE-radar (Jonas, 2026-12-08): actief misbruikte lekken (CISA KEV) voor je merken, met EPSS en een link
  // naar NVD. Backend: backend/app/routers/cveradar.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let busy = $state(false)
  let merken = $state('')
  let melden = $state(true)
  let ok = $state('')
  let alleen = $state('')
  let dagen = $state(90)

  const fill = (x) => { d = x; merken = x.instellingen.merken.join(', '); melden = x.instellingen.melden }
  onMount(async () => { try { fill(await api('/cveradar')) } catch (e) { error = e.message } })

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { fill(await fn()); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const vernieuw = () => run(() => api('/cveradar/vernieuwen', { method: 'POST' }))
  const bewaar = () => run(() => api('/cveradar/settings', { method: 'PUT',
    body: { merken: merken.split(',').map((m) => m.trim()).filter(Boolean), melden } }), t('cve.bewaard'))

  let rijen = $derived.by(() => {
    if (!d?.data) return []
    const grens = new Date(Date.now() - dagen * 864e5).toISOString().slice(0, 10)
    return d.data.rijen.filter((r) => (!alleen || r.merk === alleen) && (!dagen || r.toegevoegd >= grens))
  })
  let merkLijst = $derived([...new Set((d?.data?.rijen || []).map((r) => r.merk))].sort())
  const pct = (x) => x == null ? '' : `${(x * 100).toFixed(1)}%`
  const when = (iso) => iso ? new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
  const unsaved = () => !!d && (merken !== d.instellingen.merken.join(', ') || melden !== d.instellingen.melden)
</script>

<Modal title={t('cve.titel')} {onclose} wide guard={unsaved}>
  <p class="hint">{t('cve.uitleg')}</p>
  {#if d}
    <p class="meta">
      {#if d.ts}<span class="hint small">{t('alg.opgehaald', { tijd: when(d.ts) })}{d.data?.catalogus ? ` · ${t('cve.catalogus', { x: d.data.catalogus })}` : ''}{d.data ? ` · ${t('cve.in_kev', { n: d.data.totaal })}` : ''}</span>{/if}
      {#if d.verouderd}<span class="tag">{t('alg.verouderd')}</span>{/if}
      <button class="mini" disabled={busy} onclick={vernieuw}>{busy ? t('alg.bezig') : t('alg.vernieuwen')}</button>
    </p>
    {#if d.fout}<p class="err small">{t('alg.laatste_mislukt')}{d.fout_ts ? ` (${when(d.fout_ts)})` : ''}: {d.fout}</p>{/if}
    {#if d.data?.epss_fout}<p class="hint small">{t('cve.epss_fout', { x: d.data.epss_fout })}</p>{/if}
    {#if d.data}
      <div class="row filt">
        <select bind:value={alleen} aria-label={t('cve.merk')}>
          <option value="">{t('cve.alle_merken')}</option>
          {#each merkLijst as m (m)}<option value={m}>{m}</option>{/each}
        </select>
        <select bind:value={dagen} aria-label={t('cve.periode')}>
          <option value={30}>{t('alg.n_dagen', { n: 30 })}</option><option value={90}>{t('alg.n_dagen', { n: 90 })}</option><option value={365}>{t('cve.jaar')}</option><option value={0}>{t('cve.alles')}</option>
        </select>
        <span class="hint small">{t(rijen.length === 1 ? 'cve.lek' : 'cve.lekken', { n: rijen.length })}</span>
      </div>
      <ul class="lst">
        {#each rijen as r (r.cve)}
          <li class:new={d.data.nieuw?.includes(r.cve)}>
            <p><a href={r.url} target="_blank" rel="noopener noreferrer">{r.cve}</a> <b>{r.leverancier} {r.product}</b>
              {#if d.data.nieuw?.includes(r.cve)}<span class="tag">{t('alg.nieuw')}</span>{/if}
              {#if r.ransomware}<span class="tag err">ransomware</span>{/if}
              {#if r.epss != null}<span class="epss" title={t('cve.percentiel', { x: pct(r.percentiel) })}>EPSS {pct(r.epss)}</span>{/if}</p>
            <p class="hint small">{r.naam}. {t('cve.toegevoegd', { datum: r.toegevoegd })}{r.deadline ? `, ${t('cve.deadline', { datum: r.deadline })}` : ''}.</p>
            {#if r.uitleg}<p class="small">{r.uitleg}</p>{/if}
          </li>
        {:else}
          <li class="hint">{t('cve.geen')}</li>
        {/each}
      </ul>
    {/if}
    <h3 class="h">{t('alg.instellingen')}</h3>
    <label class="lbl" for="cve-merken">{t('cve.merken')}</label>
    <textarea id="cve-merken" rows="2" bind:value={merken}></textarea>
    <label class="chk"><input type="checkbox" bind:checked={melden} /> {t('cve.melden')}</label>
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>{t('alg.bewaren')}</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">{t('alg.laden')}</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center }
  .filt { gap: 8px; align-items: center; margin: 8px 0 }
  .lst { list-style: none; margin: 0; padding: 0; max-height: 52vh; overflow-y: auto; border: 1px solid var(--line-2); border-radius: 8px }
  .lst li { padding: 6px 10px; border-left: 3px solid transparent }
  .lst li + li { border-top: 1px solid var(--line-2) }
  .lst li.new { border-left-color: var(--mid) }
  .lst p { margin: 1px 0 }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--mid); color: var(--mid); border-radius: 5px }
  .tag.err { border-color: var(--err); color: var(--err) }
  .epss { font-size: 11.5px; color: var(--muted); margin-left: 4px }
  .h { margin: 14px 0 4px; font-size: 14px; color: var(--text-h) }
  textarea { width: 100% }
  .small { font-size: 12px }
  .good { color: var(--ok, #8fd6a4) }
</style>
