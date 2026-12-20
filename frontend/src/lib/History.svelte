<script>
  import { untrack } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'
  import Tabs from './Tabs.svelte'
  import { dateLocale, t } from './i18n.js'

  // Tijdlijn (storingen, herstarts, back-ups, updates, wijzigingen) en het weekrapport.
  let { onclose, tab: startTab = 'timeline' } = $props()

  let tab = $state(untrack(() => startTab))
  const TABS = [{ key: 'timeline', label: t('hist.tijdlijn') }, { key: 'report', label: t('hist.rapport') }]
  let error = $state('')

  // Incidentnotitie bij een storing.
  let noteFor = $state(null)
  let noteText = $state('')
  async function saveNote(it) {
    try {
      const r = await api(`/timeline/events/${it.event_id}/note`, { method: 'PUT', body: { note: noteText } })
      it.note = r.note
      noteFor = null
    } catch (e) { error = e.message }
  }

  const ONE = {
    storing: t('hist.k_storing'), herstart: t('hist.k_herstart'), backup: 'back-up', updates: 'updates', wijziging: t('hist.k_wijziging'), actie: t('hist.k_actie'),
    capaciteit: t('hist.k_capaciteit'), netwerk: t('hist.k_netwerk'), toegang: t('hist.k_toegang'), log: 'log', cron: 'cron', gezondheid: t('hist.k_gezondheid'), melding: t('hist.k_melding'),
  }
  const KINDS = {
    storing: t('hist.ks_storing'), herstart: t('hist.ks_herstart'), backup: t('bk.backups'), updates: 'updates', wijziging: t('hist.ks_wijziging'),
    actie: t('hist.ks_actie'), capaciteit: t('hist.k_capaciteit'), netwerk: t('hist.k_netwerk'), toegang: t('hist.k_toegang'), log: 'logs', cron: 'cronjobs', gezondheid: t('hist.k_gezondheid'), melding: t('hist.ks_overig'),
  }

  // --- Tijdlijn ---
  let items = $state([])
  let more = $state(false)
  let kind = $state('')
  let busy = $state(false)

  async function loadTimeline(append = false) {
    busy = true
    const p = new URLSearchParams({ limit: 100 })
    if (kind) p.set('kind', kind)
    if (append && items.length) p.set('before', items[items.length - 1].ts)
    try {
      const r = await api('/timeline?' + p)
      items = append ? [...items, ...r.items] : r.items
      more = r.more
      error = ''
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  const day = (ts) => new Date(ts).toLocaleDateString(dateLocale(), { weekday: 'long', day: 'numeric', month: 'long' })
  const time = (ts) => new Date(ts).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })
  let days = $derived.by(() => {
    const out = []
    for (const it of items) {
      const d = day(it.ts)
      if (!out.length || out[out.length - 1].day !== d) out.push({ day: d, items: [] })
      out[out.length - 1].items.push(it)
    }
    return out
  })

  // --- Rapport ---
  let period = $state('7')
  let report = $state(null)

  async function loadReport() {
    report = null
    try {
      report = await api(period === 'week' ? '/report?week=true' : `/report?days=${period}`)
      error = ''
    } catch (e) {
      error = e.message
    }
  }

  $effect(() => {
    if (tab === 'timeline') { kind; untrack(() => loadTimeline()) }
    else { period; untrack(() => loadReport()) }
  })

  function dur(s) {
    if (s == null) return '—'
    const m = Math.round(s / 60)
    if (m < 60) return `${Math.max(m, 1)} min`
    if (m < 48 * 60) return t('hist.u_min', { u: Math.floor(m / 60), m: m % 60 })
    return t('hist.dagen', { n: Math.floor(m / 1440) })
  }
  const pct = (v) => (v == null ? '—' : v >= 99.995 ? '100%' : `${v.toFixed(2)}%`)
  const lvl = (v) => (v == null ? '' : v < 99 ? 'e' : v < 99.9 ? 'w' : 'g')
  const range = (r) => {
    const f = (d) => new Date(d).toLocaleDateString(dateLocale(), { day: 'numeric', month: 'short' })
    return `${f(r.start)} – ${f(r.end)}`
  }
</script>

<Modal title="history | less" {onclose} wide>
  <Tabs items={TABS} bind:value={tab}>
    {#snippet extra()}
      {#if tab === 'timeline'}
        <select bind:value={kind} aria-label={t('hooks.soort')}>
          <option value="">{t('cve.alles')}</option>
          {#each Object.entries(KINDS) as [k, label]}<option value={k}>{label}</option>{/each}
        </select>
      {:else}
        <select bind:value={period} aria-label={t('hist.periode')}>
          <option value="7">{t('hist.p7')}</option>
          <option value="week">{t('hist.pweek')}</option>
          <option value="30">{t('hist.p30')}</option>
        </select>
      {/if}
    {/snippet}
  </Tabs>
  {#if error}<p class="err">{error}</p>{/if}

  {#if tab === 'timeline'}
    {#each days as d (d.day)}
      <div class="day">{d.day}</div>
      <ol class="tl">
        {#each d.items as it (it.id)}
          <li class="lv-{it.level} k-{it.kind}">
            <span class="t">{time(it.ts)}</span>
            <span class="dot" aria-hidden="true"></span>
            <div class="what">
              <span class="kind">{ONE[it.kind] || it.kind}</span>
              <b>{it.title}</b>
              {#if it.body}<p>{it.body}</p>{/if}
              {#if it.note && noteFor !== it.event_id}<p class="note">{it.note}</p>{/if}
              {#if it.kind === 'storing' && it.level === 'err' && it.event_id}
                {#if noteFor === it.event_id}
                  <textarea bind:value={noteText} rows="3" maxlength="4000" placeholder={t('hist.notitie_ph')}></textarea>
                  <span class="nb"><button class="mini" onclick={() => saveNote(it)}>{t('alg.bewaren_k')}</button>
                    <button class="mini" onclick={() => (noteFor = null)}>{t('alg.annuleren_k')}</button></span>
                {:else}
                  <button class="mini nb" onclick={() => { noteFor = it.event_id; noteText = it.note || '' }}>{it.note ? `✎ ${t('hist.notitie')}` : `+ ${t('hist.notitie')}`}</button>
                {/if}
              {/if}
            </div>
          </li>
        {/each}
      </ol>
    {:else}
      {#if !busy}<p class="hint">{t('hist.leeg')}</p>{/if}
    {/each}
    {#if more}<button class="mini" disabled={busy} onclick={() => loadTimeline(true)}>{t('logs.meer')}</button>{/if}
  {:else if report}
    <p class="hint per">{range(report)}</p>
    <div class="stats">
      <div class="stat {lvl(report.uptime)}"><b>{pct(report.uptime)}</b><small>uptime</small></div>
      <div class="stat" class:e={report.outages.count}><b>{report.outages.count}</b><small>{t('hist.ks_storing')}</small></div>
      <div class="stat"><b>{dur(report.outages.longest?.seconds)}</b>
        <small>{t('hist.langste')}{report.outages.longest ? `: ${report.outages.longest.name}` : ''}{report.outages.longest?.ongoing ? ` (${t('hist.nog_bezig')})` : ''}</small></div>
      <div class="stat" class:e={report.backups.open.length}><b>{report.backups.made}</b>
        <small>{t('bk.backups')}{report.backups.open.length ? `, ${t('hist.met_probleem', { n: report.backups.open.length })}` : ''}</small></div>
      <div class="stat"><b>{report.restarts.length}</b><small>{t('hist.ks_herstart')}</small></div>
      <div class="stat" class:w={report.updates.security}><b>{report.updates.pending}</b>
        <small>{t('hist.updates_open')}{report.updates.security ? `, ${t('upd.beveiliging', { n: report.updates.security })}` : ''}</small></div>
    </div>

    <div class="cols">
      <section>
        <span class="lbl">{t('hist.minst')}</span>
        {#each report.services.filter((s) => s.uptime < 100).slice(0, 12) as s (s.service_id)}
          <div class="ln"><span>{s.name}</span><b class={lvl(s.uptime)}>{pct(s.uptime)}</b></div>
        {:else}
          <p class="hint">{t('hist.alles_ok')}</p>
        {/each}
      </section>
      <section>
        <span class="lbl">{t('hist.traagst')}</span>
        {#each report.slowest as s (s.service_id)}
          <div class="ln"><span>{s.name}</span><b>{Math.round(s.avg_ms)} ms <small>max {Math.round(s.max_ms)}</small></b></div>
        {:else}
          <p class="hint">{t('hist.geen_metingen')}</p>
        {/each}
      </section>
      {#if report.outages.per_service.length}
        <section>
          <span class="lbl">{t('hist.per_service')}</span>
          {#each report.outages.per_service as s (s.service_id)}
            <div class="ln"><span>{s.name}</span><b>{s.count}×</b></div>
          {/each}
        </section>
      {/if}
      <section>
        <span class="lbl">{t('hist.bk_probleem')}</span>
        {#each report.backups.open as b}
          <div class="ln"><span>{b.group} <small>{b.service} · {b.store}</small></span><b class="e">{b.problem}</b></div>
        {:else}
          <p class="hint">{t('hist.bk_ok')}</p>
        {/each}
      </section>
      {#if report.updates.machines.length}
        <section>
          <span class="lbl">{t('hist.meeste_updates')}</span>
          {#each report.updates.machines as m}
            <div class="ln"><span>{m.name}</span><b class:w={m.security}>{m.count}{m.security ? ` (${t('upd.beveiliging', { n: m.security })})` : ''}</b></div>
          {/each}
        </section>
      {/if}
      {#if report.disks.length}
        <section>
          <span class="lbl">{t('hist.opslag')}</span>
          {#each report.disks as d}
            <div class="ln"><span>{d.name}</span><b class:e={d.days_left <= 3} class:w={d.days_left > 3}>{t('hist.over', { n: Math.max(0, Math.round(d.days_left)) })}</b></div>
          {/each}
        </section>
      {/if}
    </div>
    <p class="hint small">{t('hist.uitleg')}</p>
  {:else}
    <p class="hint">{t('hist.berekenen')}</p>
  {/if}
</Modal>

<style>
  .note { white-space: pre-wrap; border-left: 2px solid var(--mid); padding-left: 8px; color: var(--text-h) }
  .nb { display: inline-flex; gap: 6px; margin-top: 4px }
  textarea { width: 100%; margin-top: 4px; font: inherit; font-size: 12.5px }
  select { width: auto; padding: 5px 8px }
  .day { color: var(--muted); font-size: 11.5px; text-transform: lowercase; margin: 14px 0 4px; letter-spacing: .04em }
  .tl { list-style: none; margin: 0; padding: 0 }
  .tl li { display: grid; grid-template-columns: 44px 14px 1fr; gap: 8px; align-items: start; padding: 4px 0; position: relative }
  .tl li::before { content: ''; position: absolute; left: 58px; top: 0; bottom: 0; width: 1px; background: rgba(255, 255, 255, .08) }
  .t { color: var(--dim); font-size: 11.5px; text-align: right; padding-top: 2px }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: #777; margin: 5px 0 0 1px; position: relative; z-index: 1 }
  .lv-ok .dot { background: var(--ok) }
  .lv-warn .dot { background: var(--mid) }
  .lv-err .dot { background: var(--err) }
  .k-wijziging .dot, .k-actie .dot { background: #a9c7ff }
  .what { min-width: 0; font-size: 12.5px }
  .what b { font-weight: 500; color: var(--text-h) }
  .what p { margin: 2px 0 0; color: var(--muted); white-space: pre-line; overflow-wrap: anywhere; font-size: 12px }
  .kind { font-size: 10.5px; color: var(--dim); margin-right: 6px; text-transform: uppercase; letter-spacing: .05em }
  .per { margin: 0 0 8px }
  .stats { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 8px }
  .stat { padding: 10px 12px; border-radius: 10px; background: var(--fill); border: 1px solid rgba(255, 255, 255, .08) }
  .stat b { display: block; font-size: 18px; color: var(--text-h); font-weight: 500 }
  .stat small { color: var(--muted); font-size: 11px }
  .stat.g b { color: var(--ok) }
  .stat.w b { color: var(--mid) }
  .stat.e b { color: var(--err) }
  .cols { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr)); gap: 4px 22px; margin-top: 12px }
  .ln { display: flex; justify-content: space-between; gap: 10px; font-size: 12.5px; padding: 4px 0; border-bottom: 1px solid rgba(255, 255, 255, .05) }
  .ln span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .ln small { color: var(--dim) }
  .ln b { font-weight: 500; white-space: nowrap }
  b.g { color: var(--ok) }
  b.w { color: var(--mid) }
  b.e { color: var(--err) }
  .small { font-size: 11.5px; margin-top: 12px }
</style>
