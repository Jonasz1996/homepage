<script>
  import { t } from './i18n.js'
  import { stijl, loadLoginstijl } from './huisstijl.svelte.js'
  import { api } from './api.js'
  import Card from './Card.svelte'
  import CopyCmd from './CopyCmd.svelte'

  let { auth, ondone } = $props()

  // "Kan niet inloggen?": een eigen scherm op de inlogpagina. De server geeft voor elke login een code (ook als het
  // account niet bestaat, zodat dit niets verraadt); de beheerder plakt die in homepage-beheer herstel.
  let kwijt = $state(false)
  let kwijtLogin = $state('')
  let verzoek = $state(null)

  let mode = $derived(
    auth.setup_required ? 'setup'
      : auth.user?.nieuw_wachtwoord ? 'nieuw'
      : auth.user && !auth.user.totp_enabled ? 'enroll'
      : kwijt ? 'kwijt'
      : 'login'
  )

  let username = $state('')
  let password = $state('')
  let password2 = $state('')
  // Na een fabrieksreset (Fabrieksreset.svelte) geeft de server de setup-code mee aan wie de reset deed.
  const RESET_KEY = 'hp-setup-code'
  const fromReset = (() => {
    try { return sessionStorage.getItem(RESET_KEY) || '' } catch { return '' /* privévenster */ }
  })()
  let token = $state(fromReset)
  let code = $state('')
  let needCode = $state(false)
  let busy = $state(false)
  let error = $state('')
  let enroll = $state(null)

  // Inloggen via Authentik: knop als het aan staat; een fout komt terug als ?login_error=...
  // Van buitenaf (voorkeur) is Authentik de gewone weg: het loginscherm stuurt je er meteen heen, en je eigen
  // wachtwoord met 2FA is de noodweg (backend/app/zonderlogin.py). Niet na een fout, niet na afmelden, niet met
  // ?lokaal, en niet twee keer binnen 2 minuten (zo blijft niemand rondgestuurd worden als Authentik hapert).
  let sso = $state({ enabled: false, label: 'Authentik', buiten: false, voorkeur: false, plat: false })
  let lokaal = $state(false)
  let naarSso = $state(false)
  const params = new URLSearchParams(location.search)
  const hadError = params.has('login_error')
  if (hadError) {
    error = params.get('login_error')
    history.replaceState(null, '', location.pathname)
  }
  const AUTO_KEY = 'hp-sso-auto'
  const AFGEMELD_KEY = 'hp-afgemeld'
  const store = {
    get: (k) => { try { return sessionStorage.getItem(k) } catch { return null /* privévenster */ } },
    set: (k, v) => { try { sessionStorage.setItem(k, v) } catch { /* */ } },
    del: (k) => { try { sessionStorage.removeItem(k) } catch { /* */ } },
  }
  function startSso() {
    store.del(AFGEMELD_KEY)
    store.set(AUTO_KEY, String(Date.now()))
  }
  // Forward-auth via NPM (backend/app/routers/forwardauth.py): kwam je via NPM met Authentik binnen, dan meldt dit je
  // meteen aan, zonder knop. Lukt het niet (bv. op het IP, zonder NPM), dan gewoon het loginscherm.
  async function forward() {
    try {
      await api('/auth/forward', { method: 'POST' })
      return true
    } catch { return false }
  }
  // Plugin Loginscherm: logo, naam en accentkleur (leeg als de plugin uit staat).
  loadLoginstijl()
  api('/auth/oidc').then(async (r) => {
    sso = r
    if (r.forward && mode === 'login' && !hadError && !params.has('lokaal') && !store.get(AFGEMELD_KEY)) {
      naarSso = true
      if (await forward()) { ondone(); return }
      naarSso = false
    }
    const recent = Date.now() - Number(store.get(AUTO_KEY) || 0) < 120_000
    if (r.voorkeur && mode === 'login' && !hadError && !params.has('lokaal') && !params.has('aanmelden')
        && !store.get(AFGEMELD_KEY) && !recent) {
      naarSso = true
      startSso()
      location.href = '/api/auth/oidc/start'
    }
  }).catch(() => {})
  // Het wachtwoordformulier: altijd; van buitenaf met Authentik aan achter één klik (SSO-principe: lokaal blijft werken).
  const toonForm = $derived(!sso.voorkeur || lokaal || needCode || params.has('lokaal'))

  async function run(fn) {
    busy = true
    error = ''
    try {
      await fn()
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  const setup = () => run(async () => {
    if (password !== password2) throw new Error(t('auth.niet_gelijk'))
    await api('/auth/setup', { method: 'POST', body: { token, username, password } })
    try { sessionStorage.removeItem(RESET_KEY) } catch { /* */ }
    ondone()
  })

  const login = () => run(async () => {
    const r = await api('/auth/login', {
      method: 'POST',
      body: { username, password, code: needCode ? code : null },
    })
    if (r.code_required) {
      needCode = true
      return
    }
    ondone()
  })

  const vraagCode = () => run(async () => {
    verzoek = await api('/auth/herstel', { method: 'POST', body: { login: kwijtLogin } })
  })

  function openKwijt() {
    kwijt = true
    kwijtLogin = kwijtLogin || username
    verzoek = null
    error = ''
  }

  function terugNaarLogin() {
    kwijt = false
    verzoek = null
    error = ''
  }

  const fmtTijd = (t) => new Date(t).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })

  const newPassword = () => run(async () => {
    if (password !== password2) throw new Error(t('auth.niet_gelijk'))
    await api('/auth/password/nieuw', { method: 'POST', body: { new: password } })
    password = password2 = ''
    ondone()
  })

  const enable = () => run(async () => {
    await api('/auth/totp/enable', { method: 'POST', body: { code } })
    ondone()
  })

  $effect(() => {
    if (mode === 'enroll' && !enroll) run(async () => (enroll = await api('/auth/totp/enroll')))
  })

  const titles = { setup: 'setup', nieuw: 'passwd', enroll: '2fa --enroll', kwijt: 'herstel', login: 'login' }
</script>

<main class="wrap">
  <Card title={titles[mode]} glow>
    <div class="body">
      {#if mode === 'setup'}
        <h1>{t('auth.eerste')}</h1>
        {#if fromReset}
          <p class="hint">
            {t('auth.na_reset')}
          </p>
        {:else}
          <p class="hint">
            {t('auth.setup_uitleg')} <code>/etc/homepage/setup-token</code>).
          </p>
        {/if}
        <form onsubmit={(e) => { e.preventDefault(); setup() }}>
          <label class="lbl" for="t">{t('auth.setup_code')}</label>
          <input id="t" bind:value={token} autocomplete="off" required />
          <label class="lbl" for="u">{t('auth.gebruiker')}</label>
          <input id="u" bind:value={username} autocomplete="username" required />
          <label class="lbl" for="p">{t('auth.ww_min')}</label>
          <input id="p" type="password" bind:value={password} autocomplete="new-password" minlength="12" required />
          <label class="lbl" for="p2">{t('auth.herhaal')}</label>
          <input id="p2" type="password" bind:value={password2} autocomplete="new-password" required />
          <p class="err">{error}</p>
          <button class="btn" disabled={busy}>{t('auth.aanmaken')}</button>
        </form>
      {:else if mode === 'nieuw'}
        <h1>{t('auth.nieuw_titel')}</h1>
        <p class="hint">
          {t('auth.nieuw_uitleg')}
        </p>
        <form onsubmit={(e) => { e.preventDefault(); newPassword() }}>
          <label class="lbl" for="np">{t('auth.nieuw_min')}</label>
          <input id="np" type="password" bind:value={password} autocomplete="new-password" minlength="12" required />
          <label class="lbl" for="np2">{t('auth.herhaal')}</label>
          <input id="np2" type="password" bind:value={password2} autocomplete="new-password" required />
          <p class="err">{error}</p>
          <button class="btn" disabled={busy}>{t('auth.opslaan_verder')}</button>
        </form>
      {:else if mode === 'kwijt'}
        <h1>{t('auth.herstel_titel')}</h1>
        {#if !verzoek}
          <p class="hint">
            {t('auth.herstel_uitleg')}
          </p>
          <form onsubmit={(e) => { e.preventDefault(); vraagCode() }}>
            <label class="lbl" for="hl">{t('auth.gebruiker_mail')}</label>
            <!-- svelte-ignore a11y_autofocus -->
            <input id="hl" bind:value={kwijtLogin} autocomplete="username" maxlength="254" autofocus required />
            <p class="err">{error}</p>
            <div class="row">
              <button class="btn" disabled={busy}>{t('auth.code_aanvragen')}</button>
              <button type="button" class="btn alt" onclick={terugNaarLogin}>{t('alg.terug')}</button>
            </div>
          </form>
        {:else}
          <p class="hint">
            {t('auth.genoteerd')}
          </p>
          <label class="lbl" for="hc">{t('auth.je_code')}</label>
          <pre id="hc" class="code">{verzoek.code}</pre>
          <p class="hint">
            {t('auth.vraag_beheerder')}
          </p>
          <CopyCmd cmd={verzoek.commando} />
          <p class="hint">
            {t('auth.tijdelijk', { tot: fmtTijd(verzoek.geldig_tot) })}
          </p>
          <div class="row">
            <button type="button" class="btn" onclick={terugNaarLogin}>{t('auth.naar_login')}</button>
          </div>
        {/if}
      {:else if mode === 'enroll'}
        <h1>{t('auth.2fa_titel')}</h1>
        <p class="hint">
          {t('auth.2fa_uitleg')}
        </p>
        {#if enroll}
          <div class="qr">{@html enroll.qr_svg}</div>
          <label class="lbl" for="s">{t('auth.sleutel')}</label>
          <pre id="s">{enroll.secret}</pre>
        {/if}
        <form onsubmit={(e) => { e.preventDefault(); enable() }}>
          <label class="lbl" for="c">{t('auth.code')}</label>
          <input id="c" bind:value={code} inputmode="numeric" autocomplete="one-time-code" maxlength="6" required />
          <p class="err">{error}</p>
          <button class="btn" disabled={busy}>{t('auth.activeren')}</button>
        </form>
      {:else}
        {#if stijl.logo}<img class="logo" src={stijl.logo} alt="" />{/if}
        <h1>{t('auth.inloggen')}</h1>
        <p class="hint">{stijl.titel || 'homepage'}<span class="cur"></span></p>
        {#if sso.plat && !needCode}
          <!-- Ronde 28 nr. 1: Authentik antwoordt niet, dus geen doorsturen; je eigen login werkt altijd. -->
          <p class="warn" role="status">{t('auth.sso_plat', { naam: sso.label })}</p>
        {/if}
        {#if sso.voorkeur && !needCode}
          {#if naarSso}
            <p class="hint">{t('auth.naar_sso', { naam: sso.label })}</p>
          {:else if !toonForm && error}
            <p class="err">{error}</p>
          {/if}
          <a class="btn sso" href="/api/auth/oidc/start" onclick={startSso}>{t('auth.met_sso', { naam: sso.label })}</a>
          {#if !toonForm}
            <a class="linkbtn" href="#lokaal" onclick={(e) => { e.preventDefault(); lokaal = true }}>
              {t('auth.lokaal')}
            </a>
          {:else}
            <div class="or"><span>{t('auth.of_lokaal')}</span></div>
          {/if}
        {/if}
        {#if toonForm}
        <form onsubmit={(e) => { e.preventDefault(); login() }}>
          {#if !needCode}
            <label class="lbl" for="u">{t('auth.gebruiker')}</label>
            <input id="u" bind:value={username} autocomplete="username" required />
            <label class="lbl" for="p">{t('auth.wachtwoord')}</label>
            <input id="p" type="password" bind:value={password} autocomplete="current-password" required />
          {:else}
            <label class="lbl" for="c">{t('auth.code_app')}</label>
            <!-- svelte-ignore a11y_autofocus -->
            <input id="c" bind:value={code} inputmode="numeric" autocomplete="one-time-code" maxlength="6" autofocus required />
          {/if}
          <p class="err">{error}</p>
          <div class="row">
            <button class="btn" disabled={busy}>{needCode ? t('alg.bevestigen') : t('auth.inloggen')}</button>
            {#if needCode}
              <button type="button" class="btn alt" onclick={() => { needCode = false; code = ''; error = '' }}>{t('alg.terug')}</button>
            {/if}
          </div>
        </form>
        {/if}
        {#if sso.enabled && !sso.voorkeur && !needCode}
          <div class="or"><span>{t('auth.of')}</span></div>
          <a class="btn alt sso" href="/api/auth/oidc/start">{t('auth.met_sso', { naam: sso.label })}</a>
        {/if}
        {#if auth.mfa_ok}
          <a class="linkbtn" href="/">{t('auth.zonder')}</a>
        {/if}
        {#if !needCode && toonForm}
          <a class="linkbtn" href="#herstel" onclick={(e) => { e.preventDefault(); openKwijt() }}>
            {t('auth.vergeten')}
          </a>
        {/if}
      {/if}
    </div>
  </Card>
</main>

<style>
  .logo { display: block; max-height: 64px; max-width: 220px; margin: 0 auto 10px; object-fit: contain }
  .wrap { max-width: 460px; margin: min(12vh, 120px) auto 40px; padding: 0 14px }
  .qr { display: flex; justify-content: center; margin: 6px 0 4px }
  .warn { color: var(--mid); font-size: 12.5px; margin: 6px 0 10px }
  .qr :global(svg) { width: 220px; height: 220px }
  form .btn { margin-top: 4px }
  .or { display: flex; align-items: center; gap: 10px; color: var(--dim); font-size: 11.5px; margin: 16px 0 10px }
  .or::before, .or::after { content: ''; flex: 1; height: 1px; background: var(--line) }
  .sso { display: block; text-align: center; text-decoration: none }
  .linkbtn { display: block; width: fit-content; margin: 14px auto 0; color: var(--dim); font-size: 12px;
             text-decoration: underline; cursor: pointer }
  .linkbtn:hover { color: var(--text-h) }
  .code { font-size: 20px; letter-spacing: 1px; text-align: center; color: var(--text-h); user-select: all }
</style>
