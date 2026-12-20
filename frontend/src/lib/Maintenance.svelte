<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dateLocale, t } from './i18n.js'

  // Gepland onderhoud: vooraf vastleggen wanneer een service of groep in onderhoud gaat (eenmalig of herhalend).
  // Met `service` alleen de vensters van die service (en zijn groep); zonder alles, met een keuze van het doel.
  let { service = null, services = [], groups = [] } = $props()

  const DAYS = t('mw.dagen').split(',')
  const DURATIONS = [[15, '15 min'], [30, '30 min'], ...[1, 2, 4, 8, 12].map((h) => [h * 60, t('alg.n_u', { n: h })]), [1440, t('mw.dag')]]
  let items = $state([])
  let error = $state('')
  let form = $state(null)
  // Herhalend hoogstens 12 u per keer (elke dag 24 u is altijd onderhoud); eenmalig mag langer. Een ouder venster dat
  // nog langer bewaard is, loopt ook maar zo lang: de editor en aan/uit sturen dan 12 u, en dat is niet anders plannen.
  const REPEAT_MAX = 720
  const runMinutes = (w) => (w.repeat === 'once' ? w.minutes : Math.min(w.minutes, REPEAT_MAX))
  $effect(() => {
    if (form && form.repeat !== 'once' && form.minutes > REPEAT_MAX) form.minutes = REPEAT_MAX
  })

  async function load() {
    try { items = await api('/maintenance/windows' + (service ? `?service_id=${service.id}` : '')); error = '' }
    catch (e) { error = e.message }
  }
  onMount(load)

  const pad = (n) => String(n).padStart(2, '0')
  function local(d) {
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
  }
  function add() {
    const d = new Date(Date.now() + 3600000)
    d.setMinutes(0)
    form = { id: null, name: service ? t('mw.naam', { naam: service.name }) : '', target: service ? `s${service.id}` : '',
             repeat: 'once', when: local(d), time: '03:00', minutes: 60, weekdays: [6], enabled: true }
  }
  function edit(w) {
    const st = new Date(w.start)
    form = { id: w.id, name: w.name, target: w.service_id ? `s${w.service_id}` : `g${w.group_id}`, repeat: w.repeat,
             when: local(st), time: `${pad(st.getHours())}:${pad(st.getMinutes())}`, minutes: w.minutes,
             weekdays: [...w.weekdays], enabled: w.enabled }
  }
  async function save() {
    error = ''
    let start
    if (form.repeat === 'once') start = new Date(form.when)
    else {
      const [h, m] = form.time.split(':').map(Number)
      start = new Date()
      start.setHours(h, m, 0, 0)
    }
    const body = { name: form.name.trim(), repeat: form.repeat, start: start.toISOString(), minutes: Number(form.minutes),
                   weekdays: form.repeat === 'weekly' ? form.weekdays : [], enabled: form.enabled,
                   service_id: form.target.startsWith('s') ? Number(form.target.slice(1)) : null,
                   group_id: form.target.startsWith('g') ? Number(form.target.slice(1)) : null }
    try {
      // Een venster dat aan staat, zet meldingen en zelfherstel uit: aanzetten of anders plannen vraagt je 2FA.
      await withReauth(() => api('/maintenance/windows' + (form.id ? `/${form.id}` : ''), { method: form.id ? 'PUT' : 'POST', body }))
      form = null
      await load()
    } catch (e) { error = e.message }
  }
  async function toggle(w) {
    try {
      await withReauth(() => api(`/maintenance/windows/${w.id}`, { method: 'PUT', body: { name: w.name, repeat: w.repeat, start: w.start,
        minutes: runMinutes(w), weekdays: w.weekdays, enabled: !w.enabled, service_id: w.service_id, group_id: w.group_id } }))
      await load()
    } catch (e) { error = e.message }
  }
  async function remove(w) {
    if (!(await ask(t('mw.verwijderen', { naam: w.name }), { ok: t('alg.verwijderen'), danger: true }))) return
    try { await api(`/maintenance/windows/${w.id}`, { method: 'DELETE' }); await load() } catch (e) { error = e.message }
  }
  function day(i) {
    form.weekdays = form.weekdays.includes(i) ? form.weekdays.filter((d) => d !== i) : [...form.weekdays, i]
  }
  const when = (ts) => new Date(ts).toLocaleString(dateLocale(), { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
</script>

<div class="mw">
  <div class="top">
    <span class="lbl">{t('mw.titel')}</span>
    {#if !form}<button class="mini" onclick={add}>+ {t('mw.plannen')}</button>{/if}
  </div>
  {#if error}<p class="err">{error}</p>{/if}
  {#each items as w (w.id)}
    <div class="row" class:off={!w.enabled}>
      <div class="what">
        <b>{w.name}</b>{#if !service || w.group_id}<small> · {w.group_id ? t('import.groep', { naam: w.target }) : w.target}</small>{/if}
        <small class="block">{w.text}
          {#if w.active_until}<span class="on"> · {t('mw.loopt')} {new Date(w.active_until).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })}</span>
          {:else if w.next}<span> · {t('cron.volgende', { tijd: when(w.next) })}</span>
          {:else if !w.enabled}<span> · {t('cron.uit')}</span>{/if}</small>
      </div>
      <button class="mini" onclick={() => toggle(w)}>{w.enabled ? t('cron.uit') : t('cfb.aan')}</button>
      <button class="mini" onclick={() => edit(w)} aria-label={t('fix.edit')}>✎</button>
      <button class="mini x" onclick={() => remove(w)} aria-label={t('alg.verwijderen')}>✕</button>
    </div>
  {:else}
    {#if !form}<p class="hint small">{t('mw.niets')}</p>{/if}
  {/each}

  {#if form}
    <div class="form">
      <input bind:value={form.name} placeholder={t('mw.naam_ph')} maxlength="80" />
      {#if !service}
        <select bind:value={form.target} aria-label={t('mw.voor')}>
          <option value="">{t('mw.voor')}…</option>
          {#if groups.length}<optgroup label={t('mw.groepen')}>{#each groups as g}<option value="g{g.id}">{g.label || g.name}</option>{/each}</optgroup>{/if}
          <optgroup label="services">{#each services as s}<option value="s{s.id}">{s.name}</option>{/each}</optgroup>
        </select>
      {:else if service.group_id}
        <select bind:value={form.target} aria-label={t('mw.voor')}>
          <option value="s{service.id}">{t('mw.alleen', { naam: service.name })}</option>
          <option value="g{service.group_id}">{t('mw.hele_groep')}</option>
        </select>
      {/if}
      <div class="line">
        <select bind:value={form.repeat} aria-label={t('mw.herhalen')}>
          <option value="once">{t('mw.once')}</option><option value="daily">{t('mw.daily')}</option><option value="weekly">{t('mw.weekly')}</option>
        </select>
        {#if form.repeat === 'once'}<input type="datetime-local" bind:value={form.when} aria-label={t('mw.begin')} />
        {:else}<input type="time" bind:value={form.time} aria-label={t('rt.uur')} />{/if}
        <select bind:value={form.minutes} aria-label={t('mw.duur')}>{#each DURATIONS.filter(([m]) => form.repeat === 'once' || m <= REPEAT_MAX) as [m, l]}<option value={m}>{l}</option>{/each}</select>
      </div>
      {#if form.repeat === 'weekly'}
        <div class="days">{#each DAYS as d, i}<button class="mini" class:on={form.weekdays.includes(i)} onclick={() => day(i)}>{d}</button>{/each}</div>
      {/if}
      <div class="line">
        <button class="mini" disabled={!form.name.trim() || !form.target} onclick={save}>{t('alg.bewaren_k')}</button>
        <button class="mini" onclick={() => (form = null)}>{t('alg.annuleren_k')}</button>
      </div>
    </div>
  {/if}
</div>

<style>
  .mw { margin: 6px 0 4px }
  .top { display: flex; align-items: center; gap: 8px }
  .row { display: flex; gap: 6px; align-items: center; padding: 5px 0; border-top: 1px solid var(--line); font-size: 12.5px }
  .row.off { opacity: .55 }
  .what { flex: 1; min-width: 0 }
  .what b { color: var(--text-h); font-weight: 500 }
  .what small { color: var(--muted); font-size: 11.5px }
  .block { display: block }
  .on { color: var(--mid) }
  .form { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; padding: 8px; border: 1px solid var(--line); border-radius: 10px }
  .line { display: flex; gap: 6px; flex-wrap: wrap; align-items: center }
  .line select, .line input { width: auto }
  .days { display: flex; gap: 4px; flex-wrap: wrap }
  .small { font-size: 12px; margin: 4px 0 }
</style>
