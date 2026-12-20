<script>
  import { onMount } from 'svelte'
  import { api, poll, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { copyText } from './copy.js'
  import { dash } from './dash.svelte.js'
  import CopyCmd from './CopyCmd.svelte'
  import ProefPlan from './ProefPlan.svelte'
  import { dateLocale, t } from './i18n.js'

  // net → check van buitenaf: een gratis Cloudflare Worker bekijkt de gekozen tegels vanuit het netwerk van Cloudflare.
  // Het dashboard vraagt hem elke minuut om de tegels met het oudste resultaat; de Worker belt zelf nooit naar hier.
  // Geheimen komen nooit in de browser, behalve het geheim dat je bij zelf plakken hier zelf maakt (één keer getoond).
  let data = $state(null)
  let error = $state('')
  let busy = $state('')
  let msg = $state('')
  let plan = $state(null)
  // Het formulier: één keer gevuld uit wat bewaard is, zodat het verversen elke 30 s niets overschrijft.
  let filled = false
  let apiId = $state(null)
  let domains = $state('')
  let workerUrl = $state('')
  // Zelf plakken: het geheim dat deze browser maakte, en het script om te kopiëren.
  let secret = $state('')
  let script = $state(null)
  let copied = $state(false)
  let view = $state('gecheckt')
  let voorstel = $state(null)
  let picked = $state({})

  async function load() {
    try {
      const d = await api('/buitencheck')
      data = d
      error = ''
      if (!filled) {
        apiId = d.api?.id ?? null
        domains = d.suffixes.join(', ')
        workerUrl = d.worker_url || ''
        filled = true
      }
    } catch (e) { error = e.message }
  }
  onMount(() => {
    load()
    return poll(load, 30000)
  })

  const hhmm = (ts) => (ts ? new Date(ts).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' }) : '')
  const suffixes = () => domains.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean)
  const host = (url) => { try { return new URL(url).host } catch { return url || '' } }

  let tiles = $derived(data?.tiles || [])
  let down = $derived(tiles.filter((x) => x.vanbuiten.status === 'down').length)
  let waiting = $derived(tiles.filter((x) => x.vanbuiten.status === 'wacht').length)
  let withToken = $derived((data?.apis || []).filter((a) => a.workers_token))
  let paste = $derived(data?.how === 'plakken')
  let checked = $derived(Object.values(picked).filter(Boolean).length)

  // Waarom een tegel die van buitenaf stuk is geen eigen melding kreeg.
  const QUIET = {
    groep: t('bc.q_groep'), massa: t('bc.q_massa'), dashboard: t('bc.q_dashboard'),
    onderhoud: t('bc.q_onderhoud'), pauze: t('bc.q_pauze'), thuis: t('bc.q_thuis'),
    ouder: t('bc.q_ouder'), npm: t('bc.q_npm'), tunnel: t('bc.q_tunnel'),
  }
  function line(x) {
    const b = x.vanbuiten
    if (b.status === 'wacht') return { text: b.at ? t('bc.wacht_nieuw') : t('bc.wacht_eerste'), cls: 'm' }
    const home = x.inside === 'up' ? `${t('bc.thuis')} ✓ · ` : x.inside === 'down' ? `${t('bc.thuis')} ✕ · ` : ''
    if (b.status === 'up') return { text: `${home}${t('bc.buiten')} ✓${b.ms != null ? ` ${b.ms} ms` : ''}`, cls: 'g' }
    if (b.quiet) return { text: `${t('bc.buiten')} ✕ · ${QUIET[b.quiet] || t('bc.stil', { x: b.quiet })}`, cls: 'm' }
    // Thuis ook stuk: die melding kwam al van de check van binnenuit.
    if (x.inside === 'down') return { text: `${t('bc.thuis')} ✕ · ${t('bc.buiten')} ✕`, cls: 'm' }
    return { text: `${home}${t('bc.buiten')} ✕`, cls: 'e' }
  }
  function testLine(r) {
    if (r.error) return `✕ ${r.error}`
    const extra = r.promoted ? ` · ${t('bc.nieuw_in_gebruik')}` : ''
    if (!r.service) return `✓ ${t('bc.antwoordt')}${r.colo ? ` ${t('sd.vanuit', { x: r.colo })}` : ''}${extra}`
    if (!r.ok) return `✕ ${r.service}: ${r.why || `HTTP ${r.code}`}${extra}`
    return `✓ ${r.service}: ${r.code} in ${r.ms} ms${r.colo ? ` ${t('sd.vanuit', { x: r.colo })}` : ''}${r.note ? ` · ${r.note}` : ''}${extra}`
  }

  async function run(what, fn) {
    busy = what
    msg = ''
    try { await fn(); error = '' } catch (e) { error = e.message } finally { busy = '' }
  }

  // --- in Cloudflare zetten ---------------------------------------------------------------------------------
  const deployBody = (rotate) => ({ rotate, api_id: apiId, suffixes: suffixes().length ? suffixes() : null })
  const proef = (rotate = false) => run('proef', async () => {
    plan = (await api('/buitencheck/deploy/proef', { method: 'POST', body: deployBody(rotate) })).plan
  })
  async function deploy(rotate = false) {
    const q = !data.ready ? [t('bc.d1'), t('bc.zetten')]
      : rotate ? [t('bc.d2'), t('bc.opnieuw_zetten')]
      : [t('bc.d3'), t('bc.opnieuw_zetten')]
    if (!(await ask(q[0], { ok: q[1] }))) return
    await run('deploy', async () => {
      const r = await withReauth(() => api('/buitencheck/deploy', { method: 'POST', body: deployBody(rotate) }))
      plan = null
      await load()
      msg = `${t('bc.gezet')} ${testLine(r.test)}`
    })
  }
  async function removeToken() {
    if (!(await ask(t('bc.token_weg_vraag'), { ok: t('sp.weghalen') }))) return
    await run('token', async () => {
      data = await api(`/buitencheck/workers-token${data.api ? `?api_id=${data.api.id}` : ''}`, { method: 'DELETE' })
    })
  }

  // --- zelf plakken -----------------------------------------------------------------------------------------
  function newSecret() {
    // 32 willekeurige bytes, base64url: 43 tekens.
    const b = crypto.getRandomValues(new Uint8Array(32))
    return btoa(String.fromCharCode(...b)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  }
  const makeSecret = () => run('secret', async () => {
    const s = newSecret()
    await withReauth(() => api('/buitencheck/token', { method: 'POST', body: { token: s } }))
    secret = s
    await load()
  })
  async function loadScript() {
    if (!script) script = await api('/buitencheck/script')
    return script
  }
  const copyScript = () => run('script', async () => {
    copied = await copyText((await loadScript()).script)
    if (copied) setTimeout(() => (copied = false), 1500)
  })
  function showScript(e) {
    if (e.currentTarget.open) loadScript().catch((x) => (error = x.message))
  }
  const testAndEnable = () => run('test', async () => {
    await withReauth(() => api('/buitencheck/settings', { method: 'PUT', body: { worker_url: workerUrl.trim() || null } }))
    const r = await api('/buitencheck/test', { method: 'POST', body: { next: true } })
    if (r.promoted) secret = ''
    await load()
    msg = testLine(r)
  })
  const pasted = () => run('test', async () => {
    const r = await api('/buitencheck/test', { method: 'POST', body: { next: true } })
    if (r.promoted) secret = ''
    await load()
    msg = testLine(r)
  })
  const cancelNext = () => run('cancel', async () => {
    data = await api('/buitencheck/token-next', { method: 'DELETE' })
    secret = ''
  })

  // --- ingesteld --------------------------------------------------------------------------------------------
  const testNow = () => run('test', async () => {
    msg = testLine(await api('/buitencheck/test', { method: 'POST', body: {} }))
  })
  async function toggle() {
    if (data.enabled && !(await ask(t('bc.uit_vraag'), { ok: t('bc.uitzetten'), danger: true }))) return
    await run('toggle', async () => {
      data = await withReauth(() => api('/buitencheck/settings', { method: 'PUT', body: { enabled: !data.enabled } }))
    })
  }
  function rotate() {
    if (paste) makeSecret()
    else deploy(true)
  }

  // --- tegels -----------------------------------------------------------------------------------------------
  async function openVoorstel(which) {
    view = which
    if (voorstel) return
    try {
      voorstel = await api('/buitencheck/voorstel')
      picked = Object.fromEntries(voorstel.suggest.map((x) => [x.id, x.pick]))
    } catch (e) { error = e.message }
  }
  const addTiles = () => run('tiles', async () => {
    const add = Object.keys(picked).filter((k) => picked[k]).map(Number)
    await api('/buitencheck/tiles', { method: 'PUT', body: { add } })
    voorstel = null
    picked = {}
    view = 'gecheckt'
    await load()
  })
  async function removeTile(tl) {
    if (!(await ask(t('bc.tegel_weg_vraag', { naam: tl.name }), { ok: t('sp.weghalen'), danger: true }))) return
    await run('tiles', async () => {
      await withReauth(() => api('/buitencheck/tiles', { method: 'PUT', body: { remove: [tl.id] } }))
      voorstel = null
      await load()
    })
  }
</script>

{#if error}<p class="err">{error}</p>{/if}
{#if !data}
  {#if !error}<p class="hint">{t('alg.laden')}</p>{/if}
{:else}
  {#if !data.ready}
    <p class="hint">{t('bc.intro')}</p>
    <div class="ways">
      <section class="box">
        <b>{t('bc.via_cf')}</b>
        {#if data.apis.length}
          <label class="lbl" for="bc-api">Cloudflare-API</label>
          <select id="bc-api" bind:value={apiId}>
            {#each data.apis as a (a.id)}<option value={a.id}>{a.name}{a.workers_token ? '' : ` (${t('bc.zonder_token')})`}</option>{/each}
          </select>
        {/if}
        {#if !withToken.length}
          <p class="hint small">{t('bc.geen_token')}
            <button class="mini" onclick={() => dash.open('apis')}>{t('exp.apis_open')}</button></p>
        {/if}
        <label class="lbl" for="bc-dom">{t('bc.domeinen')}</label>
        <input id="bc-dom" type="text" bind:value={domains} placeholder="example.com" autocomplete="off" />
        <div class="btns">
          <button class="mini" disabled={!!busy} onclick={() => proef()}>{busy === 'proef' ? t('alg.bezig') : t('proef.tag')}</button>
          <button class="mini" disabled={!!busy || !withToken.length} onclick={() => deploy()}>{busy === 'deploy' ? t('alg.bezig') : t('bc.in_cf')}</button>
        </div>
      </section>
      <section class="box">
        <b>{t('bc.zelf')}</b>
        <ol class="steps">
          <li>{t('bc.s1')}
            <div class="btns"><button class="mini" disabled={!!busy} onclick={makeSecret}>{t('bc.geheim_maken')}</button></div>
            {#if secret}
              <CopyCmd cmd={secret} />
              <small class="w">{t('bc.plak')}</small>
            {/if}
          </li>
          <li>Cloudflare → Workers &amp; Pages → Create → Start with Hello World. {t('rb.naam')}: <b>{data.name || t('bc.naam_na')}</b>. Deploy.</li>
          <li>{t('bc.s3')}
            <div class="btns"><button class="mini" disabled={!!busy} onclick={copyScript}>{copied ? `✓ ${t('bc.gekopieerd')}` : t('bc.script_kopieren')}</button></div>
            <details ontoggle={showScript}>
              <summary>{t('bc.script_bekijken')}</summary>
              {#if script}<pre class="script">{script.script}</pre>{:else}<p class="hint small">{t('alg.laden')}</p>{/if}
            </details>
          </li>
          <li>{t('bc.s4')} (<b>{data.suffixes.join(',') || 'example.com'}</b>).</li>
          <li>{t('bc.s5')}
            <label class="lbl" for="bc-url">{t('bc.adres')}</label>
            <input id="bc-url" type="url" bind:value={workerUrl} autocomplete="off"
                   placeholder={`https://${data.name || 'homepage-buitencheck-…'}.<${t('bc.naam_k')}>.workers.dev`} />
            <div class="btns"><button class="mini" disabled={!!busy || !workerUrl.trim()} onclick={testAndEnable}>{busy === 'test' ? t('alg.bezig') : t('bc.testen')}</button></div>
          </li>
        </ol>
      </section>
    </div>
  {:else}
    <div class="head">
      {#if !data.enabled}
        <b class="m">{t('bc.uit')}</b>
      {:else if data.worker.error && data.worker.fail}
        <b class="e">{t('bc.antwoordt_niet', { x: data.worker.error })}</b>
      {:else if data.worker.ok_at}
        <b class="g">{t('bc.in_orde', { tijd: hhmm(data.worker.ok_at), x: data.worker.colo || '?' })}</b>
      {:else}
        <b class="m">{t('bc.eerste_ronde')}</b>
      {/if}
      <small>{t('bc.telling', { n: tiles.length, d: down, w: waiting })}</small>
    </div>
    {#if data.mass}
      <p class="banner e">{t('bc.massa', { tijd: hhmm(data.mass.since) })}: {data.mass.why}</p>
    {/if}
    {#each data.groups as g (g.cause)}
      <p class="banner e">{t('bc.groep', { n: g.count, tijd: hhmm(g.since) })}: {g.why}</p>
    {/each}
    {#if data.token_next_at}
      <div class="banner w">
        <span>{t('bc.wacht_geheim', { tijd: hhmm(data.token_next_at) })}</span>
        {#if secret}<CopyCmd cmd={secret} /><small>{t('bc.plak')}</small>{/if}
        <div class="btns">
          <button class="mini" disabled={!!busy} onclick={pasted}>{t('bc.geplakt')}</button>
          <button class="mini" disabled={!!busy} onclick={cancelNext}>{t('alg.annuleren_k')}</button>
        </div>
      </div>
    {/if}
    {#if data.deployed && data.api?.workers_token}
      <div class="banner">
        <span>{t('bc.token_nodig')}</span>
        <button class="mini" disabled={!!busy} onclick={removeToken}>{t('bc.token_weg')}</button>
      </div>
    {/if}
    {#if data.worker.script != null && data.worker.script < data.script_version}
      <div class="banner w">
        <span>{t('bc.nieuwe_versie')}</span>
        {#if !paste}<button class="mini" disabled={!!busy} onclick={() => proef()}>{t('proef.tag')}</button>{/if}
      </div>
    {/if}
    <div class="btns">
      <button class="mini" disabled={!!busy} onclick={testNow}>{busy === 'test' ? t('alg.bezig') : t('bc.test_nu')}</button>
      <button class="mini" disabled={!!busy} onclick={toggle}>{data.enabled ? t('cfb.uitzetten_k') : t('heal.aanzetten')}</button>
      <button class="mini" disabled={!!busy} onclick={rotate}>{t('bc.nieuw_geheim')}</button>
      {#if paste}
        <button class="mini" disabled={!!busy} onclick={copyScript}>{copied ? `✓ ${t('bc.gekopieerd')}` : t('bc.script_kopieren')}</button>
      {:else}
        <button class="mini" disabled={!!busy} onclick={() => proef()}>{t('proef.tag')}</button>
        <button class="mini" disabled={!!busy} onclick={() => deploy()}>{t('bc.opnieuw_zetten_k')}</button>
      {/if}
    </div>
  {/if}

  {#if msg}<p class="small" class:e={msg.startsWith('✕') || msg.includes(' ✕ ')} class:g={!msg.startsWith('✕') && !msg.includes(' ✕ ')}>{msg}</p>{/if}
  {#if plan}<ProefPlan {plan} onclose={() => (plan = null)} />{/if}

  <div class="seg" role="group" aria-label={t('bc.tegels')}>
    <button class="mini" class:on={view === 'gecheckt'} aria-pressed={view === 'gecheckt'} onclick={() => (view = 'gecheckt')}>{t('bc.gecheckt')} ({tiles.length})</button>
    <button class="mini" class:on={view === 'voorstel'} aria-pressed={view === 'voorstel'} onclick={() => openVoorstel('voorstel')}>{t('bc.voorstel')}{voorstel ? ` (${voorstel.suggest.length})` : ''}</button>
    <button class="mini" class:on={view === 'rest'} aria-pressed={view === 'rest'} onclick={() => openVoorstel('rest')}>{t('bc.rest')}{voorstel ? ` (${voorstel.other.length})` : ''}</button>
  </div>

  {#if view === 'gecheckt'}
    {#each tiles as tl (tl.id)}
      {@const l = line(tl)}
      <div class="tile">
        <div class="tw">
          <div class="l1"><b>{tl.name}</b><span class={l.cls}>{l.text}</span></div>
          <small>{host(tl.url)}{#if tl.problem} · <span class="e">{tl.problem}</span>{/if}{#if tl.vanbuiten.why} · {tl.vanbuiten.why}{:else if tl.vanbuiten.note} · {tl.vanbuiten.note}{/if}{#if tl.vanbuiten.since && tl.vanbuiten.status !== 'wacht'} · {t('devices.sinds', { datum: hhmm(tl.vanbuiten.since) })}{/if}</small>
        </div>
        <button class="mini x del" disabled={!!busy} aria-label={t('bc.niet_meer_lbl', { naam: tl.name })}
                title={t('bc.niet_meer')} onclick={() => removeTile(tl)}>✕</button>
      </div>
    {:else}
      <p class="hint">{t('bc.geen_tegels')}</p>
    {/each}
  {:else if !voorstel}
    <p class="hint">{t('alg.laden')}</p>
  {:else if view === 'voorstel'}
    {#each voorstel.suggest as s (s.id)}
      <label class="tile pick">
        <input type="checkbox" bind:checked={picked[s.id]} />
        <span class="tw">
          <span class="l1"><b>{s.name}</b></span>
          <small>{host(s.url)}{#if s.npm} · {s.npm === 'toegangslijst in NPM' ? t('bc.al_thuis') : s.npm}{/if}</small>
        </span>
      </label>
    {:else}
      <p class="hint">{t('bc.geen_meer')}</p>
    {/each}
    {#if voorstel.suggest.length}
      <div class="btns"><button class="mini" disabled={!!busy || !checked} onclick={addTiles}>{t('bc.toevoegen')} ({checked})</button></div>
    {/if}
  {:else}
    {#each voorstel.other as o (o.id)}
      <div class="tile"><div class="tw"><div class="l1"><b>{o.name}</b><span class="m">{o.why}</span></div>
        <small>{o.url || t('bc.geen_adres')}</small></div></div>
    {:else}
      <p class="hint">{t('bc.niets')}</p>
    {/each}
  {/if}

  <p class="hint small">{t('bc.gratis')}</p>
{/if}

<style>
  .ways { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; align-items: start }
  @media (max-width: 600px) { .ways { grid-template-columns: 1fr } }
  .box { padding: 10px 12px; border-radius: 10px; border: 1px solid var(--line); background: var(--fill); min-width: 0 }
  .box > b, .head b { color: var(--text-h); font-weight: 500; font-size: 13px }
  .steps { padding-left: 18px; margin: 6px 0 0; font-size: 12.5px; line-height: 1.5 }
  .steps li { margin-bottom: 8px }
  .steps b { color: var(--text-h); font-weight: 500; overflow-wrap: anywhere }
  input, select { width: 100%; box-sizing: border-box }
  .btns { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 4px; align-items: center }
  details { margin-top: 4px }
  summary { color: var(--muted); font-size: 11.5px; cursor: pointer }
  .script { max-height: 240px; overflow: auto; max-width: 100%; font-size: 11px; margin-top: 4px }
  .head { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; margin-bottom: 6px }
  .head small { color: var(--dim); font-size: 11.5px }
  .banner { margin: 6px 0; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--line-2); font-size: 12.5px;
            display: flex; flex-direction: column; gap: 4px; align-items: flex-start }
  .banner.e { border-color: rgba(229, 139, 139, .5) }
  .banner.w { border-color: rgba(230, 181, 107, .5) }
  .banner small { color: var(--muted) }
  .seg { display: flex; flex-wrap: wrap; gap: 6px; margin: 14px 0 6px }
  .tile { display: flex; gap: 8px; align-items: center; padding: 6px 0; border-bottom: 1px solid rgba(255, 255, 255, .05);
          font-size: 12.5px }
  .tile.pick { cursor: pointer }
  .tile.pick input { width: auto; accent-color: #bbb; flex-shrink: 0 }
  .tw { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px }
  .l1 { display: flex; gap: 4px 10px; flex-wrap: wrap; align-items: baseline; min-width: 0 }
  .l1 b { color: var(--text-h); font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100% }
  .tw small { color: var(--dim); font-size: 11.5px; overflow-wrap: anywhere }
  .del { width: 36px; height: 36px; padding: 0; flex-shrink: 0 }
  .small { font-size: 11.5px; margin-top: 10px }
  .g { color: var(--ok) }
  .w { color: var(--mid) }
  .e { color: var(--err) }
  .m { color: var(--muted) }
</style>
