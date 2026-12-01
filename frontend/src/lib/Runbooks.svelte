<script>
  import { onDestroy } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'

  // Runbooks: een opgeslagen reeks stappen over meerdere machines (bv. "alles netjes afsluiten"), met één knop en de
  // uitvoer per stap. Een stap is een commando op een SSH-host uit de terminal.
  let { onclose } = $props()

  let books = $state([])
  let hosts = $state([])
  let limits = $state({ max_steps: 30, max_timeout: 1800 })
  let error = $state('')
  let sel = $state(null) // id van het open runbook, 'nieuw', of null (lijst)
  let form = $state(null)
  let proef = $state(null)
  let run = $state(null)
  let runs = $state([]) // eerdere runs van het open runbook (zonder uitvoer)
  let timer = null

  const hostName = (id) => hosts.find((h) => h.id === id)?.name || `host ${id}`
  const STATUS = { bezig: 'bezig…', klaar: 'klaar', fout: 'mislukt', gestopt: 'gestopt', onderbroken: 'onderbroken (de homepage herstartte)' }
  const when = (t) => (t ? new Date(t).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' }) : '')

  async function load() {
    try {
      const [r, h] = await Promise.all([api('/runbooks'), api('/ssh/hosts')])
      books = r.runbooks
      limits = { max_steps: r.max_steps, max_timeout: r.max_timeout }
      hosts = h
      error = ''
    } catch (e) { error = e.message }
  }
  load()

  function open(b) {
    sel = b.id
    form = { name: b.name, description: b.description || '', steps: b.steps.map((s) => ({ ...s })) }
    proef = null
    run = b.last_run
    runs = []
    if (run?.status === 'bezig') follow(run.id)
    loadRuns(b.id)
  }
  async function loadRuns(id) {
    try { runs = (await api(`/runbooks/${id}/runs`)).runs } catch { runs = [] }
  }
  async function showRun(id) {
    if (!id || id === run?.id) return
    try { run = await api(`/runbooks/runs/${id}`); if (run.status === 'bezig') follow(run.id) } catch (e) { error = e.message }
  }
  // Een kopie als nieuw runbook: de stappen blijven, je past aan en bewaart.
  function duplicate() {
    const name = `${form.name} (kopie)`.slice(0, 80)
    sel = 'nieuw'
    form = { name, description: form.description, steps: form.steps.map((s) => ({ ...s })) }
    proef = null
    run = null
    runs = []
  }
  function nieuw() {
    sel = 'nieuw'
    form = { name: '', description: '', steps: [{ host_id: hosts[0]?.id ?? null, command: '', timeout: 120, on_error: 'stop' }] }
    proef = null
    run = null
  }
  const addStep = () => (form.steps = [...form.steps, { host_id: form.steps.at(-1)?.host_id ?? hosts[0]?.id ?? null, command: '', timeout: 120, on_error: 'stop' }])
  const delStep = (i) => (form.steps = form.steps.filter((_, j) => j !== i))
  function move(i, d) {
    const s = [...form.steps]
    ;[s[i], s[i + d]] = [s[i + d], s[i]]
    form.steps = s
  }

  async function save() {
    const body = { name: form.name.trim(), description: form.description.trim() || null,
                   steps: form.steps.map((s) => ({ host_id: s.host_id, command: s.command, timeout: Number(s.timeout) || 120, on_error: s.on_error })) }
    // Ging je intussen terug naar de lijst (of naar een ander runbook), dan blijf je daar: het bewaren mag je niet
    // terugtrekken naar dit runbook.
    const was = sel
    try {
      const r = was === 'nieuw'
        ? await withReauth(() => api('/runbooks', { method: 'POST', body }))
        : await withReauth(() => api(`/runbooks/${was}`, { method: 'PUT', body }))
      await load()
      if (sel === was) open(books.find((b) => b.id === r.id) || r)
    } catch (e) { error = e.message }
  }
  async function remove() {
    if (!(await ask(`Runbook "${form.name}" verwijderen?`, { ok: 'Verwijderen', danger: true }))) return
    try {
      await withReauth(() => api(`/runbooks/${sel}`, { method: 'DELETE' }))
      sel = null
      await load()
    } catch (e) { error = e.message }
  }
  async function check() {
    try { proef = await api(`/runbooks/${sel}/proef`); error = '' } catch (e) { error = e.message }
  }
  async function start() {
    const b = books.find((x) => x.id === sel)
    const lijst = b.steps.map((s, i) => `${i + 1}. ${hostName(s.host_id)}: ${s.command}`).join('\n')
    if (!(await ask(`"${b.name}" nu uitvoeren? De stappen lopen na elkaar:\n${lijst}`, { ok: 'Uitvoeren', danger: true }))) return
    try {
      run = await withReauth(() => api(`/runbooks/${sel}/run`, { method: 'POST' }))
      error = ''
      follow(run.id)
      loadRuns(sel)
    } catch (e) { error = e.message }
  }
  function follow(id) {
    clearInterval(timer)
    timer = setInterval(async () => {
      try {
        run = await api(`/runbooks/runs/${id}`)
        if (run.status !== 'bezig') { clearInterval(timer); load(); if (sel !== null && sel !== 'nieuw') loadRuns(sel) }
      } catch (e) { error = e.message; clearInterval(timer) }
    }, 1000)
  }
  async function stop() {
    try { await api(`/runbooks/runs/${run.id}/stop`, { method: 'POST' }) } catch (e) { error = e.message }
  }
  onDestroy(() => clearInterval(timer))

  const dirty = $derived(sel !== null && sel !== 'nieuw' && form && JSON.stringify({ n: form.name, d: form.description || '', s: form.steps }) !==
    JSON.stringify((({ name, description, steps }) => ({ n: name, d: description || '', s: steps }))(books.find((b) => b.id === sel) || {})))
  const valid = $derived(form && form.name.trim() && form.steps.length && form.steps.every((s) => s.host_id && s.command.trim()))
</script>

<Modal title="runbook" {onclose} wide guard={() => dirty || (sel === 'nieuw' && !!(form?.name.trim() || form?.steps.some((x) => x.command.trim())))}>
  {#if error}<p class="e">{error}</p>{/if}
  {#if sel === null}
    {#each books as b (b.id)}
      <button class="item" onclick={() => open(b)}>
        <b>{b.name}</b>
        <small>{b.steps.length} stap{b.steps.length === 1 ? '' : 'pen'} · {[...new Set(b.steps.map((s) => hostName(s.host_id)))].join(', ')}
          {#if b.last_run} · laatst {when(b.last_run.started_at)}: <span class="st {b.last_run.status}">{STATUS[b.last_run.status]}</span>{/if}</small>
      </button>
    {:else}
      <p class="hint">Nog geen runbooks. Een runbook is een reeks commando's op je machines die je met één knop na elkaar laat lopen, bv. eerst de CT's netjes stoppen en dan de nodes afsluiten.</p>
    {/each}
    <div class="row">
      <button class="btn" onclick={nieuw} disabled={!hosts.length}>+ runbook</button>
      {#if !hosts.length}<span class="hint">Voeg eerst SSH-hosts toe in Beheer → Terminal.</span>{/if}
    </div>
  {:else}
    <div class="row top"><button class="mini" onclick={() => { sel = null; clearInterval(timer) }}>← alle runbooks</button></div>
    <div class="grid">
      <label>Naam<input id="rb-name" bind:value={form.name} maxlength="80" /></label>
      <label>Uitleg (optioneel)<input id="rb-desc" bind:value={form.description} maxlength="2000" /></label>
    </div>
    <ol class="steps">
      {#each form.steps as s, i (i)}
        <li>
          <div class="sr">
            <select bind:value={s.host_id} aria-label="Host van stap {i + 1}">
              {#each hosts as h (h.id)}<option value={h.id}>{h.folder ? `${h.folder} / ` : ''}{h.name}</option>{/each}
            </select>
            <label class="sm">time-out <input type="number" min="5" max={limits.max_timeout} bind:value={s.timeout} aria-label="Time-out van stap {i + 1} in seconden" /> s</label>
            <select bind:value={s.on_error} aria-label="Bij een fout in stap {i + 1}">
              <option value="stop">bij fout: stoppen</option>
              <option value="verder">bij fout: verder</option>
            </select>
            <button class="mini" disabled={i === 0} onclick={() => move(i, -1)} aria-label="Stap {i + 1} omhoog">↑</button>
            <button class="mini" disabled={i === form.steps.length - 1} onclick={() => move(i, 1)} aria-label="Stap {i + 1} omlaag">↓</button>
            <button class="mini x" disabled={form.steps.length === 1} onclick={() => delStep(i)} aria-label="Stap {i + 1} weg">✕</button>
          </div>
          <textarea class="cmd" rows="2" bind:value={s.command} spellcheck="false" placeholder="bv. pct shutdown 105 --timeout 120" aria-label="Commando van stap {i + 1}"></textarea>
        </li>
      {/each}
    </ol>
    <div class="row">
      <button class="mini" onclick={addStep} disabled={form.steps.length >= limits.max_steps}>+ stap</button>
      <button class="btn" onclick={save} disabled={!valid || (sel !== 'nieuw' && !dirty)}>Bewaren</button>
      {#if sel !== 'nieuw'}
        <button class="btn alt" onclick={check} disabled={dirty}>proef</button>
        <button class="btn danger" onclick={start} disabled={dirty || run?.status === 'bezig'}>▶ uitvoeren</button>
        <button class="mini" onclick={duplicate} disabled={dirty} title="Een kopie maken als nieuw runbook">dupliceren</button>
        <button class="mini x" onclick={remove}>verwijderen</button>
      {/if}
    </div>
    {#if dirty}<p class="hint">Bewaar eerst je wijzigingen; dan kan je het runbook uitvoeren.</p>{/if}
    {#if proef}
      <div class="proef">
        <p><b>Proef</b>: er is niets uitgevoerd. Zo zou het lopen:</p>
        <ol>{#each proef.steps as s, i (i)}<li><b>{s.host}</b>: <code>{s.command}</code>{s.on_error === 'verder' ? ' (bij fout: verder)' : ''}</li>{/each}</ol>
        {#if proef.problems.length}{#each proef.problems as p (p)}<p class="e">{p}</p>{/each}{:else}<p class="ok">Alle hosts zijn bekend en hun hostsleutel is bevestigd.</p>{/if}
      </div>
    {/if}
    {#if run}
      <div class="run" aria-live="polite">
        <p><b>Run van {when(run.started_at)}</b>: <span class="st {run.status}">{STATUS[run.status]}</span>
          {#if run.status === 'bezig'}<button class="mini x" onclick={stop}>stoppen</button>{/if}
          {#if runs.length > 1}
            <select class="runs" value={run.id} onchange={(e) => showRun(Number(e.currentTarget.value))} aria-label="Eerdere runs" data-nodirty>
              {#each runs as x (x.id)}<option value={x.id}>{when(x.started_at)} · {STATUS[x.status]}{x.failed ? ` · ${x.failed} mislukt` : ''}</option>{/each}
            </select>
          {/if}</p>
        {#each run.results as r (r.step)}
          <details open={r.status !== 'ok'}>
            <summary><span class="st {r.status === 'ok' ? 'klaar' : 'fout'}">{r.status === 'ok' ? '✓' : '✕'}</span> stap {r.step} · {r.host || hostName(r.host_id)} · <code>{r.command}</code>
              <small>{r.rc !== undefined ? `exit ${r.rc} · ` : ''}{r.seconds} s</small></summary>
            {#if r.error}<p class="e">{r.error}</p>{/if}
            {#if r.out}<pre>{r.out}</pre>{/if}
            {#if r.err}<pre class="err">{r.err}</pre>{/if}
          </details>
        {/each}
      </div>
    {/if}
  {/if}
</Modal>

<style>
  .item { all: unset; cursor: pointer; display: flex; flex-direction: column; padding: 8px 10px; border-radius: 10px; margin-bottom: 6px; background: var(--fill) }
  .item:hover { background: var(--fill-h) }
  .item small { color: var(--dim); font-size: 12px }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 10px 0 }
  .row.top { margin-top: 0 }
  .grid { display: grid; grid-template-columns: 1fr 2fr; gap: 10px }
  .grid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted) }
  @media (max-width: 640px) { .grid { grid-template-columns: 1fr } }
  .steps { padding-left: 22px; margin: 12px 0 0 }
  .steps li { margin-bottom: 10px }
  .sr { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 4px }
  .sm { font-size: 12px; color: var(--muted) }
  .sm input { width: 64px }
  .cmd { width: 100%; box-sizing: border-box; font-family: var(--mono, monospace); font-size: 13px }
  .proef, .run { margin-top: 12px; padding: 10px 12px; border-radius: 10px; background: var(--fill); font-size: 13px }
  .proef ol { margin: 6px 0; padding-left: 20px }
  pre { white-space: pre-wrap; word-break: break-word; max-height: 240px; overflow: auto; font-size: 12px; margin: 6px 0 }
  pre.err { color: var(--err) }
  details { margin: 6px 0 }
  summary { cursor: pointer }
  summary small { color: var(--dim); margin-left: 6px }
  .st.klaar { color: var(--ok, #7fd99a) }
  .st.fout, .st.onderbroken { color: var(--err) }
  .st.bezig, .st.gestopt { color: var(--warn, #ffcf6e) }
  .e { color: var(--err); font-size: 13px }
  .ok { color: var(--ok, #7fd99a) }
  .hint { color: var(--muted); font-size: 12px }
  .runs { margin-left: 8px; font-size: 12px }
</style>
