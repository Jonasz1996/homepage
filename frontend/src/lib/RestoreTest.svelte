<script>
  import { onMount } from 'svelte'
  import { api, poll, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import ProefPlan from './ProefPlan.svelte'
  import { dateLocale, t } from './i18n.js'

  // Hersteltest van back-ups: één keer per maand een CT uit PBS terugzetten, opstarten en weer weggooien.
  // "proef" toont wat ▶ nu testen zou doen, zonder iets te doen; "alleen proef" doet dat ook voor de maandelijkse test.
  let data = $state(null)
  let opts = $state(null)
  let form = $state(null)
  let error = $state('')
  let busy = $state(false)
  let plan = $state(null)
  let openDry = $state(null)

  async function load() {
    try { data = await api('/restoretest'); error = '' } catch (e) { error = e.message }
  }
  onMount(() => {
    load()
    return poll(() => data?.running && load(), 3000)
  })

  async function loadOptions(sid) {
    opts = null
    try { opts = await api('/restoretest/options' + (sid ? `?service_id=${sid}` : '')) } catch (e) { opts = { error: e.message } }
  }
  function edit() {
    form = { ...data.settings, only: [...(data.settings.only || [])] }
    loadOptions(form.service_id)
  }
  async function save() {
    busy = true
    try {
      const body = { ...form, service_id: form.service_id ? Number(form.service_id) : (opts?.service_id ?? null),
                     day: Number(form.day), hour: Number(form.hour), vmid_from: Number(form.vmid_from) }
      data = await withReauth(() => api('/restoretest/settings', { method: 'PUT', body }))
      form = null
    } catch (e) { error = e.message } finally { busy = false }
  }
  async function runNow() {
    if (!(await ask(t('rt.vraag'), { ok: t('rt.testen') }))) return
    busy = true
    try {
      await withReauth(() => api('/restoretest/run', { method: 'POST' }))
      setTimeout(load, 800)
    } catch (e) { error = e.message } finally { busy = false }
  }
  async function proef() {
    // Leest alleen in Proxmox en bewaart niets: geen bevestiging nodig.
    busy = true
    plan = null
    try { plan = await api('/restoretest/proef', { method: 'POST' }); error = '' } catch (e) { error = e.message } finally { busy = false }
  }
  function toggle(v) {
    form.only = form.only.includes(v) ? form.only.filter((x) => x !== v) : [...form.only, v]
  }
  const when = (ts) => (ts ? new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' }) : '—')
  const dur = (s) => (s == null ? '' : s < 90 ? `${s} s` : `${Math.round(s / 60)} min`)
  let last = $derived(data?.history?.[0])
</script>

<div class="rt">
  <div class="top">
    <span class="lbl">{t('rt.titel')}</span>
    {#if data}
      <small class="st">
        {#if data.running}<span class="w">{t('rt.bezig', { stap: data.running.step })}{data.running.vmid ? ` (CT ${data.running.vmid})` : ''}…</span>
        {:else if data.settings.enabled}{t('rt.elke_maand', { dag: data.settings.day, uur: data.settings.hour })}{data.settings.dry ? ` (${t('proef.tag')})` : ''}{data.next ? ` · ${t('cron.volgende', { tijd: when(data.next) })}` : ''}
        {:else}{t('rt.uit')}{/if}
        {#if data.interrupted}<span class="w"> · {t('rt.onderbroken', { vmid: data.interrupted.vmid || '?' })}</span>{/if}
      </small>
      <span class="sp"></span>
      {#if !form}
        <button class="mini" disabled={busy || !!data.running} onclick={proef}
                title={t('rt.proef_t')}>{t('proef.tag')}</button>
        <button class="mini" disabled={busy || !!data.running} onclick={runNow}>▶ {t('rt.nu')}</button>
        <button class="mini" onclick={edit}>{t('att.tab_inst')}</button>
      {/if}
    {/if}
  </div>
  {#if error}<p class="err">{error}</p>{/if}
  {#if plan}<ProefPlan {plan} onclose={() => (plan = null)} />{/if}
  {#if data && !data.history.length && !form}
    <p class="hint small">{t('rt.uitleg')}</p>
  {/if}

  {#if form}
    <div class="form">
      {#if opts?.error}<p class="err">{opts.error}</p>{/if}
      <label class="chk"><input type="checkbox" bind:checked={form.enabled} /> {t('rt.automatisch')}</label>
      <label class="chk"><input type="checkbox" bind:checked={form.dry} disabled={!form.enabled} /> {t('rt.alleen_proef')}</label>
      {#if opts?.services?.length > 1}
        <label>{t('rt.tegel')}
          <select bind:value={form.service_id} onchange={() => loadOptions(form.service_id)}>
            {#each opts.services as s}<option value={s.id}>{s.name}</option>{/each}
          </select></label>
      {/if}
      <div class="line">
        <label>node <select bind:value={form.node}><option value="">{t('rt.eerste_online')}</option>
          {#each opts?.nodes || [] as n}<option value={n}>{n}</option>{/each}</select></label>
        <label>{t('rt.pbs')} <select bind:value={form.pbs}><option value="">{t('rt.eerste')}</option>
          {#each opts?.pbs || [] as p}<option value={p}>{p}</option>{/each}</select></label>
        <label>{t('rt.terugzetten_op')} <select bind:value={form.storage}><option value="">{t('rt.zoals_backup')}</option>
          {#each opts?.targets?.[form.node || opts?.nodes?.[0]] || [] as st}<option value={st}>{st}</option>{/each}</select></label>
      </div>
      <div class="line">
        <label>{t('rt.dag')} <input type="number" min="1" max="28" bind:value={form.day} /></label>
        <label>{t('rt.uur')} <input type="number" min="0" max="23" bind:value={form.hour} /></label>
        <label>{t('rt.vrij_id')} <input type="number" min="100" bind:value={form.vmid_from} /></label>
      </div>
      {#if opts?.guests?.length}
        <span class="small">{t('rt.welke')}</span>
        <div class="cts">
          {#each opts.guests as g (g.vmid)}
            <button class="mini" class:on={form.only.includes(g.vmid)} onclick={() => toggle(g.vmid)}>{g.vmid} {g.name || ''}</button>
          {/each}
        </div>
      {/if}
      <p class="hint small">{t('rt.rechten')}</p>
      <div class="line">
        <button class="mini" disabled={busy} onclick={save}>{t('alg.bewaren_k')}</button>
        <button class="mini" onclick={() => (form = null)}>{t('alg.annuleren_k')}</button>
      </div>
    </div>
  {/if}

  {#if data?.history?.length}
    <table class="tbl">
      <tbody>
        {#each data.history as h (h.at)}
          <tr>
            <td class="m">{when(h.at)}</td>
            <td>{h.name || '—'}{h.source_vmid ? ` (${h.source_vmid})` : ''}</td>
            <td class="m">{h.backup_at ? t('rt.backup', { tijd: when(h.backup_at) }) : ''}</td>
            <td class:g={h.ok} class:e={!h.ok}>{h.ok ? t('cron.s_ok') : t('rt.mislukt_bij', { stap: h.step })}{#if h.cleanup_error}<span class="w"> · {t('rt.niet_opgeruimd')}</span>{/if}</td>
            <td class="m">{dur(h.seconds)}</td>
          </tr>
          {#if !h.ok && h.error}<tr><td colspan="5" class="e small">{h.error}</td></tr>{/if}
        {/each}
      </tbody>
    </table>
  {:else if last === undefined && data?.settings?.enabled}
    <p class="hint small">{t('rt.nog_niet')}</p>
  {/if}

  {#if data?.dry_history?.length}
    <div class="sec">{t('rt.proeven')}</div>
    <ul class="dry">
      {#each data.dry_history.slice(0, 6) as d (d.at)}
        <li>
          <button class="mini" class:on={openDry === d.at} onclick={() => (openDry = openDry === d.at ? null : d.at)}>{when(d.at)}</button>
          <span class="m">{d.plan?.title}</span>
          {#if openDry === d.at && d.plan}<ProefPlan plan={d.plan} onclose={() => (openDry = null)} />{/if}
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .rt { margin: 8px 0 }
  .top { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
  .st { color: var(--muted); font-size: 11.5px }
  .sp { flex: 1 }
  .form { display: flex; flex-direction: column; gap: 8px; margin-top: 6px; padding: 8px; border: 1px solid var(--line); border-radius: 10px }
  .form label { display: flex; flex-direction: column; gap: 2px; font-size: 11.5px; color: var(--muted) }
  .form label.chk { flex-direction: row; gap: 6px; align-items: center; color: var(--text); font-size: 12.5px }
  .chk input { width: auto }
  .line { display: flex; gap: 8px; flex-wrap: wrap; align-items: flex-end }
  .line input { width: 90px }
  .line select { width: auto; min-width: 120px }
  .cts { display: flex; flex-wrap: wrap; gap: 4px }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 6px }
  .tbl td { padding: 4px 6px; border-top: 1px solid var(--line) }
  .m { color: var(--muted); font-size: 11.5px }
  .g { color: var(--ok) }
  .e { color: var(--err) }
  .w { color: var(--mid) }
  .small { font-size: 12px; margin: 2px 0 }
  .sec { color: var(--muted); font-size: 11.5px; margin-top: 8px }
  .dry { list-style: none; padding: 0; margin: 4px 0 }
  .dry li { padding: 2px 0 }
  @media (max-width: 640px) { .tbl td:nth-child(3) { display: none } }
</style>
