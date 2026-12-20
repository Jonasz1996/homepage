<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

  // Plugin Blootstelling WAN (Jonas, 2026-12-08): wat Shodan InternetDB over je publieke IP weet (open poorten, CVE's,
  // tags). De worker kijkt één keer per dag; een nieuwe poort of CVE is een melding (ook via ntfy). Backend:
  // backend/app/routers/wan.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let busy = $state(false)
  let ip = $state('')
  let melden = $state(true)
  let ok = $state('')

  const load = async () => {
    try { d = await api('/wan'); ip = d.instellingen.ip || ''; melden = d.instellingen.melden } catch (e) { error = e.message }
  }
  onMount(load)

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { d = await fn(); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const vernieuw = () => run(() => api('/wan/vernieuwen', { method: 'POST' }))
  const bewaar = () => run(() => withReauth(() => api('/wan/settings', { method: 'PUT', body: { ip: ip.trim(), melden } })),
    t('alg.bewaard'))
  const when = (iso) => iso ? new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
</script>

<Modal title={t('wan.titel')} {onclose} guard={() => !!d && (ip.trim() !== (d.instellingen.ip || '') || melden !== d.instellingen.melden)}>
  <p class="hint">{t('wan.uitleg')}</p>
  {#if d}
    <p class="meta">
      <b>{d.ip || t('wan.ip_onbekend')}</b> <span class="hint small">{d.ip_bron}</span>
      {#if d.ts}<span class="hint small">· {t('alg.opgehaald', { tijd: when(d.ts) })}</span>{/if}
      {#if d.verouderd}<span class="tag warn">{t('alg.verouderd')}</span>{/if}
      <button class="mini" disabled={busy} onclick={vernieuw}>{busy ? t('alg.bezig') : t('alg.vernieuwen')}</button>
    </p>
    {#if d.fout}<p class="err small">{t('alg.laatste_mislukt')}{d.fout_ts ? ` (${when(d.fout_ts)})` : ''}: {d.fout}</p>{/if}
    {#if d.data}
      {#if d.data.onbekend}
        <p class="good">{t('wan.onbekend')}</p>
      {:else}
        <h3 class="h">{t('wan.poorten')} <span class="hint">({d.data.ports.length})</span></h3>
        <p class="chips">{#each d.data.ports as p (p)}<span class="chip" class:new={d.data.wijziging?.poorten_nieuw?.includes(p)}>{p}</span>{:else}<span class="hint">{t('alg.geen')}</span>{/each}</p>
        <h3 class="h">CVE's <span class="hint">({d.data.cves.length})</span></h3>
        <ul class="cves">
          {#each d.data.cves as c (c.id)}
            <li><a href={c.url} target="_blank" rel="noopener noreferrer">{c.id}</a>{#if d.data.wijziging?.cves_nieuw?.includes(c.id)} <span class="tag warn">{t('alg.nieuw')}</span>{/if}</li>
          {:else}<li class="hint">{t('alg.geen')}</li>{/each}
        </ul>
        {#if d.data.tags.length || d.data.hostnames.length || d.data.cpes.length}
          <p class="hint small">
            {#if d.data.tags.length}Tags: {d.data.tags.join(', ')}. {/if}
            {#if d.data.hostnames.length}{t('wan.hostnamen')}: {d.data.hostnames.join(', ')}. {/if}
            {#if d.data.cpes.length}Software: {d.data.cpes.join(', ')}.{/if}
          </p>
        {/if}
      {/if}
    {/if}
    <h3 class="h">{t('alg.instellingen')}</h3>
    <label class="lbl" for="wan-ip">{t('wan.ip_lbl')}</label>
    <input id="wan-ip" bind:value={ip} placeholder={d.ip_bron === 'ingesteld' ? '' : d.ip || t('alg.automatisch')} autocomplete="off" />
    <label class="chk"><input type="checkbox" bind:checked={melden} /> {t('wan.melden')}</label>
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>{t('alg.bewaren')}</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">{t('alg.laden')}</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center }
  .h { margin: 14px 0 4px; font-size: 14px; color: var(--text-h) }
  .chips { display: flex; flex-wrap: wrap; gap: 5px; margin: 0 }
  .chip { padding: 1px 8px; border: 1px solid var(--line-2); border-radius: 6px; font-family: var(--mono, monospace) }
  .chip.new, .tag.warn { border-color: var(--mid); color: var(--mid) }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--line-2); border-radius: 5px }
  .cves { margin: 0; padding-left: 18px }
  .small { font-size: 12px }
  .good { color: var(--ok, #8fd6a4) }
</style>
