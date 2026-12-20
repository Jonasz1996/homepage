<script>
  import { onMount } from 'svelte'
  import { api, ApiError, withReauth } from './api.js'
  import { dash } from './dash.svelte.js'
  import Modal from './Modal.svelte'
  import ProefPlan from './ProefPlan.svelte'
  import { t } from './i18n.js'

  // Noodplan: één document om af te drukken, met wat er waar draait, waar de back-ups staan en hoe je alles terugzet.
  // De worker maakt het elke maandag; het document zelf vraagt een recente 2FA (namen, IP- en MAC-adressen).
  // Het staat in een iframe zonder scripts: ook een fout in het escapen kan daar niets uitvoeren.
  let { onclose } = $props()

  let st = $state(null)
  let html = $state('')
  let error = $state('')
  let msg = $state('')
  let busy = $state(false)
  let needAuth = $state(false)
  let plan = $state(null)
  let frame = $state()

  // Afdrukken vanuit het iframe lukt niet in de app (WebView) en op een iPhone of iPad (die drukken de pagina eromheen af).
  const ua = navigator.userAgent
  const noPrint = /wv\)/.test(ua) || /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  const NO_PRINT = t('np.no_print')

  async function load() {
    try { st = await api('/noodplan'); error = '' } catch (e) { error = e.message }
  }
  onMount(async () => {
    await load()
    if (st?.at) await show()
    if (st?.running) {
      const before = st.at
      await wait()
      if (st?.at && st.at !== before) await show()
    }
  })

  async function show() {
    needAuth = false
    try {
      html = await withReauth(() => api('/noodplan/document?formaat=html'))
      error = ''
    } catch (e) {
      if (e.message === t('alg.geannuleerd')) needAuth = true
      else error = e.message
    }
  }

  async function wait() {
    // Tot een minuut of twee: elke 2 s kijken of het klaar is (ook als de worker het aan het maken is).
    for (let i = 0; i < 60 && st?.running; i++) {
      await new Promise((r) => setTimeout(r, 2000))
      await load()
    }
  }
  async function runNow() {
    busy = true
    msg = ''
    plan = null
    const before = st?.at
    const failedBefore = st?.failed?.at
    try {
      try {
        await api('/noodplan/run', { method: 'POST' })
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 409)) throw e
        msg = t('np.loopt_al')
      }
      await load()
      await wait()
      if (st?.running) msg = `✕ ${t('np.nog_bezig')}`
      else if (st?.at && st.at !== before) {
        msg = `✓ ${t('np.bijgewerkt_k')}`
        await show()
      } else if (st?.failed && st.failed.at !== failedBefore) msg = `✕ ${t('np.niet_bijgewerkt', { x: st.failed.error })}`
      else msg = `✕ ${t('np.niet_bijgewerkt', { x: t('np.kijk_log') })}`
    } catch (e) { msg = `✕ ${e.message}` } finally { busy = false }
  }
  async function proef() {
    plan = null
    try { plan = await api('/noodplan/proef', { method: 'POST' }); error = '' } catch (e) { error = e.message }
  }

  function print() {
    msg = ''
    if (noPrint || !frame?.contentWindow) { msg = NO_PRINT; return }
    try { frame.contentWindow.print() } catch { msg = NO_PRINT }
  }
  async function download(fmt) {
    msg = ''
    try {
      const text = fmt === 'html' && html ? html : await withReauth(() => api(`/noodplan/document?formaat=${fmt}`))
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([text], { type: fmt === 'html' ? 'text/html' : 'text/markdown' }))
      a.download = `noodplan-${day(st.at)}.${fmt}`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) {
      if (e.message !== t('alg.geannuleerd')) msg = `✕ ${e.message}`
    }
  }

  // Zo hoog als het document: het venster scrolt, niet het iframe (ook na het draaien van de gsm).
  function fit() {
    const doc = frame?.contentDocument
    if (doc?.documentElement) frame.style.height = doc.documentElement.scrollHeight + 'px'
  }

  const pad = (n) => String(n).padStart(2, '0')
  const day = (ts) => { const d = new Date(ts); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` }
  const DAYS = t('np.dagen').split(',')
  const full = (ts) => { const d = new Date(ts); return `${DAYS[d.getDay()]} ${d.getDate()}/${d.getMonth() + 1} ${pad(d.getHours())}:${pad(d.getMinutes())}` }
  const short = (ts) => { const d = new Date(ts); return `${d.getDate()}/${d.getMonth() + 1}` }
  let running = $derived(busy || !!st?.running)
  let bad = $derived((st?.sources || []).filter((s) => !s.ok))
</script>

<svelte:window onresize={fit} />

<Modal title={`less ${t('np.bestand')}.html`} {onclose} wide>
  {#if error}<p class="err">{error}</p>{/if}
  {#if !st && !error}<p class="hint">{t('alg.laden')}</p>
  {:else if st}
    {#if st.at}
      <p class="small">{t('np.bijgewerkt', { tijd: full(st.at) })}{#if st.next} · {t('np.volgende', { datum: short(st.next) })}{/if}{#if st.trigger === 'knop' && st.by} · {t('np.op_vraag', { wie: st.by })}{/if}</p>
    {:else}
      <p class="small">{@html t('np.nog_geen')}</p>
    {/if}

    <div class="row">
      <button class="mini" disabled={!html} onclick={print}>{t('np.afdrukken')}</button>
      <button class="mini" disabled={!st.at} onclick={() => download('html')} title={t('np.html_t')}>↓ html</button>
      <button class="mini" disabled={!st.at} onclick={() => download('md')} title={t('np.md_t')}>↓ {t('fmt.text')}</button>
      <button class="mini" disabled={running} onclick={runNow}>{running ? t('np.bijwerken_bezig') : t('np.nu_bijwerken')}</button>
      <button class="mini" disabled={running} onclick={proef} title={t('np.proef_t')}>{t('proef.tag')}</button>
    </div>
    {#if running}<p class="small m">{t('np.duurt')}{#if st.running_by === 'worker'} {t('np.worker')}{/if}</p>{/if}
    {#if msg}<p class="small" class:e={msg.startsWith('✕')} class:g={msg.startsWith('✓')}>{msg}</p>
    {:else if st.failed && !running}<p class="small e">✕ {t('np.mislukt', { tijd: full(st.failed.at), x: st.failed.error })}</p>{/if}

    {#each bad as s (s.key)}
      <p class="small w">{s.name}: {s.error || t('logrules.fout')}.
        {#if s.covered}{t('np.covered', { x: s.covered })}{:else if s.from}{t('np.from', { datum: short(s.from) })}{:else}{t('np.ontbreekt')}{/if}</p>
    {/each}
    {#if st.masked}
      <p class="small w">{t('np.masked', { x: (st.masked_kinds || []).join(', ') })}</p>
    {/if}
    {#each (st.problems || []).filter((p) => p.key === 'oud') as p (p.key)}<p class="small w">{t('np.verouderd', { x: p.text })}</p>{/each}

    {#if st.offsite?.enabled && st.offsite.error}
      <p class="small e">✕ {t('np.niet_in', { dir: st.offsite.dir, x: st.offsite.error })}</p>
    {:else if st.offsite?.enabled && st.offsite.at}
      <p class="small g">✓ {t('np.ook_in', { dir: st.offsite.dir, tijd: full(st.offsite.at) })}</p>
    {:else if !st.offsite?.enabled}
      <p class="small m">{t('np.alleen_dashboard')}
        <button class="mini" onclick={() => dash.open('health', { tab: 'homepage' })}>{t('np.instellen')}</button></p>
    {/if}

    {#if plan}<ProefPlan {plan} onclose={() => (plan = null)} />{/if}

    {#if needAuth}
      <p class="small">{t('np.bevestig')}
        <button class="mini" onclick={show}>{t('np.tonen')}</button></p>
    {/if}
    {#if html}
      <iframe class="paper" title={t('win.noodplan')} sandbox="allow-same-origin allow-modals allow-popups allow-popups-to-escape-sandbox"
              srcdoc={html} bind:this={frame} onload={fit}></iframe>
    {/if}
    <p class="hint">{t('np.geen_wachtwoorden')}</p>
  {/if}
</Modal>

<style>
  .row { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0 }
  .paper { display: block; width: 100%; min-height: 300px; border: 0; border-radius: 6px; background: #fff; margin-top: 8px }
  .small { font-size: 12px; margin: 3px 0 }
  .m { color: var(--muted) }
  .g { color: var(--ok) }
  .e { color: var(--err) }
  .w { color: var(--mid) }
</style>
