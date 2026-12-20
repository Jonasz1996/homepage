<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dateLocale, t, tHtml } from './i18n.js'

  // ClusterForge beheert een deel van het dashboard: een groep per cluster, een tegel per cluster en per node.
  let { service, onchanged } = $props()

  let st = $state(null)
  let pageId = $state('')
  let nodes = $state(true)
  let kritiek = $state('')
  let error = $state('')
  let busy = $state(false)

  async function load() {
    try {
      st = await api('/clusterforge/beheer')
      pageId = st.page_id ?? ''
      nodes = st.nodes
      kritiek = st.kritiek ?? ''
    } catch (e) {
      error = e.message
    }
  }
  onMount(load)

  let on = $derived(st?.service_id === service.id)
  let other = $derived(st?.service_id && st.service_id !== service.id ? st.sources.find((s) => s.id === st.service_id) : null)

  async function save(enable) {
    if (!enable && !(await ask(t('cfb.uit_vraag'), { ok: t('cfb.uitzetten') }))) return
    busy = true
    error = ''
    try {
      await api('/clusterforge/beheer', { method: 'PUT', body: { service_id: enable ? service.id : null, page_id: pageId === '' ? null : Number(pageId), nodes, kritiek } })
      await load()
      onchanged?.()
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  async function syncNow() {
    busy = true
    error = ''
    try {
      await api('/clusterforge/beheer/sync', { method: 'POST', body: { force: true } })
      await load()
      onchanged?.()
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }
  // Token testen (ronde 4 nr. 8): welke clusters het ziet en of /nodes werkt. Verandert niets.
  let test = $state(null)
  async function testToken() {
    busy = true
    error = ''
    test = null
    try {
      test = await api('/clusterforge/beheer/test', { method: 'POST', body: { service_id: service.id } })
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }
  const when = (iso) => (iso ? new Date(iso).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' }) : '')
</script>

{#if st}
  <p class="hint">{t('cfb.uitleg', { min: Math.round(st.every / 60) })}</p>
  {#if other}<p class="hint">{@html tHtml('cfb.bron', { naam: other.name })}</p>{/if}
  <div class="row">
    <label class="lbl" for="cfb-page">{t('cfb.pagina')}</label>
    <select id="cfb-page" bind:value={pageId} disabled={busy}>
      <option value="">{t('cfb.eigen_pagina')}</option>
      {#each st.pages as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
    </select>
    <label class="chk"><input type="checkbox" bind:checked={nodes} disabled={busy} /> {t('cfb.per_node')}</label>
  </div>
  <div class="row">
    {#if on}
      <span class="on">● {t('cfb.aan')}</span>
      <button class="mini" disabled={busy} onclick={() => save(true)}>{t('alg.bewaren_k')}</button>
      <button class="mini" disabled={busy} onclick={syncNow}>{t('cfb.nu_sync')}</button>
      <button class="mini x" disabled={busy} onclick={() => save(false)}>{t('cfb.uitzetten_k')}</button>
    {:else}
      <button class="mini" disabled={busy} onclick={() => save(true)}>{t('cfb.aanzetten')}</button>
    {/if}
    <button class="mini" disabled={busy} onclick={testToken}>{t('cfb.token_testen')}</button>
    <span class="cnt">{t('cfb.beheerd', { n: st.managed })}</span>
  </div>
  {#if test}
    <div class="test" role="status">
      {#if !test.ok}
        <p class="err">✕ {test.error}{test.status === 401 || test.status === 403 ? ` ${t('cfb.nieuw_token')}` : ''}</p>
      {:else}
        <p class="last">✓ {t('cfb.ziet', { n: test.clusters.length })}{test.clusters.length ? `: ${test.clusters.join(', ')}` : ''}.</p>
        {#if test.nodes != null}<p class="last">✓ {t('cfb.nodes_werkt', { n: test.nodes })}</p>
        {:else}<p class="warn">{test.nodes_error}</p>{/if}
        {#if !test.clusters.length}<p class="warn">{t('cfb.geen_cluster')}</p>{/if}
      {/if}
    </div>
  {/if}
  {#if on && st.last}
    {#if st.last.error}
      <p class="err">{when(st.last.at)}: {st.last.error}</p>
      <p class="last">{[st.failing_since && t('cfb.mislukt_sinds', { tijd: when(st.failing_since) }), st.last_ok ? t('cfb.laatst_gelukt', { tijd: when(st.last_ok) }) : t('cfb.nooit_gelukt')].filter(Boolean).join(' · ')}.
        {t('cfb.na_uur')}</p>
    {:else}
      <p class="last">{when(st.last.at)}: {st.last.clusters} clusters{st.last.nodes == null ? '' : `, ${st.last.nodes} nodes`} ·
        {t('cfb.telling', { nieuw: st.last.added, bij: st.last.changed, weg: st.last.removed })}{st.last.onderhoud ? `, ${t('cfb.onderhoud', { n: st.last.onderhoud })}` : ''}</p>
      {#if st.last.added_names?.length || st.last.removed_names?.length}
        <p class="last">{[st.last.added_names?.length && `${t('cfb.nieuw')}: ${st.last.added_names.join(', ')}`, st.last.removed_names?.length && `${t('cfb.weg')}: ${st.last.removed_names.join(', ')}`].filter(Boolean).join(' · ')}</p>
      {/if}
      {#if st.last.nodes == null && nodes}<p class="warn">{t('cfb.geen_nodes')}</p>{/if}
      {#if st.last.held}<p class="warn">{t('cfb.held', { n: st.last.held })}</p>
        {#if st.last.held_names?.length}<p class="last held">{t('cfb.dat_zijn', { namen: st.last.held_names.join(', ') })}{st.last.held > st.last.held_names.length ? `, ${t('cfb.en_nog', { n: st.last.held - st.last.held_names.length })}` : ''}.</p>{/if}
      {/if}
    {/if}
  {/if}
{/if}
<p class="err">{error}</p>

<style>
  .row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 6px 0 }
  .row select { max-width: 240px }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 12.5px }
  .on { color: var(--ok); font-size: 12.5px }
  .cnt { margin-left: auto; color: var(--dim); font-size: 11.5px }
  .last { color: var(--muted); font-size: 12px }
  .warn { color: var(--mid); font-size: 12px }
  .test { border-left: 2px solid var(--fill-h); padding-left: 8px; margin: 4px 0 }
</style>
