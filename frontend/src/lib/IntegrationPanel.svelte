<script>
  import { storm } from './fx.js'
  import { onMount } from 'svelte'
  import { ApiError, api, poll } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { bytes, cellColor, value } from './format.js'
  import NpmImport from './NpmImport.svelte'
  import NpmRoutes from './NpmRoutes.svelte'
  import ClusterForgeImport from './ClusterForgeImport.svelte'
  import ClusterForgeBeheer from './ClusterForgeBeheer.svelte'
  import { t, tHtml } from './i18n.js'

  // Gegevens en acties van de integratie in het mini dashboard.
  let { service, groups = [], onchanged } = $props()

  let data = $state(null)
  let error = $state('')
  let missing = $state(false)
  let filters = $state({})
  let msg = $state('')
  let pending = $state(null) // actie die op 2FA-bevestiging wacht
  let code = $state('')
  let busy = $state(false)

  async function load() {
    try {
      data = await api(`/services/${service.id}/integration`)
      error = data.error || ''
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) missing = true
      else error = e.message
    }
  }

  onMount(() => {
    load()
    return poll(load, 20000)
  })

  async function run(a) {
    if (a.confirm && !(await ask(a.subject ? `${a.label}: ${a.subject}?` : `${a.label}?`,
      { ok: a.subject ? `${a.label} ${a.subject.split(' op ')[0].split(' on ')[0]}` : t('integ.uitvoeren'), danger: true }))) return
    busy = true
    msg = ''
    try {
      const r = await api(`/services/${service.id}/integration/action`, { method: 'POST', body: { action: a.id, params: a.params } })
      msg = r.message
      pending = null
      storm()
      setTimeout(load, 1500)
    } catch (e) {
      if (e instanceof ApiError && e.status === 403 && e.message === 'reauth_required') pending = a
      else msg = e.message
    } finally {
      busy = false
    }
  }

  async function confirmCode(e) {
    e.preventDefault()
    try {
      await api('/auth/reauth', { method: 'POST', body: { code } })
      code = ''
      const a = pending
      pending = null
      await run({ ...a, confirm: false })
    } catch (err) {
      msg = err.message
    }
  }

  const rowCells = (r) => (Array.isArray(r) ? r : r.cells)
  const rowActions = (r) => (Array.isArray(r) ? [] : r.actions || [])
  function visible(sec, i) {
    const q = (filters[i] || '').toLowerCase().trim()
    if (!q) return sec.rows
    return sec.rows.filter((r) => rowCells(r).some((c) => String(value(c.v)).toLowerCase().includes(q)))
  }
  const pctOf = (b) => (b.total ? Math.min(100, (b.used / b.total) * 100) : 0)
  const amount = (b, v) => (b.unit === 'bytes' ? bytes(v) : value(v))
</script>

{#if !missing}
  <section class="integ">
    <span class="lbl">{data?.label || t('integ.integratie')}</span>
    {#if error}
      <p class="err">{error}</p>
      <p class="hint">{@html t('integ.controleer')}</p>
      {#if service.type === 'npm'}
        <!-- Ook als NPM even niet antwoordt: de checks gebruiken de laatste routes, en hier zet je ze uit. -->
        <div class="sec">
          <div class="sh"><span class="st">{t('integ.rechtstreeks')}</span></div>
          <NpmRoutes />
        </div>
      {/if}
    {:else if !data}
      <p class="hint">{t('alg.laden')}</p>
    {:else}
      {#if pending}
        <form class="reauth" onsubmit={confirmCode}>
          <span>{@html tHtml('integ.bevestig', { x: pending.label })}</span>
          <!-- svelte-ignore a11y_autofocus -->
          <input bind:value={code} inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="123456" autofocus />
          <button class="mini">{t('integ.bevestig_k')}</button>
          <button type="button" class="mini x" onclick={() => (pending = null)}>{t('alg.annuleren_k')}</button>
        </form>
      {/if}
      {#if msg}<p class="msg">{msg}</p>{/if}

      {#each data.sections as sec, i}
        <div class="sec">
          <div class="sh">
            <span class="st">{sec.title}</span>
            {#if sec.href}<a class="open" href={sec.href} target="_blank" rel="noopener">{t('alg.openen')} ↗</a>{/if}
            {#if sec.filter && sec.rows.length > 8}
              <input class="filter" placeholder="filter" bind:value={filters[i]} />
            {/if}
            {#each sec.actions || [] as a}
              <button class="mini" class:x={a.danger} disabled={busy} onclick={() => run(a)}>{a.label}</button>
            {/each}
          </div>

          {#if sec.kind === 'kv'}
            <div class="kv">
              {#each sec.items as f}
                <div class="kvi lv-{f.level || 'none'}"><small>{f.label}</small><b>{value(f.value)}</b></div>
              {/each}
            </div>
          {:else if sec.kind === 'bars'}
            {#each sec.items as b}
              <div class="meter">
                <div class="bl"><span>{b.label}</span><span class="amt">{amount(b, b.used)} / {amount(b, b.total)}</span></div>
                <div class="track"><div class="fill" class:warn={pctOf(b) >= 80} class:errb={pctOf(b) >= 92} style="width:{pctOf(b)}%"></div></div>
                {#if b.note}<small class="note">{value(b.note)}</small>{/if}
              </div>
            {:else}
              <p class="hint">{t('integ.geen')}</p>
            {/each}
          {:else if sec.kind === 'table'}
            <div class="tw">
              <table class="tbl">
                <thead><tr>{#each sec.columns as c}<th>{c}</th>{/each}{#if sec.rows.some((r) => rowActions(r).length)}<th></th>{/if}</tr></thead>
                <tbody>
                  {#each visible(sec, i) as r}
                    <tr>
                      {#each rowCells(r) as c}<td class="lv-{c.level || 'none'}">{#if cellColor(c)}<span class="feed" style="background:{cellColor(c)}" aria-hidden="true"></span>{/if}{#if c.href}<a href={c.href} target="_blank" rel="noopener">{value(c.v)}</a>{:else}{value(c.v)}{/if}</td>{/each}
                      {#if rowActions(r).length}
                        <td class="acts">
                          {#each rowActions(r) as a}
                            <button class="mini" class:x={a.danger} disabled={busy} onclick={() => run(a)}>{a.label}</button>
                          {/each}
                        </td>
                      {/if}
                    </tr>
                  {:else}
                    <tr><td colspan={sec.columns.length} class="lv-muted">{sec.empty || t('integ.niets')}</td></tr>
                  {/each}
                </tbody>
              </table>
            </div>
          {:else if sec.kind === 'code'}
            <pre>{sec.text}</pre>
          {:else if sec.kind === 'npm-import'}
            <NpmImport {service} {groups} {onchanged} />
          {:else if sec.kind === 'npm-routes'}
            <NpmRoutes />
          {:else if sec.kind === 'clusterforge-beheer'}
            <ClusterForgeBeheer {service} {onchanged} />
          {:else if sec.kind === 'clusterforge-tiles'}
            <ClusterForgeImport {service} {groups} {onchanged} />
          {/if}
        </div>
      {/each}
    {/if}
  </section>
{/if}

<style>
  .integ { margin: 4px 0 18px }
  .sec { margin-top: 12px }
  .sh { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px }
  .st { color: var(--text-h); font-size: 12.5px }
  .st::before { content: "# "; color: var(--dim) }
  .filter { max-width: 180px; padding: 4px 8px; font-size: 12px; margin-left: auto }
  .kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px }
  .kvi { padding: 8px 10px; border-radius: 10px; background: var(--fill); border: 1px solid rgba(255, 255, 255, .08) }
  .kvi small { display: block; color: var(--muted); font-size: 11.5px }
  .kvi b { display: block; font-size: 16px; color: var(--text-h) }
  .kvi.lv-warn b { color: var(--mid) }
  .kvi.lv-err b { color: var(--err) }
  .kvi.lv-err { border-color: var(--err) }
  .meter { margin-bottom: 8px }
  .bl { display: flex; justify-content: space-between; gap: 10px; font-size: 12px; color: var(--text) }
  .amt { color: var(--muted) }
  .track { height: 6px; border-radius: 3px; background: rgba(255, 255, 255, .08); overflow: hidden; margin-top: 3px }
  .fill { height: 100%; background: var(--ok) }
  .fill.warn { background: var(--mid) }
  .fill.errb { background: var(--err) }
  .note { color: var(--muted); font-size: 11px }
  .tw { max-height: 360px; overflow: auto }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12.5px }
  .tbl th { position: sticky; top: 0; background: #151515; text-align: left; color: var(--muted); font-weight: 400; font-size: 11.5px; padding: 5px 6px; border-bottom: 1px solid rgba(255, 255, 255, .1) }
  .tbl td { padding: 4px 6px; border-bottom: 1px solid rgba(255, 255, 255, .05); white-space: nowrap }
  .tbl td.lv-ok { color: var(--ok) }
  .feed { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: middle }
  .tbl td.lv-warn { color: var(--mid) }
  .tbl td.lv-err { color: var(--err) }
  .tbl td.lv-muted { color: var(--dim) }
  .acts { text-align: right }
  .tbl td a { color: inherit; text-decoration: underline dotted }
  .open { font-size: 11.5px; color: var(--muted) }
  /* Groot genoeg om op de gsm niet naast te tikken, en "forceer stop" apart van de rest. */
  .acts .mini { padding: 5px 10px; font-size: 12px; min-height: 30px; margin-left: 4px }
  .acts .mini.x { margin-left: 14px }
  @media (pointer: coarse) { .acts .mini { min-height: 36px } }
  pre { max-height: 300px; overflow: auto; font-size: 11.5px; background: rgba(0, 0, 0, .35); padding: 10px; border-radius: 8px; color: var(--text) }
  .reauth { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; padding: 10px; border: 1px solid var(--mid); border-radius: 10px; font-size: 12.5px }
  .reauth input { width: 110px; padding: 5px 8px }
  .msg { color: var(--ok); font-size: 12.5px }
</style>
