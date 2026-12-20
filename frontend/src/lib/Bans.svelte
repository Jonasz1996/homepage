<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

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
  }, t('alg.bewaard'))
  const when = (iso) => iso ? new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
  const n = (x) => x?.toLocaleString(dateLocale())
  const unsaved = () => !!d && (!!key.trim() || lapi.trim() !== (d.instellingen.lapi || ''))
</script>

<Modal title={t('bans.titel')} {onclose} guard={unsaved}>
  <p class="hint">{t('bans.uitleg')}</p>
  {#if d}
    {#if d.data}
      <p class="meta"><span class="big">{n(d.data.bans)}</span> {t('bans.actief')}
        <span class="hint small">({t('bans.beslissingen', { n: n(d.data.aantal), eigen: n(d.data.eigen) })} · {when(d.ts)})</span>
        {#if d.verouderd}<span class="tag">{t('alg.verouderd')}</span>{/if}
        <button class="mini" disabled={busy} onclick={vernieuw}>{busy ? t('alg.bezig') : t('alg.vernieuwen')}</button></p>
      <div class="cols">
        <div><h3 class="h">{t('bans.herkomst')}</h3><ul>{#each d.data.herkomst as h (h.key)}<li>{h.naam} <b>{n(h.n)}</b></li>{/each}</ul></div>
        <div><h3 class="h">{t('bans.scenarios')}</h3><ul>{#each d.data.scenarios as s (s.naam)}<li>{s.naam} <b>{n(s.n)}</b></li>{:else}<li class="hint">{t('alg.geen')}</li>{/each}</ul></div>
        {#if d.data.landen.length}<div><h3 class="h">{t('bans.landen')}</h3><ul>{#each d.data.landen as l (l.naam)}<li>{l.naam} <b>{n(l.n)}</b></li>{/each}</ul></div>{/if}
      </div>
      {#if d.data.nieuwste.length}
        <h3 class="h">{t('bans.nieuwste')}</h3>
        <ul class="lst">{#each d.data.nieuwste as b, i (i)}<li><code>{b.waarde}</code> · {b.type} · {b.scenario}{b.duur ? ` · ${t('bans.nog', { duur: b.duur })}` : ''}</li>{/each}</ul>
      {/if}
      <p class="hint small">{t('bans.land_uitleg')}</p>
    {/if}
    {#if d.fout}<p class="err small">{t('alg.laatste_mislukt')}{d.fout_ts ? ` (${when(d.fout_ts)})` : ''}: {d.fout}</p>{/if}
    <h3 class="h">{t('alg.instellingen')}</h3>
    <label class="lbl" for="bn-lapi">{t('bans.lapi')}</label>
    <input id="bn-lapi" type="url" bind:value={lapi} placeholder="http://192.168.x.x:8080" autocomplete="off" />
    <label class="lbl" for="bn-key">{t('bans.sleutel')} {d.instellingen.bouncer_key ? `(${d.instellingen.bouncer_key})` : ''}</label>
    <input id="bn-key" type="password" bind:value={key} placeholder={d.instellingen.bouncer_key ? t('alg.leeg_ongewijzigd') : 'cscli bouncers add homepage-dashboard'} autocomplete="new-password" />
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>{t('alg.bewaren')}</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">{t('alg.laden')}</p>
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
