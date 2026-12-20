<script>
  import { untrack } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import ProefPlan from './ProefPlan.svelte'
  import { dateLocale, t, tHtml } from './i18n.js'

  // Zelfherstel voor één service: "als hij N checks na elkaar down is, voer deze actie uit", met een limiet per uur.
  // "proef" toont wat een regel zou doen (welke machine, welke call of welk commando), zonder iets uit te voeren.
  // Een regel op "alleen proef" gaat automatisch af zoals altijd, maar zet alleen op de tijdlijn wat hij zou doen.
  let { service } = $props()

  let rules = $state([])
  let actions = $state(null)
  let hosts = $state([])
  let adding = $state(false)
  let msg = $state('')
  let form = $state({ after: 3, max_per_hour: 2, pick: '', op: 'systemctl', host_id: null, name: '', dry_run: false })
  // De laatste proef: { key: id van de regel of 'form', plan }.
  let proef = $state(null)
  let busy = $state(null)

  async function load() {
    try { rules = await api(`/heal?service_id=${service.id}`) } catch (e) { msg = e.message }
  }
  untrack(load)

  async function startAdd() {
    adding = true
    msg = ''
    if (!actions) {
      try {
        const [a, h] = await Promise.all([api('/actions'), api('/ssh/hosts')])
        // Alleen acties die iets herstarten of starten; de naam van deze service eerst.
        const n = service.name.toLowerCase()
        actions = a.filter((x) => !x.endpoint && /reboot|restart|start|herstart/i.test(`${x.id} ${x.label}`))
          .sort((x, y) => (String(y.target).toLowerCase().includes(n) - String(x.target).toLowerCase().includes(n)))
        hosts = h
      } catch (e) { msg = e.message; actions = [] }
    }
  }

  function action() {
    if (form.pick === 'ssh') return { kind: 'ssh', host_id: Number(form.host_id), op: form.op, name: form.name.trim() }
    const a = actions[Number(form.pick)]
    return { kind: 'integration', service_id: a.service_id, action: a.id, params: a.params || {},
             label: `${a.label} ${a.target || ''}`.trim() }
  }

  const body = () => ({ service_id: service.id, after: Number(form.after), max_per_hour: Number(form.max_per_hour),
                        dry_run: form.dry_run, action: action() })

  async function save() {
    msg = ''
    try {
      await withReauth(() => api('/heal', { method: 'POST', body: body() }))
      adding = false
      proef = null
      await load()
    } catch (e) { msg = e.message }
  }

  // Proef: alleen kijken, er gebeurt niets. Daarom geen bevestiging en geen 2FA.
  async function tryOut(key, call) {
    msg = ''
    proef = null
    busy = key
    try { proef = { key, plan: await call() } } catch (e) { msg = '✕ ' + e.message } finally { busy = null }
  }
  const tryRule = (r) => tryOut(r.id, () => api(`/heal/${r.id}/proef`, { method: 'POST' }))
  const tryForm = () => tryOut('form', () => api('/heal/proef', { method: 'POST', body: body() }))

  // Een wijziging stuurt altijd de hele regel, ook alleen proef: anders wordt een proefregel ongemerkt echt.
  const put = (r, changes) => withReauth(() => api(`/heal/${r.id}`, { method: 'PUT', body: {
    service_id: r.service_id, enabled: r.enabled, after: r.after, max_per_hour: r.max_per_hour, dry_run: r.dry_run,
    action: r.action, ...changes } }))

  async function toggle(r) {
    try { await put(r, { enabled: !r.enabled }); await load() } catch (e) { msg = e.message }
  }

  async function toggleProef(r) {
    if (r.dry_run && !(await ask(t('heal.echt_vraag', { regel: r.describe, naam: service.name }), { ok: t('heal.echt_maken'), danger: true }))) return
    try { await put(r, { dry_run: !r.dry_run }); await load() } catch (e) { msg = e.message }
  }

  async function test(r) {
    if (!(await ask(t('heal.test_vraag', { regel: r.describe }), { ok: t('integ.uitvoeren'), danger: true }))) return
    try { msg = '✓ ' + (await withReauth(() => api(`/heal/${r.id}/test`, { method: 'POST' }))).message } catch (e) { msg = '✕ ' + e.message }
  }

  async function remove(r) {
    if (!(await ask(t('logrules.verwijderen', { naam: r.describe }), { ok: t('alg.verwijderen'), danger: true }))) return
    try { await withReauth(() => api(`/heal/${r.id}`, { method: 'DELETE' })); await load() } catch (e) { msg = e.message }
  }

  function cancel() {
    adding = false
    if (proef?.key === 'form') proef = null
  }

  const when = (ts) => new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' })
  // Rood: mislukt, of de limiet van een echte regel. Wat een proefregel deed of liet, blijft neutraal.
  // De server vertaalt het resultaat: Nederlands of Engels.
  const bad = (r) => !!r && (/^(mislukt|failed)/.test(r) || (/^(limiet|limit)/.test(r) && !/\((proef|trial)\)/.test(r)))
  let valid = $derived(form.pick === 'ssh' ? form.host_id && /^[A-Za-z0-9@._:-]+$/.test(form.name.trim()) : form.pick !== '')
</script>

<div class="heal">
  <span class="lbl">{t('heal.titel')}</span>
  {#each rules as r (r.id)}
    <div class="rule" class:off={!r.enabled}>
      <span class="what">
        {#if r.dry_run}<span class="tag" title={t('heal.proef_t')}>{t('proef.tag')}</span>{/if}
        {@html tHtml('heal.als', { n: r.after, regel: r.describe, max: r.max_per_hour })}
      </span>
      {#if r.last_at}<small class="res" class:e={bad(r.last_result)}>
        {t('hooks.laatst', { tijd: when(r.last_at) })}: {r.last_result}</small>{/if}
      <span class="btns">
        <button class="mini" onclick={() => toggle(r)}>{r.enabled ? t('cfb.uitzetten_k') : t('heal.aanzetten')}</button>
        <button class="mini" onclick={() => toggleProef(r)}
                title={r.dry_run ? t('heal.echt_t') : t('heal.alleen_proef_t')}>
          {r.dry_run ? t('heal.echt_maken_k') : t('heal.alleen_proef')}</button>
        <button class="mini" disabled={busy === r.id} onclick={() => tryRule(r)}
                title={t('heal.proef_knop_t')}>{busy === r.id ? t('heal.kijken') : t('proef.tag')}</button>
        <button class="mini" onclick={() => test(r)} title={t('heal.test_t')}>{t('heal.test')}</button>
        <button class="mini" onclick={() => remove(r)} aria-label={t('heal.verwijderen_lbl')}>✕</button>
      </span>
    </div>
    {#if proef?.key === r.id}<ProefPlan plan={proef.plan} onclose={() => (proef = null)} />{/if}
  {/each}
  {#if adding}
    <div class="form">
      <label>{t('heal.down_na')} <input type="number" min="1" max="60" bind:value={form.after} /> {t('heal.checks')}</label>
      <select bind:value={form.pick} aria-label={t('heal.actie')}>
        <option value="">{t('heal.kies')}</option>
        {#each actions || [] as a, i}<option value={String(i)}>{a.service}: {a.label} {a.target || ''}</option>{/each}
        <option value="ssh">{t('heal.ssh')}</option>
      </select>
      {#if form.pick === 'ssh'}
        <div class="row">
          <select bind:value={form.host_id} aria-label="Host">
            <option value={null}>— host —</option>
            {#each hosts as h}<option value={h.id}>{h.name}</option>{/each}
          </select>
          <select bind:value={form.op} aria-label={t('hooks.soort')}><option value="systemctl">systemctl restart</option><option value="docker">docker restart</option></select>
          <input bind:value={form.name} placeholder={form.op === 'docker' ? t('heal.container_ph') : t('heal.dienst_ph')} />
        </div>
      {/if}
      <label>{t('heal.hoogstens')} <input type="number" min="1" max="5" bind:value={form.max_per_hour} /> {t('heal.per_uur')}</label>
      <small class="m">{t('heal.melden')}</small>
      <label class="chk"><input type="checkbox" bind:checked={form.dry_run} /> {t('heal.alleen_proef_lang')}</label>
      <div class="row">
        <button class="btn" disabled={!valid} onclick={save}>{t('heal.bewaren')}</button>
        <button class="mini" disabled={!valid || busy === 'form'} onclick={tryForm}
                title={t('heal.proef_form_t')}>{busy === 'form' ? t('heal.kijken') : t('proef.tag')}</button>
        <button class="mini" onclick={cancel}>{t('alg.annuleren_k')}</button>
      </div>
      {#if proef?.key === 'form'}<ProefPlan plan={proef.plan} onclose={() => (proef = null)} />{/if}
    </div>
  {:else}
    <button class="mini add" onclick={startAdd}>+ {t('logrules.regel')}</button>
    {#if !rules.length}<small class="m">{t('heal.vb', { naam: service.name })}</small>{/if}
  {/if}
  {#if msg}<p class="msg" class:e={msg.startsWith('✕')}>{msg}</p>{/if}
</div>

<style>
  .heal { margin-top: 14px }
  .lbl { display: block; margin-bottom: 4px }
  .rule { display: flex; flex-wrap: wrap; gap: 4px 10px; align-items: center; padding: 6px 8px; border-radius: 9px; background: var(--fill); margin-bottom: 4px; font-size: 12.5px }
  .rule.off { opacity: .55 }
  .what { flex: 1; min-width: 200px }
  .what b { font-weight: 500; color: var(--text-h) }
  .what small, .m { color: var(--muted); font-size: 11.5px }
  .tag { margin-right: 4px; font-size: 10.5px; padding: 0 6px; border-radius: 6px; border: 1px solid var(--mid); color: var(--mid) }
  .res { flex-basis: 100%; color: var(--muted); font-size: 11.5px }
  .btns { display: flex; flex-wrap: wrap; gap: 4px }
  .e { color: var(--err) !important }
  .form { display: flex; flex-direction: column; gap: 8px; padding: 10px; border: 1px solid var(--line); border-radius: 10px; font-size: 12.5px }
  .form label { display: flex; gap: 6px; align-items: center; color: var(--muted) }
  .form label input { width: 64px }
  .form label.chk input { width: auto }
  .row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center }
  .row input { flex: 1; min-width: 160px }
  .add { margin-right: 8px }
  .msg { font-size: 12px; color: var(--ok); margin: 6px 0 0 }
</style>
