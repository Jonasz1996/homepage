<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dash } from './dash.svelte.js'
  import { entries as browserErrors } from './errorring.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

  // Crashlog (Beheer → Crashlog): fouten met een traceback uit API, worker en syslog (backend/app/crashlog.py), plus
  // de laatste fouten uit deze browser. Exporteren (gemaskeerd) en met één klik een bug melden op GitHub.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let ok = $state('')
  let busy = $state(false)
  let open = $state({})
  let form = $state({ aan: true, bewaren: 200 })
  const browser = browserErrors().reverse()

  const fill = (x) => { d = x; form = { ...x.instellingen } }
  const load = async () => { try { fill(await api('/crashlog')) } catch (e) { error = e.message } }
  onMount(load)

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { const x = await fn(); if (x) fill(x); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const bewaar = () => run(() => withReauth(() => api('/crashlog/instellingen', { method: 'PUT', body: form })), t('alg.bewaard'))
  async function wissen() {
    if (!(await ask(t('crash.wissen_vraag'), { title: t('crash.wissen'), ok: t('crash.wissen') }))) return
    run(() => withReauth(() => api('/crashlog', { method: 'DELETE' })), t('crash.gewist'))
  }
  async function exporteren() {
    await run(async () => {
      const x = await withReauth(() => api('/crashlog/export'))
      // De fouten van deze browser gaan mee (de server zag ze nooit); ze zijn al ingekort en zonder querystring.
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify({ ...x, browser }, null, 1)], { type: 'application/json' }))
      a.download = x.bestand || 'homepage-crashlog.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
      return null
    }, t('crash.geexporteerd'))
  }

  const INSTALL = { docker: 'Docker Compose', clusterforge: 'ClusterForge cluster' }
  // Een nieuw issue met het formulier van de repository (.github/ISSUE_TEMPLATE/bug_report.yml) al ingevuld: versie,
  // installatie en de soort fout. Nooit de traceback zelf: die kan namen en adressen bevatten, voeg de export toe.
  function bugUrl(e) {
    const p = new URLSearchParams({ template: 'bug_report.yml', labels: 'bug' })
    p.set('title', e ? `Crash in ${e.rol}: ${e.type || e.level}` : 'Bug: ')
    p.set('version', d?.versie || '')
    p.set('install', INSTALL[d?.beheerd_door] || 'Bootstrap script (Debian container or VM)')
    if (e) p.set('what', `${e.type || ''}: ${String(e.msg || '').slice(0, 300)}\n\n(${t('crash.bijlage')})`)
    p.set('logs', t('crash.bijlage'))
    return `${d.repo}/issues/new?${p}`
  }
  const when = (iso) => iso ? new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : ''
  const dirty = $derived(!!d && JSON.stringify(form) !== JSON.stringify(d.instellingen))
</script>

<Modal title={t('crash.titel')} wide {onclose} guard={() => dirty}>
  {#if d}
    <p class="hint">{t('crash.uitleg')}</p>
    <div class="row">
      <button class="btn" disabled={busy || !d.entries.length && !browser.length} onclick={exporteren}>{t('crash.exporteren')}</button>
      {#if d.repo}<a class="btn alt" href={bugUrl(null)} target="_blank" rel="noopener noreferrer">{t('crash.bug_melden')}</a>{/if}
      {#if !dash.viewer}<button class="mini" disabled={busy || !d.entries.length} onclick={wissen}>{t('crash.wissen')}</button>{/if}
      <button class="mini" disabled={busy} onclick={load}>{t('crash.vernieuwen')}</button>
    </div>
    {#if !d.instellingen.aan}<p class="warnc small">{t('crash.staat_uit')}</p>{/if}

    <h3 class="h">{t('crash.server', { n: d.entries.length })}</h3>
    {#if !d.entries.length}
      <p class="good small">{t('crash.geen')}</p>
    {/if}
    {#each d.entries as e (e.id)}
      <div class="item">
        <div class="ih">
          <span class="tag">{e.rol}</span>
          <b class="mono">{e.type || e.level}</b>
          <span class="msg">{e.msg}</span>
          <span class="sp"></span>
          <span class="hint small">{when(e.ts)}{#if e.versie} · {e.versie}{/if}</span>
          {#if e.trace}<button class="mini" onclick={() => (open[e.id] = !open[e.id])}>{open[e.id] ? t('crash.verbergen') : t('crash.traceback')}</button>{/if}
          {#if d.repo}<a class="mini lnk" href={bugUrl(e)} target="_blank" rel="noopener noreferrer">{t('crash.melden')}</a>{/if}
        </div>
        {#if open[e.id]}<pre class="trace">{e.trace}</pre>{/if}
      </div>
    {/each}

    <h3 class="h">{t('crash.browser', { n: browser.length })}</h3>
    {#if !browser.length}
      <p class="hint small">{t('crash.browser_geen')}</p>
    {:else}
      <pre class="trace">{browser.map((b) => `${b.at} ${b.kind || ''} ${b.method || ''} ${b.path || ''} ${b.status ?? ''} ${b.msg || ''} ${b.waar || ''}`.replace(/ +/g, ' ')).join('\n')}</pre>
    {/if}

    {#if !dash.viewer}
      <details class="blok">
        <summary class="h">{t('crash.instellingen')}</summary>
        <label class="chk"><input type="checkbox" bind:checked={form.aan} /> {t('crash.aan')}</label>
        <label class="lbl" for="cl-keep">{t('crash.bewaren')}</label>
        <input id="cl-keep" type="number" min="20" max="1000" step="10" bind:value={form.bewaren} />
        <div class="row"><button class="btn" disabled={busy || !dirty} onclick={bewaar}>{t('alg.bewaren')}</button></div>
      </details>
    {/if}
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">{t('alg.laden')}</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 8px 0 }
  .row .btn { text-decoration: none }
  .h { margin: 14px 0 6px; font-size: 14px; color: var(--text-h) }
  summary.h { cursor: pointer }
  .item { padding: 6px 0; border-top: 1px solid var(--line) }
  .ih { display: flex; gap: 8px; flex-wrap: wrap; align-items: center }
  .msg { overflow-wrap: anywhere; font-size: 13px }
  .sp { flex: 1 }
  .mono { font-family: var(--mono, monospace); font-size: 12.5px }
  .small { font-size: 12px }
  .lnk { text-decoration: none }
  .trace { max-height: 260px; overflow: auto; font-size: 11px; white-space: pre-wrap; margin: 6px 0 0; padding: 8px;
    border-radius: 8px; background: var(--fill) }
  input[type=number] { width: 120px }
  .blok { margin-top: 14px }
</style>
