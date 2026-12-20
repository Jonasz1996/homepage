<script>
  import { onMount, untrack } from 'svelte'
  import { api, poll, withReauth } from './api.js'
  import { AREA, FIX_LABEL } from './attention.js'
  import { LATEST_NEWS as latestNews } from './changelog-nr.js'
  import { entries as browserErrors } from './errorring.js'
  import Modal from './Modal.svelte'
  import Tabs from './Tabs.svelte'
  import { t } from './i18n.js'

  // Aandacht: alles wat nu mis is, gesorteerd op ernst (tabblad nu), en per functie of ze werkt,
  // half ingesteld is of nog niet (tabblad instellingen). Elke knop opent het venster dat het oplost.
  let { tab: startTab = 'nu', data: initial = null, onclose, onfix, onchanged } = $props()
  let tab = $state(untrack(() => startTab) || 'nu')
  let data = $state.raw(untrack(() => initial))
  let setup = $state.raw(null)
  let error = $state('')
  let busy = $state('')
  let showIgnored = $state(false)
  let hideOk = $state(false)
  let dl = $state(false)
  let saved = $state('')

  async function load() {
    try { data = await api('/attention'); onchanged?.(data); error = '' } catch (e) { error = e.message }
  }
  async function loadSetup() {
    busy = 'setup'
    try { setup = await api('/attention/setup'); error = '' } catch (e) { error = e.message } finally { busy = '' }
  }
  async function ignore(i, on = true) {
    busy = i.key
    try {
      // Een beveiligingspunt negeren vraagt je 2FA (wie je sessie steelt, verbergt zo zijn eigen sessie niet).
      data = await withReauth(() => api('/attention/ignore', { method: 'PUT', body: { key: i.key, sig: on ? i.sig : null } }))
      onchanged?.(data)
    } catch (e) { error = e.message } finally { busy = '' }
  }
  // Diagnose: één bestand om bij een foutmelding te voegen. De server maskeert de geheimen; het nummer van
  // "wat is er nieuw" zegt welke frontend de browser geladen heeft.
  async function diagnose() {
    dl = true
    saved = ''
    try {
      // Met de laatste fouten en mislukte verzoeken uit deze browser (de server maskeert ze en bewaart ze niet).
      const d = await withReauth(() => api('/diagnose', { method: 'POST', body: { frontend: latestNews, browser: browserErrors() } }))
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 1)], { type: 'application/json' }))
      a.download = d.bestand || 'homepage-diagnose.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
      saved = a.download
      error = ''
    } catch (e) { error = e.message } finally { dl = false }
  }
  $effect(() => { if (tab === 'instellingen' && !setup) untrack(loadSetup) })
  onMount(() => {
    load()
    return poll(load, 60000)
  })

  const LEVEL = { err: t('att.l_err'), warn: t('att.l_warn'), info: t('att.l_info') }
  const STATE = { ok: t('att.s_ok'), half: t('att.s_half'), none: t('att.s_none') }
  let summary = $derived.by(() => {
    if (!data) return ''
    const c = data.counts
    const parts = [c.err && t(c.err > 1 ? 'att.problemen' : 'att.probleem', { n: c.err }), c.warn && t('att.opletten', { n: c.warn }),
                   c.info && t('att.info', { n: c.info })].filter(Boolean)
    return parts.length ? `${parts.join(', ')}.` : t('att.alles_ok')
  })
  // Tabbladen met een teller: rood als er een probleem bij is, anders oranje.
  let tabs = $derived([
    { key: 'nu', label: t('att.tab_nu'), count: data ? data.counts.err + data.counts.warn : 0, level: data?.counts.err ? 'err' : 'warn' },
    { key: 'instellingen', label: t('att.tab_inst'), count: setup ? setup.counts.half + setup.counts.none : 0, level: 'warn' },
  ])
  let groups = $derived((setup?.groups || []).map((g) => ({ ...g, rows: hideOk ? g.rows.filter((r) => r.state !== 'ok') : g.rows }))
    .filter((g) => g.rows.length))
</script>

<Modal title="systemctl --failed" {onclose} wide>
  <Tabs items={tabs} bind:value={tab}>
    {#snippet extra()}
      <button class="mini" disabled={dl} onclick={diagnose}
              title={t('att.diagnose_t')}>{dl ? t('alg.bezig') : t('att.diagnose')}</button>
    {/snippet}
  </Tabs>
  {#if error}<p class="err">{error}</p>{/if}
  {#if saved}<p class="hint top">{t('att.gedownload', { naam: saved })}</p>{/if}

  {#if tab === 'nu'}
    {#if !data}
      <p class="hint">{t('alg.laden')}</p>
    {:else}
      <p class="hint top">{summary}{' '}{data.items.length ? t('att.knop') : t('att.niets')}</p>
      {#each data.items as i (i.key)}
        <div class="it lv-{i.level}">
          <span class="dot" title={LEVEL[i.level]}></span>
          <div class="tx">
            <b>{i.title}</b> <span class="area">{AREA[i.area] || i.area}</span>
            {#if i.text}<p>{i.text}</p>{/if}
          </div>
          <div class="btns">
            {#if i.fix}<button class="mini" onclick={() => onfix(i.fix)}>{i.fix.label || FIX_LABEL[i.fix.window] || t('alg.openen')}</button>{/if}
            <button class="mini dim" disabled={busy === i.key} onclick={() => ignore(i)} title={t('att.negeren_t')}>{t('att.negeren')}</button>
          </div>
        </div>
      {/each}
      {#if data.ignored.length}
        <button class="mini more" onclick={() => (showIgnored = !showIgnored)}>{showIgnored ? '▾' : '▸'} {t('att.genegeerd', { n: data.ignored.length })}</button>
        {#if showIgnored}
          {#each data.ignored as i (i.key)}
            <div class="it ign lv-{i.level}">
              <span class="dot"></span>
              <div class="tx"><b>{i.title}</b> <span class="area">{AREA[i.area] || i.area}</span>{#if i.text}<p>{i.text}</p>{/if}</div>
              <div class="btns"><button class="mini" disabled={busy === i.key} onclick={() => ignore(i, false)}>{t('att.terugzetten')}</button></div>
            </div>
          {/each}
        {/if}
      {/if}
    {/if}
  {:else}
    <div class="head">
      <p class="hint">
        {#if setup}
          {t('att.werken', { n: setup.counts.ok })}{setup.counts.half ? `, ${t('att.half', { n: setup.counts.half })}` : ''}{setup.counts.none ? `, ${t('att.nog_niet', { n: setup.counts.none })}` : ''}{setup.counts.optional ? `, ${t('att.optioneel', { n: setup.counts.optional })}` : ''}.
        {:else}{t('att.nakijken')}{/if}
      </p>
      <label class="chk"><input type="checkbox" bind:checked={hideOk} /> {t('att.verberg')}</label>
      <button class="mini" disabled={busy === 'setup'} onclick={loadSetup}>{busy === 'setup' ? t('alg.bezig') : `⟳ ${t('alg.opnieuw')}`}</button>
    </div>
    {#each groups as g (g.key)}
      <h3>{g.title}</h3>
      {#each g.rows as r (r.key)}
        <div class="row st-{r.state}" class:opt={r.optional && r.state === 'none'}>
          <span class="st">{r.optional && r.state === 'none' ? t('att.optioneel_k') : STATE[r.state]}</span>
          <div class="tx">
            <b>{r.title}</b>
            <p>{r.text}</p>
            {#if r.todo.length}<ul>{#each r.todo as td}<li>{td}</li>{/each}</ul>{/if}
          </div>
          {#if r.fix}<button class="mini" onclick={() => onfix(r.fix)}>{r.fix.label || FIX_LABEL[r.fix.window] || t('alg.openen')}</button>{/if}
        </div>
      {/each}
    {/each}
  {/if}
</Modal>

<style>
  .top { margin: 0 0 10px }
  .it, .row { display: flex; gap: 12px; align-items: flex-start; padding: 9px 12px; border: 1px solid var(--line);
              border-radius: 10px; margin-bottom: 6px; background: var(--fill) }
  .dot { width: 9px; height: 9px; border-radius: 50%; margin-top: 5px; flex-shrink: 0; background: var(--muted) }
  .lv-err .dot { background: var(--err); box-shadow: 0 0 6px var(--err) }
  .lv-warn .dot { background: var(--mid) }
  .it.lv-err { border-left: 3px solid var(--err) }
  .it.lv-warn { border-left: 3px solid var(--mid) }
  .it.ign { opacity: .6 }
  .tx { flex: 1; min-width: 0 }
  .tx b { color: var(--text-h); font-weight: 500; font-size: 13px }
  .tx p { margin: 2px 0 0; font-size: 12.5px; line-height: 1.5; overflow-wrap: anywhere }
  .area { font-size: 10.5px; padding: 0 5px; border-radius: 5px; border: 1px solid var(--line-2); color: var(--muted);
          white-space: nowrap }
  .btns { display: flex; gap: 6px; flex-shrink: 0 }
  .dim { color: var(--muted) }
  .more { margin: 6px 0 }
  .head { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 4px }
  .head .hint { flex: 1; margin: 0; min-width: 200px }
  .chk { font-size: 12px; color: var(--muted); display: flex; gap: 5px; align-items: center }
  h3 { margin: 14px 0 6px; color: var(--text-h); font-weight: 500; font-size: 13px }
  .st { width: 66px; flex-shrink: 0; font-size: 11px; text-align: center; padding: 2px 0; border-radius: 6px;
        border: 1px solid currentColor; margin-top: 1px }
  .st-ok .st { color: var(--ok) }
  .st-half .st { color: var(--mid) }
  .st-none .st { color: var(--err) }
  .opt .st { color: var(--muted) }
  .row.st-half { border-left: 3px solid var(--mid) }
  .row.st-none:not(.opt) { border-left: 3px solid var(--err) }
  ul { margin: 4px 0 0; padding-left: 18px; font-size: 12.5px; color: var(--text) }
  li { margin: 2px 0; overflow-wrap: anywhere }
  .row > .mini { flex-shrink: 0 }
  @media (max-width: 560px) {
    .it, .row { flex-wrap: wrap }
    .btns { width: 100%; justify-content: flex-end }
    .st { width: auto; padding: 2px 6px }
  }
</style>
