<script>
  import { t, dateLocale } from './i18n.js'
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { boom } from './fx.js'
  import { LATEST_NEWS as latestNews } from './changelog-nr.js'
  import { dash } from './dash.svelte.js'
  import { byId, resolve } from './windows.js'
  import AttentionStrip from './AttentionStrip.svelte'
  import WidgetRij from './WidgetRij.svelte'
  import WebZoek from './WebZoek.svelte'
  import Card from './Card.svelte'
  import OutsideDialog from './OutsideDialog.svelte'
  import PageView, { endDrag, newPage } from './PageView.svelte'
  import ReauthDialog from './ReauthDialog.svelte'
  import KlokWeer from './KlokWeer.svelte'
  import SearchPanel from './SearchPanel.svelte'
  import { addRecent, clearRecent, loadRecent, saveRecent } from './recent.js'
  import Sneltoetsen from './Sneltoetsen.svelte'
  import Topbar from './Topbar.svelte'
  import WindowHost from './WindowHost.svelte'
  import UpdateToast from './UpdateToast.svelte'
  import { loadWall } from './wall.js'
  import { loadThema } from './thema.js'
  import { loadHuisstijl } from './huisstijl.svelte.js'
  import { loadPlugins, plug } from './plugins.svelte.js'
  import { statusChanges } from './announce.js'

  // Het hoofdscherm. De onderdelen staan elk in een eigen bestand; de gedeelde toestand in dash.svelte.js en welke
  // vensters er zijn in windows.js.
  // zonder: zonder login binnen (geen 2FA-code nodig); sessie: er is ook een echte login op dit toestel.
  let { user, zonder = false, sessie = true, onlogout } = $props()
  // Meteen, vóór de onderdelen eronder starten: anders vraagt bv. de rij van Widgets iets wat een kijker niet mag.
  // svelte-ignore state_referenced_locally
  dash.viewer = user.role === 'kijker'

  // Welkomstscherm: ClusterForge in één stap koppelen. Het adres alvast raden uit dat van de homepage zelf
  // (homepage.voorbeeld.be → https://clusterforge.voorbeeld.be); op een IP blijft het leeg.
  const guessCf = () => {
    const h = location.hostname
    return /^[\d.]+$|^\[|^localhost$/.test(h) || !h.includes('.') ? '' : `https://clusterforge.${h.split('.').slice(1).join('.')}`
  }
  let cf = $state({ url: guessCf(), token: '', busy: false, error: '' })
  async function koppelCf() {
    cf.busy = true; cf.error = ''
    try {
      const r = await withReauth(() => api('/clusterforge/koppelen', { method: 'POST', body: { url: cf.url.trim(), token: cf.token.trim() } }))
      cf.token = ''
      await dash.loadLayout(); dash.refresh(['widgets'])
      if (!r.tiles) cf.error = 'Gekoppeld, maar ClusterForge publiceert nog geen diensten.'
    } catch (e) { cf.error = e.message } finally { cf.busy = false }
  }

  let query = $state('')
  // Ronde 30 nr. 4: de laatste vijf zoekopdrachten (deze browser), bij een leeg zoekveld met focus.
  let recent = $state(loadRecent())
  let zoekFocus = $state(false)
  function remember() {
    recent = addRecent(recent, query)
    saveRecent(recent)
  }
  let now = $state(new Date())
  let searchEl = $state()
  let search = $state()

  // Ronde 26 nr. 4: een tegel die down gaat of herstelt, hoort een schermlezer (aria-live hieronder).
  let spoken = $state('')
  let lastStatus = {}
  $effect(() => {
    const next = dash.status
    const names = Object.fromEntries(dash.services.map((s) => [s.id, s.name]))
    const text = statusChanges(lastStatus, next, names)
    lastStatus = next
    if (text) spoken = text
  })

  let summary = $derived.by(() => {
    const all = Object.values(dash.status)
    const active = all.filter((s) => !s.maintenance_until)
    return {
      // Een check die niets meer meldt (stale), staat grijs op de tegel: niet meetellen als up.
      up: active.filter((s) => s.status === 'up' && !s.stale).length,
      // Gepauzeerd (ook de tegels in het archief, weg in ClusterForge) telt niet als down.
      down: active.filter((s) => s.status === 'down' && !s.paused).length,
      maint: all.length - active.length,
      paused: active.filter((s) => s.paused).length,
    }
  })
  let greeting = $derived.by(() => {
    const h = now.getHours()
    return t(h < 6 ? 'dash.goedenacht' : h < 12 ? 'dash.goedemorgen' : h < 18 ? 'dash.goedemiddag' : 'dash.goedenavond')
  })
  const hm = (d) => d.toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })
  let clock = $derived(hm(now))
  let date = $derived.by(() => {
    const d = now.toLocaleDateString(dateLocale(), { weekday: 'long', day: 'numeric', month: 'long' })
    return d.charAt(0).toUpperCase() + d.slice(1)
  })
  // Hoe oud wat je ziet is: na twee gemiste verversingen oranje.
  let stale = $derived(!!dash.lastOk && now - dash.lastOk > 75000)

  // keep: met Logs uit het menu blijven periode en filters zoals je ze achterliet; van elders (zoekbalk, aandacht,
  // checklist, een melding) begint de logviewer opnieuw bij 24 uur.
  const openLogs = (host = null, q = '') => dash.open('logs', { host, q })

  async function logout() {
    boom()
    // Ook als de server niet antwoordt: lokaal uitloggen.
    let r = null
    try { r = await api('/auth/logout', { method: 'POST' }) } catch { /* sessie is dan toch weg of onbereikbaar */ }
    // Het loginscherm stuurt je van buitenaf meteen naar Authentik; na afmelden niet (dan logde je zo weer in).
    try { sessionStorage.setItem('hp-afgemeld', '1') } catch { /* privévenster */ }
    // Aangemeld via Authentik (OIDC of forward-auth): ook daar afmelden, anders ben je er zo weer in.
    const away = r?.authentik_logout
    setTimeout(() => (away ? location.assign(away) : onlogout()), dash.fx ? 600 : 0)
  }

  // --- Toetsenbord ----------------------------------------------------------

  // Ronde 9 nr. 7: ? toont de sneltoetsen.
  let keysOpen = $state(false)

  function keydown(e) {
    if (dash.viewer) return
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || !!document.activeElement?.isContentEditable
    // Een venster ligt over het dashboard: / is dan gewoon een teken (Ctrl+K blijft de weg naar een ander venster).
    const covered = !!dash.modal || dash.order.length > 0 || !!document.querySelector('.ov')
    if (covered && (e.key === '/' || e.key === '?')) return
    if (e.key === '?' && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault()
      keysOpen = true
      return
    }
    if ((e.key === 'k' && (e.ctrlKey || e.metaKey)) || (e.key === '/' && !typing)) {
      e.preventDefault()
      searchEl?.focus()
    } else if (e.key === 'Escape' && document.activeElement === searchEl) {
      query = ''
      searchEl.blur()
    }
  }
  function searchKey(e) {
    if (e.key === 'ArrowDown' && search) {
      // Ronde 26 nr. 6: ↓ naar de resultaten.
      e.preventDefault()
      search.focusFirst()
      return
    }
    if (e.key !== 'Enter') return
    // Zonder preventDefault drukt dezelfde Enter ook op de knop van een vraag die first() opent (een snelle actie).
    e.preventDefault()
    remember()
    search?.first()
  }

  // Snelkoppelingen van de app (manifest), pushberichten en de Android-app: /?open=history, updates, network, ...
  // Alleen vensters uit een menu (en Aandacht); een tegel of formulier opent zo niet.
  function openFromUrl() {
    const q = new URLSearchParams(location.search)
    // Terug van Authentik na het koppelen (⚿ → authentik), met de fout als het niet lukte. Komt een loginfout terug
    // terwijl je al ingelogd bent, dan was het ook een koppeling: zelfde venster.
    const ssoErr = q.get('oidc_error') || q.get('login_error') || ''
    const what = q.get('open') || (ssoErr ? 'security' : null)
    if (!what) return
    history.replaceState(null, '', location.pathname)
    if (what === 'melding') return openPushed(q.get('n'))
    // Snelkoppelingen in het app-icoon (J4): het belletje open, of het zoekveld met het toetsenbord erbij.
    if (what === 'meldingen' || what === 'notifications') return (dash.notifOpen = true)
    if (what === 'zoeken') return setTimeout(() => searchEl?.focus(), 50)
    if (what === 'security') {
      return dash.open('security', { tab: ssoErr || q.get('tab') === 'sso' ? 'sso' : undefined, error: ssoErr })
    }
    const r = resolve(what)
    if (r && (byId[r.id]?.menu || r.id === 'attention')) dash.open(r)
  }
  // Tik op een pushbericht (/?open=melding&n=<id>): hetzelfde openen als een klik in het meldingencentrum.
  async function openPushed(id) {
    if (!/^\d+$/.test(id || '')) return
    try {
      const n = await api(`/notifications/${id}`)
      if (!n.read) api(`/notifications/${id}/read`, { method: 'POST' }).catch(() => {})
      // Een service openen kan pas als de indeling er is.
      for (let i = 0; i < 50 && !dash.loaded; i++) await new Promise((r) => setTimeout(r, 100))
      dash.openNotification(n)
    } catch { /* al gewist */ }
  }

  // Na een update één keer tonen wat er nieuw is (per gebruiker onthouden op de server).
  async function checkNews() {
    try {
      const version = (dash.version = await api('/version'))
      const seen = Number(version.gezien) || 0
      if (seen >= latestNews) return
      if (!seen && version.nieuw_account) return markNews()
      const { CHANGELOG } = await import('./changelog.js')
      const fresh = CHANGELOG.filter((c) => c.nr > seen)
      // Testronde 13/12 nr. 7: meteen als gezien onthouden zodra het venster opengaat. Een ander venster erboven
      // (bv. Weergave → Taal) of herladen sloot het vroeger zonder "Gezien", en dan kwam het telkens terug.
      if (fresh.length && !dash.modal && dash.open('news', { entries: fresh, version })) markNews()
    } catch { /* oudere backend zonder /version: niets tonen */ }
  }
  function markNews() {
    const version = dash.version
    if (version && Number(version.gezien) < latestNews) {
      dash.version = { ...version, gezien: String(latestNews) }
      api('/version/seen', { method: 'POST', body: { id: String(latestNews) } }).catch(() => {})
    }
  }

  onMount(() => {
    dash.closeAll()
    dash.big = {}
    dash.order = []
    dash.editing = false
    dash.viewer = user.role === 'kijker'
    dash.problemsOnly = false
    if (!dash.viewer) openFromUrl()
    checkNews()
    loadWall()
    loadThema()
    loadHuisstijl()
    loadPlugins()
    const stop = dash.start()
    const t = setInterval(() => (now = new Date()), 15000)
    // Tik op een pushbericht terwijl het dashboard al open is: de service worker herlaadt niet meer (open terminals
    // en formulieren blijven), maar stuurt het adres hierheen.
    const sw = 'serviceWorker' in navigator ? navigator.serviceWorker : null
    const fromPush = (e) => {
      if (e.data?.type !== 'hp-open' || typeof e.data.url !== 'string') return
      const u = new URL(e.data.url, location.origin)
      if (u.origin !== location.origin) return
      history.replaceState(null, '', u.pathname + u.search)
      openFromUrl()
    }
    sw?.addEventListener('message', fromPush)
    sw?.startMessages?.()
    // Ronde 22 nr. 3: een tag in de details aanklikken zoekt erop (de vensters gaan dicht, de resultaten zijn hier).
    const zoek = (e) => {
      if (dash.viewer || typeof e.detail !== 'string') return
      dash.closeAll()
      query = e.detail
      setTimeout(() => searchEl?.focus(), 50)
    }
    window.addEventListener('hp-zoek', zoek)
    return () => { stop(); clearInterval(t); sw?.removeEventListener('message', fromPush); window.removeEventListener('hp-zoek', zoek) }
  })
</script>

<svelte:window onkeydown={keydown} />

<!-- Ronde 26 nr. 8: bij de eerste Tab zichtbaar; slaat de kopbalk (zoeken, klok, aandacht, tabbladen) over. -->
<a class="skip" href="#inhoud" onclick={(e) => { e.preventDefault(); document.getElementById('inhoud')?.focus() }}>{t('dash.naar_inhoud')}</a>
<main class="wrap" ondragend={endDrag}>
  <Card title="homepage" glow class="top">
    {#snippet right()}<Topbar {clock} uitloggen={!zonder || sessie} zonder={zonder && !sessie} onlogout={logout} />{/snippet}
    <div class="body head">
      <div class="hello">
        <h1>{greeting}, {user.username}</h1>
        <p class="hint">
          {date}
          {#if zonder && !dash.viewer}{' · '}<button class="zl" onclick={() => dash.open('security', { tab: 'outside' })}
            title={t('dash.zonder_login.title', { wat: t(sessie ? 'dash.wat.2fa' : 'dash.wat.login') })}>{t('dash.zonder_login')}</button>{/if}
          {#if summary.up + summary.down > 0}
            {' · '}<span class="ok">{t('dash.up', { n: summary.up })}</span>{#if summary.down}{' · '}<button class="down" onclick={() => (dash.problemsOnly = true)}
              title={t('dash.down.title')}>{t('dash.down', { n: summary.down })}</button>{/if}{#if summary.maint}{' · '}<span class="maint">{t('dash.onderhoud', { n: summary.maint })}</span>{/if}{#if summary.paused}{' · '}<span class="maint">{t('dash.gepauzeerd', { n: summary.paused })}</span>{/if}
          {/if}
          {#if dash.partOk.status || dash.lastOk}{' · '}<span class="upd" class:old={stale || dash.statusLost} title={t('dash.bijgewerkt.title')}>{t('dash.bijgewerkt', { tijd: hm(dash.partOk.status || dash.lastOk) })}</span>{/if}<span class="cur"></span>
        </p>
      </div>
      {#if !dash.viewer}<div class="zoek"><input
        class="search"
        type="search"
        placeholder={t('dash.zoeken.placeholder')}
        aria-label={t('dash.zoeken')}
        bind:value={query}
        bind:this={searchEl}
        onkeydown={searchKey}
        onfocus={() => (zoekFocus = true)}
        onblur={() => (zoekFocus = false)}
        autocomplete="off"
      />
      {#if zoekFocus && !query.trim() && recent.length}
        <!-- Zwevend onder het zoekveld: de tegels verschuiven niet als het verschijnt of verdwijnt.
             mousedown: anders verliest het zoekveld de focus en verdwijnt de rij vóór de klik. -->
        <div class="recent" role="group" aria-label="recente zoekopdrachten">
          <span class="lbl">{t('dash.recent')}</span>
          {#each recent as r (r)}<button class="mini" onmousedown={(e) => e.preventDefault()} onclick={() => (query = r)}>{r}</button>{/each}
          <button class="mini wis" title={t('dash.recent_wissen')} onmousedown={(e) => e.preventDefault()} onclick={() => (recent = clearRecent())}>{t('dash.wis')}</button>
        </div>
      {/if}</div>{#if plug.webzoek}<WebZoek />{/if}{/if}
    </div>
    {#if dash.statusLost && !dash.offline}
      <div class="offline" role="alert">
        <i></i>
        <span>{t('dash.status_kwijt', { n: dash.partFails.status })}{dash.partOk.status ? t('dash.status_kwijt.laatst', { tijd: hm(dash.partOk.status) }) : ''}. {t('dash.status_kwijt.hint')}</span>
        <button class="mini" onclick={() => dash.retry()}>{t('dash.opnieuw')}</button>
      </div>
    {/if}
    {#if dash.offline}
      <div class="offline" role="alert">
        <i></i>
        <span>{t('dash.offline', { tijd: hm(dash.offline) })}{dash.offlineWhy ? ` (${dash.offlineWhy})` : ''}.
          {dash.lastOk ? t('dash.offline.van', { tijd: hm(dash.lastOk) }) : t('dash.offline.niets')}</span>
        <button class="mini" onclick={() => dash.retry()}>{t('dash.opnieuw')}</button>
      </div>
    {/if}
    <KlokWeer />
    {#if !dash.viewer}<AttentionStrip /><WidgetRij />{/if}
    {#if !query.trim()}<PageView part="tabs" />{/if}
  </Card>

  <div id="inhoud" tabindex="-1" class="sr-only">Inhoud</div>
  {#if query.trim()}
    <SearchPanel bind:this={search} bind:query onlogs={openLogs} onpick={remember} />
  {:else if dash.loaded && dash.pages.length === 0 && !dash.layoutError && !dash.viewer}
    <Card title="welkom" class="empty">
      <div class="body">
        <h3>Nog leeg: zo begin je</h3>
        <p class="hint">Na de installatie of een fabrieksreset. Elke stap kan je overslaan en later doen via het menu.</p>
        <ol class="steps">
          <li><b>Haal alles uit ClusterForge</b>: elke dienst die ClusterForge kent wordt een tegel, en blijft vanzelf
            bijgewerkt. Eén sleutel: in ClusterForge Instellingen → Dashboard-API (homepage) → Token maken.
            <div class="cf">
              <input bind:value={cf.url} placeholder="http://<IP van ClusterForge>:8080" aria-label="Adres van ClusterForge" />
              <input bind:value={cf.token} type="password" placeholder="token cfa_…" aria-label="Token van ClusterForge" autocomplete="new-password" />
              <button class="btn" onclick={koppelCf} disabled={cf.busy || !cf.url.trim() || !cf.token.trim()}>{cf.busy ? 'Bezig…' : 'Ophalen'}</button>
            </div>
            {#if cf.error}<p class="e">{cf.error}</p>{/if}</li>
          <li><b>Andere tegels</b>: importeer je <code>services.yaml</code> van homepage.dev, een eigen export of een back-up van Uptime Kuma, of begin
            met een lege pagina.
            <div class="row"><button class="btn alt" onclick={() => dash.open('import')}>Importeren</button>
              <button class="btn alt" onclick={newPage}>Lege pagina</button></div></li>
          <li><b>API's</b>: had je een back-up van voor de reset? Dan komen al je API's met hun sleutels in één keer
            terug. Anders stel je ze één voor één in (Proxmox, PBS, NPM, Zabbix, ...).
            <div class="row"><button class="btn alt" onclick={() => dash.open('apis', { tab: 'herstel' })}>Uit back-up</button>
              <button class="btn alt" onclick={() => dash.open('apis')}>API-beheer</button></div></li>
          <li><b>Achtergrond</b>: een eigen foto, met of zonder de effecten erboven.
            <div class="row"><button class="btn alt" onclick={() => dash.open('weergave')}>Weergave</button></div></li>
          <li><b>De rest</b>: SSH-login, meldingen op je gsm, van buitenaf, back-ups. De checklist toont wat nog
            ontbreekt.
            <div class="row"><button class="btn alt" onclick={() => dash.open('instellingen')}>Wat nog ontbreekt</button>
              <button class="btn alt" onclick={() => dash.open('webpush')}>Meldingen op je gsm</button></div></li>
        </ol>
      </div>
    </Card>
  {:else}
    <PageView part="groups" />
  {/if}
  <div class="sr-only" role="status" aria-live="polite">{spoken}</div>
</main>

{#if keysOpen}<Sneltoetsen onclose={() => (keysOpen = false)} />{/if}

<PageView part="forms" />
<WindowHost onnews={markNews} />
<UpdateToast />
<OutsideDialog zonder={zonder && !sessie} onsettings={() => dash.open('security', { tab: 'outside' })} />
<ReauthDialog />

<style>
  /* Volle schermbreedte; op brede schermen komen er gewoon meer groepen naast elkaar. */
  .wrap { padding: min(4vh, 32px) clamp(14px, 2vw, 36px) 50px }
  /* De kopkaart boven de groepen houden: de menu's en de meldingen klappen eroverheen open
     (backdrop-filter maakt van elke kaart een eigen stapel). */
  .wrap > :global(.card:first-child) { z-index: 5 }
  .down { all: unset; cursor: pointer; color: var(--err); text-decoration: underline dotted; text-underline-offset: 3px }
  .down:hover, .down:focus-visible { color: #ffb0b0 }
  .zl { all: unset; cursor: pointer; color: var(--mid); text-decoration: underline dotted; text-underline-offset: 3px }
  .zl:hover, .zl:focus-visible { color: var(--text-h) }
  .maint { color: var(--mid) }
  .upd { color: var(--muted) }
  .upd.old { color: var(--mid) }
  .offline { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 0 24px 14px; padding: 8px 12px; border-radius: 9px;
             border: 1px solid rgba(229, 139, 139, .4); border-left: 3px solid var(--err); background: rgba(229, 139, 139, .08); font-size: 12.5px }
  .offline i { width: 7px; height: 7px; border-radius: 50%; background: var(--err); flex: none }
  .offline span { flex: 1; min-width: 200px }
  .head { display: flex; gap: 18px; align-items: flex-end; justify-content: space-between; flex-wrap: wrap; padding-bottom: 12px }
  .hello .hint { margin: 6px 0 0 }
  .search { max-width: 340px }
  .zoek { position: relative; width: 100%; max-width: 340px }
  .zoek .search { width: 100% }
  .recent { position: absolute; top: calc(100% + 4px); left: 0; right: 0; z-index: 20; display: flex; flex-wrap: wrap;
    gap: 6px; align-items: center; padding: 8px; border: 1px solid var(--line-2); border-radius: 8px;
    background: #101010; box-shadow: 0 8px 24px rgba(0, 0, 0, .5) }
  .recent .lbl { font-size: 11.5px; color: var(--dim) }
  .recent .wis { margin-left: auto; opacity: .7 }
  :global(.empty) { margin-top: 18px }
  .steps { margin: 6px 0 0; padding-left: 20px; display: grid; gap: 14px; font-size: 13.5px; line-height: 1.6 }
  .steps .row { margin-top: 6px }
  .cf { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; max-width: 760px }
  .cf input { flex: 1 1 220px; min-width: 0 }
  .e { color: var(--err); font-size: 12.5px; margin: 6px 0 0 }
  @media (max-width: 560px) {
    .head { padding: 18px 16px 12px }
    .offline { margin: 0 16px 12px }
    .search, .zoek { max-width: none }
  }
</style>
