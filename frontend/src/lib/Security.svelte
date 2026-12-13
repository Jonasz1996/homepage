<script>
  import ApiTokens from './ApiTokens.svelte'
  import ForwardAuth from './ForwardAuth.svelte'
  import GroepLogins from './GroepLogins.svelte'
  import { untrack } from 'svelte'
  import { api, withReauth } from './api.js'
  import { dash } from './dash.svelte.js'
  import { plug } from './plugins.svelte.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import Tabs from './Tabs.svelte'

  // Beveiliging: waar je ingelogd bent, wat er gebeurd is (auditlog), je wachtwoord en wat er van buitenaf mag.

  let { onclose, tab: initialTab = null, error: oidcError = '' } = $props()

  let tab = $state(untrack(() => initialTab) || 'sessions')
  const TABS = [
    { key: 'sessions', label: 'sessies' },
    { key: 'audit', label: 'auditlog' },
    { key: 'password', label: 'wachtwoord' },
    { key: 'sso', label: 'authentik' },
    { key: 'outside', label: 'van buitenaf' },
    { key: 'users', label: 'gebruikers' },
    { key: 'tokens', label: 'API-tokens' },
  ]
  let sessions = $state([])
  let audit = $state([])
  let more = $state(false)
  let filter = $state('')
  // Ronde 30 nr. 1: ook op IP (begin) en gebruiker.
  let ipFilter = $state('')
  let wieFilter = $state('')
  // Ronde 31 nr. 6: van en tot (dagen, allebei inbegrepen).
  // Ronde 32 nr. 2: de kolom node alleen als er meer dan één node in het log staat (een cluster).
  const auditNodes = $derived(new Set(audit.map((a) => a.node).filter(Boolean)).size > 1)
  let vanFilter = $state('')
  let totFilter = $state('')
  const auditCsv = $derived('/api/auth/audit.csv?' + new URLSearchParams(Object.entries({ action: filter, ip: ipFilter.trim(), wie: wieFilter.trim(), van: vanFilter, tot: totFilter }).filter(([, v]) => v)))
  let error = $state('')
  let pw = $state({ current: '', new: '', again: '' })
  let pwMsg = $state('')
  let sso = $state(null)
  let ssoSecret = $state('')
  // Groep bij Authentik = account hier, één per regel (zoals bij forward-auth).
  let ssoGroups = $state('')
  const groupsText = (m) => Object.entries(m || {}).map(([a, b]) => `${a}=${b}`).join('\n')
  const groupsMap = (t) => Object.fromEntries(t.split('\n').map((l) => l.split('=')).filter((p) => p.length === 2 && p[0].trim() && p[1].trim()).map(([a, b]) => [a.trim(), b.trim()]))
  let ssoMsg = $state('')
  // Fout van een koppeling: komt terug van Authentik via de adresbalk (?oidc_error=...).
  let ssoErr = $state(untrack(() => oidcError) || '')
  // Staat het opgeslagen aan (niet: is het vinkje net aangezet)? Pas dan kan je koppelen.
  let ssoOn = $state(false)
  // Authentik stuurt terug naar dit adres; het state-cookie staat alleen op het adres waar je nu bent.
  // Hoe een sessie aanmeldde (ronde 1 nr. 6): een vreemde sessie valt zo op.
  const METHOD = { wachtwoord: 'met wachtwoord', authentik: 'via Authentik', forward: 'via forward-auth (NPM)' }
  const ssoHost = $derived.by(() => { try { return new URL(sso?.redirect_uri).host } catch { return '' } })

  async function loadSessions() {
    try { sessions = await api('/auth/sessions'); error = '' } catch (e) { error = e.message }
  }
  let keep = $state(null)
  let keepDays = $state(365)
  let keepMsg = $state('')
  async function loadKeep() {
    try { keep = await api('/auth/audit/bewaren'); keepDays = keep.dagen } catch { keep = null }
  }
  async function saveKeep(e) {
    e.preventDefault()
    keepMsg = ''
    try {
      keep = await withReauth(() => api('/auth/audit/bewaren', { method: 'PUT', body: { dagen: Number(keepDays) } }))
      keepDays = keep.dagen
      keepMsg = 'bewaard'
    } catch (err) { keepMsg = err.message }
  }

  async function loadAudit(append = false) {
    const p = new URLSearchParams({ limit: 100 })
    if (filter) p.set('action', filter)
    if (ipFilter.trim()) p.set('ip', ipFilter.trim())
    if (wieFilter.trim()) p.set('wie', wieFilter.trim())
    if (vanFilter) p.set('van', vanFilter)
    if (totFilter) p.set('tot', totFilter)
    if (append && audit.length) p.set('before_id', audit[audit.length - 1].id)
    try {
      const r = await api('/auth/audit?' + p)
      audit = append ? [...audit, ...r.items] : r.items
      more = r.more
      error = ''
    } catch (e) {
      error = e.message
    }
  }

  $effect(() => {
    if (tab === 'sessions') loadSessions()
    else if (tab === 'audit') { filter; ipFilter; wieFilter; vanFilter; totFilter; loadAudit(); untrack(loadKeep) }
    else if (tab === 'sso') loadSso()
    else if (tab === 'outside') loadOutside()
    else if (tab === 'users') loadUsers()
  })

  // Alleen-lezen accounts (huisgenoten): zien de tegels en hun status, niets anders.
  let users = $state([])
  let tempHours = $state(72)
  let newUser = $state('')
  let made = $state(null) // { username, password }: één keer tonen
  async function loadUsers() {
    try {
      const r = await api('/users')
      users = r.users
      tempHours = r.temp_hours
      error = ''
    } catch (e) { error = e.message }
  }
  async function addViewer(e) {
    e.preventDefault()
    try {
      const r = await withReauth(() => api('/users', { method: 'POST', body: { username: newUser.trim() } }))
      made = { username: r.username, password: r.password }
      newUser = ''
      await loadUsers()
    } catch (err) { error = err.message }
  }
  async function resetViewer(u) {
    if (!(await ask(`${u.username} een nieuw tijdelijk wachtwoord geven? 2FA en alle sessies van dat account vervallen.`, { ok: 'Opnieuw instellen', danger: true }))) return
    try {
      const r = await withReauth(() => api(`/users/${u.id}/reset`, { method: 'POST' }))
      made = { username: r.username, password: r.password }
      await loadUsers()
    } catch (err) { error = err.message }
  }
  async function deleteViewer(u) {
    if (!(await ask(`Het account ${u.username} verwijderen?`, { ok: 'Verwijderen', danger: true }))) return
    try {
      await withReauth(() => api(`/users/${u.id}`, { method: 'DELETE' }))
      if (made?.username === u.username) made = null
      await loadUsers()
    } catch (err) { error = err.message }
  }

  // Ronde 7 nr. 3: welke pagina's een kijker ziet. Leeg = alle.
  let pagesFor = $state(null) // id van de kijker waarvan het lijstje open staat
  let pagesSel = $state([])
  function editPages(u) {
    pagesFor = pagesFor === u.id ? null : u.id
    pagesSel = [...(u.paginas || [])]
  }
  async function savePages(u) {
    try {
      await withReauth(() => api(`/users/${u.id}/paginas`, { method: 'PUT', body: { paginas: pagesSel } }))
      pagesFor = null
      await loadUsers()
    } catch (err) { error = err.message }
  }
  // Plugin Tegels per groep: welke tags een kijker ziet (en zo elke Authentik-groep die op dat account uitkomt). Leeg = alle.
  let tagsFor = $state(null)
  let tagsSel = $state([])
  let allTags = $derived([...new Set((dash.services || []).flatMap((s) => (s.tags || []).map((t) => String(t).toLowerCase())))].sort())
  function editTags(u) {
    tagsFor = tagsFor === u.id ? null : u.id
    tagsSel = [...(u.tags || [])]
  }
  async function saveTags(u) {
    try {
      await withReauth(() => api(`/users/${u.id}/tags`, { method: 'PUT', body: { tags: tagsSel } }))
      tagsFor = null
      await loadUsers()
    } catch (err) { error = err.message }
  }
  const pageNames = (ids) => (ids?.length ? dash.pages.filter((p) => ids.includes(p.id)).map((p) => p.name).join(', ') || '(weg)' : 'alle')

  // Van buitenaf: per functie uit, één uur aan of altijd aan; en wat als thuis telt.
  let out = $state(null)
  let nets = $state('')
  let outMsg = $state('')
  async function loadOutside() {
    try { out = await api('/outside'); nets = out.networks.join('\n'); error = '' } catch (e) { error = e.message }
  }
  async function setMode(f, mode) {
    outMsg = ''
    try {
      const r = await withReauth(() => api(`/outside/features/${f.key}`, { method: 'PUT', body: { mode } }))
      out = { ...out, features: r.features }
      error = ''
    } catch (e) { error = e.message }
  }
  async function saveHome(e) {
    e.preventDefault()
    outMsg = ''
    try {
      const r = await withReauth(() => api('/outside/settings', { method: 'PUT',
        body: { home_ip: out.home_ip, networks: nets.split(/[\s,]+/).filter(Boolean) } }))
      out = { ...out, ...r }
      nets = r.networks.join('\n')
      outMsg = 'Opgeslagen.'
      error = ''
    } catch (err) { error = err.message }
  }
  // Aanmelden (zonder login, zie backend/app/zonderlogin.py): uit = altijd login met 2FA.
  const LOGIN = [
    { mode: 'uit', label: 'altijd met 2FA', help: 'Overal aanmelden, ook thuis: via Authentik als dat aan staat (of meteen via forward-auth in NPM), anders je wachtwoord en 2FA-code.' },
    { mode: 'thuis', label: 'thuis zonder', help: 'Thuis geen login en geen 2FA-code; van buitenaf wel: via Authentik als dat aan staat (het loginscherm stuurt je er meteen heen), met je eigen wachtwoord en 2FA als noodweg. Dit is de standaard.' },
    { mode: 'overal', label: 'overal zonder', help: 'Geen login of 2FA-code, ook niet van buitenaf. Wie het adres kent, kan alles zien en de gewone instellingen wijzigen; zonder echte login blijven van buitenaf dicht: terminal, updates, acties, downloads, Authentik, je wachtwoord en wat als thuis telt. Met een echte login vragen die van buitenaf nog een verse 2FA-code. Zet Authentik ervoor.' },
  ]
  // Hoe los: van buitenaf mag de stand alleen strenger (backend: zonderlogin.LOOSE).
  const LOOSE = { uit: 0, thuis: 1, overal: 2 }
  // Van buitenaf zonder echte login: dan gaan de functies hieronder niet aan.
  const bare = $derived(!!out?.outside && out?.aanmelden?.mode === 'overal' && !out?.aanmelden?.sessie)
  async function setLogin(mode) {
    outMsg = ''
    // Vraagt dit bezoek daarna een login (altijd met 2FA, of thuis zonder terwijl je buiten bent)?
    const login = mode === 'uit' || (mode === 'thuis' && out.outside)
    if (login && !out.aanmelden.sessie
        && !(await ask('Aanmelden weer aanzetten? Je meldt je daarna meteen aan met je wachtwoord en 2FA-code.', { ok: 'Aanzetten' }))) return
    try {
      const r = await withReauth(() => api('/outside/aanmelden', { method: 'PUT', body: { mode } }))
      out = { ...out, aanmelden: r }
      error = ''
      if (!r.nu && !r.sessie) window.dispatchEvent(new Event('hp:unauth'))
    } catch (e) { error = e.message }
  }
  const until = (ts) => new Date(ts).toLocaleTimeString('nl-BE', { hour: '2-digit', minute: '2-digit' })
  const ACCESS = { 'cloudflare-access': 'Cloudflare Access', authentik: 'Authentik' }

  async function revoke(s) {
    try {
      await withReauth(() => api(`/auth/sessions/${s.id}`, { method: 'DELETE' }))
      await loadSessions()
    } catch (e) { error = e.message }
  }
  async function revokeOthers() {
    if (!(await ask('Alle andere apparaten afmelden?', { ok: 'Afmelden', danger: true }))) return
    try {
      await withReauth(() => api('/auth/sessions/revoke-others', { method: 'POST' }))
      await loadSessions()
    } catch (e) { error = e.message }
  }
  async function loadSso() {
    try { sso = await api('/auth/oidc/settings'); ssoOn = sso.enabled; ssoSecret = ''; ssoGroups = groupsText(sso.groups); error = '' } catch (e) { error = e.message }
  }
  async function saveSso(e) {
    e.preventDefault()
    ssoMsg = ''
    const body = { ...sso, client_secret: ssoSecret ? ssoSecret : null, groups: groupsMap(ssoGroups) }
    for (const k of ['has_secret', 'redirect_uri', 'linked', 'link_stale', 'linked_name', 'linked_issuer', 'secret_check']) delete body[k]
    try {
      sso = await withReauth(() => api('/auth/oidc/settings', { method: 'PUT', body }))
      ssoOn = sso.enabled
      ssoSecret = ''
      ssoGroups = groupsText(sso.groups)
      ssoMsg = sso.enabled ? 'Opgeslagen. Op het loginscherm staat nu een knop.' : 'Opgeslagen (staat uit).'
      error = ''
    } catch (err) { error = err.message }
  }
  // Authentik nu controleren: discovery, sleutels en afmeldadres (ronde 3 nr. 7).
  let ssoTest = $state(null)
  const SECRET_TXT = { ok: 'Authentik aanvaardt het.', fout: 'Authentik weigert het.', niet_te_lezen: 'niet te lezen op deze node.',
    geen: 'geen ingesteld (public client).', onbekend: 'onduidelijk antwoord van Authentik, probeer in te loggen.' }
  const NODE_TXT = { ok: 'leesbaar', fout: 'NIET leesbaar', geen: 'geen' }
  let ssoTesting = $state(false)
  async function testSso() {
    ssoTesting = true
    ssoTest = null
    try { ssoTest = await api('/auth/oidc/test', { method: 'POST' }) } catch (e) { ssoTest = { ok: false, error: e.message } }
    ssoTesting = false
  }
  // Koppelen: een login bij Authentik die terugkomt in dit venster en het account bewaart (vraagt een verse 2FA).
  let ssoNeedLogin = $state(false)
  async function linkSso() {
    ssoNeedLogin = false
    ssoErr = ''
    ssoMsg = ''
    try {
      const r = await withReauth(() => api('/auth/oidc/link', { method: 'POST' }))
      location.href = r.url
    } catch (e) {
      ssoErr = e.message
      // Thuis zonder login is er geen echte sessie om het account aan te koppelen: eerst lokaal aanmelden.
      ssoNeedLogin = e.status === 409
    }
  }
  async function unlinkSso() {
    if (!(await ask('Authentik-account ontkoppelen? Inloggen via Authentik werkt dan niet meer tot je opnieuw koppelt.', { ok: 'Ontkoppelen', danger: true }))) return
    ssoErr = ''
    ssoMsg = ''
    try {
      const r = await withReauth(() => api('/auth/oidc/link', { method: 'DELETE' }))
      sso = { ...sso, linked: r.linked, linked_name: r.linked_name, linked_issuer: r.linked_issuer, link_stale: r.link_stale }
      ssoMsg = 'Ontkoppeld.'
    } catch (e) { ssoErr = e.message }
  }
  async function changePw(e) {
    e.preventDefault()
    pwMsg = ''
    if (pw.new !== pw.again) { error = 'De nieuwe wachtwoorden zijn niet gelijk'; return }
    try {
      await withReauth(() => api('/auth/password', { method: 'POST', body: { current: pw.current, new: pw.new } }))
      pw = { current: '', new: '', again: '' }
      pwMsg = 'Wachtwoord gewijzigd. Andere apparaten zijn afgemeld.'
      error = ''
    } catch (err) { error = err.message }
  }

  const when = (ts) => new Date(ts).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' })
  function ago(ts) {
    const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000)
    if (m < 6) return 'nu actief'
    if (m < 60) return `${m} min geleden`
    if (m < 48 * 60) return `${Math.floor(m / 60)} u geleden`
    return `${Math.floor(m / 1440)} dagen geleden`
  }
  // Vlag-emoji uit een landcode (BE → 🇧🇪).
  const flag = (cc) => (cc ? String.fromCodePoint(...[...cc].map((c) => 0x1f1a5 + c.charCodeAt(0))) : '')
  function device(ua) {
    if (!ua) return 'onbekend apparaat'
    const os = /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iOS' : /Windows/.test(ua) ? 'Windows'
      : /Mac OS/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : ''
    const br = /wv\)/.test(ua) ? 'app' : /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox'
      : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : ''
    return [br, os].filter(Boolean).join(' op ') || ua.slice(0, 60)
  }

  const LABELS = {
    api_token_aangemaakt: 'API-token gemaakt', api_token_ingetrokken: 'API-token ingetrokken',
    api_token_nieuw_ip: 'API-token vanaf nieuw IP', api_token_vernieuwd: 'API-token vernieuwd', export_auditlog: 'auditlog gedownload', node_vergeten: 'node vergeten', audit_bewaren: 'bewaartermijn auditlog',
    login: 'ingelogd', login_failed: 'login mislukt', login_failed_totp: 'login mislukt (2FA)', logout: 'uitgelogd',
    setup: 'account aangemaakt', totp_enabled: '2FA ingeschakeld', reauth_failed: 'bevestiging mislukt',
    password_changed: 'wachtwoord gewijzigd', session_revoked: 'sessie afgemeld', sessions_revoked: 'andere sessies afgemeld',
    integration_action: 'actie', integration_action_failed: 'actie mislukt', service_deleted: 'service verwijderd',
    service_secrets_changed: 'geheimen gewijzigd', import: 'import', export: 'export', npm_import: 'NPM-import',
    ssh_defaults_changed: 'standaard SSH-login gewijzigd', ssh_hosts_imported: 'SSH-hosts uit Proxmox', ssh_snippets_changed: 'snippets gewijzigd',
    cron_monitor: 'cronjob bewaken aan/uit', cron_run: 'cronjob zelf gestart', cron_job_changed: 'cronjob aangepast',
    health_settings: 'gezondheid: instellingen', offsite_key_set: 'wachtzin voor back-upsleutel ingesteld', snapshot_delete: 'snapshot verwijderd',
    updates_install: 'updates geïnstalleerd', updates_rollback: 'updates teruggedraaid', updates_settings: 'nachtelijke updates ingesteld',
    heal_rule_added: 'zelfherstel-regel toegevoegd', heal_rule_changed: 'zelfherstel-regel gewijzigd', heal_rule_deleted: 'zelfherstel-regel verwijderd', heal_rule_tested: 'zelfherstel getest', heal_rule_proef: 'zelfherstel: proef bekeken',
    webhook_added: 'webhook toegevoegd', webhook_changed: 'webhook gewijzigd', webhook_rotated: 'nieuw webhook-adres', webhook_deleted: 'webhook verwijderd',
    maintenance_planned: 'onderhoud gepland', maintenance_unplanned: 'gepland onderhoud verwijderd', incident_note: 'incidentnotitie', restoretest_settings: 'hersteltest ingesteld', restoretest_run: 'hersteltest gestart',
    api_created: 'API toegevoegd', api_target_changed: 'adres van API gewijzigd', api_secrets_changed: 'sleutels van API gewijzigd', api_deleted: 'API verwijderd', api_bulk: "API's voor tegels ingesteld", api_adopt: 'tegels naar API-beheer verhuisd',
    service_target_changed: 'adres van service met geheimen gewijzigd',
    config_download: 'oude configuratie gedownload', diagnose_download: 'diagnose gedownload',
    noodplan_view: 'noodplan bekeken of gedownload', noodplan_run: 'noodplan bijgewerkt',
    pbs_sync_create: 'PBS-sync ingesteld via SSH', pbs_sync_proef: 'PBS-sync: proef via SSH (alleen lezen)', config_settings: 'configuratie-opvolging ingesteld', device_changed: 'apparaat aangepast', device_scan: 'poortscan gestart',
    ssh_open: 'terminal geopend', ssh_close: 'terminal gesloten', ssh_key_added: 'SSH-sleutel toegevoegd',
    sftp_open: 'bestanden geopend', sftp_read: 'bestand bekeken', sftp_edit: 'bestand bewerkt', sftp_download: 'bestanden gedownload',
    sftp_upload: 'bestand geüpload', sftp_mkdir: 'map gemaakt', sftp_rename: 'bestand hernoemd of verplaatst',
    sftp_delete: 'bestanden verwijderd', sftp_chmod: 'rechten gewijzigd',
    ssh_key_deleted: 'SSH-sleutel verwijderd', ssh_host_added: 'SSH-host toegevoegd', ssh_host_changed: 'SSH-host gewijzigd',
    ssh_host_deleted: 'SSH-host verwijderd', ssh_hostkey_accepted: 'hostsleutel aanvaard',
    ssh_hostkey_mismatch: 'hostsleutel klopt niet!', ssh_hostkey_forgotten: 'hostsleutel vergeten',
    syslog_rollout: 'rsyslog uitgerold', login_failed_oidc: 'login via Authentik mislukt', oidc_settings_changed: 'Authentik-instellingen gewijzigd', maintenance: 'onderhoud', revision_restored: 'versie teruggezet',
    page_deleted: 'pagina verwijderd', group_deleted: 'groep verwijderd', log_rule_added: 'logregel toegevoegd',
    log_rule_changed: 'logregel gewijzigd', log_rule_deleted: 'logregel verwijderd', wol: 'Wake-on-LAN',
    outside_mode: 'van buitenaf aan/uit', aanmelden: 'aanmelden aan/uit', outside_settings: 'thuisnetwerken gewijzigd', ssh_pin: 'SSH-sleutel vastgezet',
    ssh_unpin: 'SSH-sleutel losgemaakt', secret_key_saved: 'kopie van secret.key bevestigd',
    oidc_linked: 'Authentik-account gekoppeld', forward_auth_settings: 'forward-auth gewijzigd', oidc_unlinked: 'Authentik-account ontkoppeld', oidc_link_failed: 'Authentik koppelen mislukt',
    password_change_failed: 'wachtwoord wijzigen mislukt', attention_ignored: 'beveiligingspunt genegeerd', check_silenced: 'check stilgelegd',
    device_forgotten: 'apparaat vergeten', check_paused: 'check gepauzeerd', check_resumed: 'check hervat',
    npm_routes: 'NPM rechtstreeks aan/uit',
    nieuwe_service_proef: 'nieuwe service: proef bekeken', nieuwe_service_maken: 'nieuwe service gemaakt',
    nieuwe_service_opruimen: 'service opgeruimd', nieuwe_service_ongedaan: 'nieuwe service ongedaan gemaakt',
    nieuwe_service_echt: 'nieuwe service: echt uitvoeren aan/uit',
    exposure_intended: 'bewust gemarkeerd (publiek)', exposure_intended_removed: 'niet meer bewust (publiek)',
    push_created: 'push-monitor aangemaakt', push_rotated: 'push-adres vernieuwd', push_changed: 'push-monitor gewijzigd',
    webpush_added: 'gsm-meldingen aangezet', webpush_changed: 'gsm-meldingen gewijzigd', webpush_removed: 'gsm-meldingen uitgezet',
    webpush_renewed: 'gsm-abonnement vernieuwd',
    buitencheck_settings: 'check van buitenaf: instellingen', buitencheck_off: 'check van buitenaf: uitgezet',
    buitencheck_url: 'check van buitenaf: Worker-adres gewijzigd', buitencheck_tiles: 'check van buitenaf: tegels gewijzigd',
    buitencheck_tiles_removed: 'check van buitenaf: tegels weggehaald', buitencheck_token_next: 'check van buitenaf: nieuw geheim klaargezet',
    buitencheck_token_next_cancelled: 'check van buitenaf: nieuw geheim geannuleerd', buitencheck_token_in_gebruik: 'check van buitenaf: nieuw geheim in gebruik',
    buitencheck_deploy_proef: 'check van buitenaf: proef bekeken', buitencheck_deployed: 'check van buitenaf: in Cloudflare gezet',
    kijker_aangemaakt: 'alleen-lezen account gemaakt', kijker_reset: 'alleen-lezen account: nieuw wachtwoord', kijker_verwijderd: 'alleen-lezen account verwijderd', kijker_paginas: "pagina's van een alleen-lezen account", kijker_tags: 'tags van een alleen-lezen account',
    runbook_created: 'runbook gemaakt', runbook_changed: 'runbook gewijzigd', runbook_deleted: 'runbook verwijderd', runbook_run: 'runbook uitgevoerd', runbook_stop: 'runbook gestopt',
    buitencheck_deploy_failed: 'check van buitenaf: zetten mislukt', buitencheck_workers_token_removed: 'check van buitenaf: Workers-token weggehaald',
  }
  const BAD = /failed|mismatch|revoked|deleted/
  const detail = (d) => Object.entries(d || {}).map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join('  ')
</script>

<Modal title="cat /var/log/auth.log" {onclose} wide>
  <Tabs items={TABS} bind:value={tab} />
  <p class="err">{error}</p>

  {#if tab === 'sessions'}
    {#each sessions as s (s.id)}
      <div class="sess" class:me={s.current}>
        <div class="who">
          <b>{flag(s.country)} {device(s.user_agent)}</b>
          <small>{s.ip || '?'}{s.country ? ` · ${s.country}` : ''} · ingelogd {when(s.created_at)}{s.method ? ` · ${METHOD[s.method] || s.method}` : ''}{s.via_group ? `, groep ${s.via_group}` : ''}</small>
        </div>
        <span class="seen" class:live={s.current}>{s.current ? 'dit apparaat' : ago(s.last_seen_at)}</span>
        {#if !s.current}<button class="mini x" onclick={() => revoke(s)}>afmelden</button>{/if}
      </div>
    {/each}
    {#if sessions.length > 1}
      <div class="row foot"><button class="btn alt" onclick={revokeOthers}>Alle andere apparaten afmelden</button></div>
    {/if}
    <p class="hint">Land komt van Cloudflare. Een onbekend apparaat? Meld het af en wijzig je wachtwoord.</p>
  {:else if tab === 'audit'}
    <div class="row">
      <select bind:value={filter} aria-label="Soort">
        <option value="">alles</option>
        <option value="login">logins</option>
        <option value="login_failed">mislukte logins</option>
        <option value="integration_action">acties</option>
        <option value="export">exports</option>
        <option value="ssh">terminal en sleutels</option>
        <option value="session">sessies</option>
        <option value="api_token">API-tokens</option>
      </select>
      <!-- data-nodirty: filters, niets om te bewaren. -->
      <input data-nodirty class="flt" placeholder="IP, bv. 192.168.0." aria-label="Filter op IP" bind:value={ipFilter} />
      <input data-nodirty class="flt" placeholder="gebruiker" aria-label="Filter op gebruiker" bind:value={wieFilter} />
      <input data-nodirty class="flt dt" type="date" aria-label="Vanaf datum" title="van (inbegrepen)" bind:value={vanFilter} max={totFilter || undefined} />
      <input data-nodirty class="flt dt" type="date" aria-label="Tot en met datum" title="tot en met" bind:value={totFilter} min={vanFilter || undefined} />
      <!-- Ronde 30 nr. 2: hetzelfde, als CSV (hoogstens 10 000 regels). -->
      <a class="mini" href={auditCsv} download>CSV</a>
    </div>
    <table class="tbl">
      <thead><tr><th>tijd</th><th>wie</th><th>wat</th><th>ip</th><th>details</th>{#if auditNodes}<th>node</th>{/if}</tr></thead>
      <tbody>
        {#each audit as a (a.id)}
          <tr>
            <td class="nw">{when(a.ts)}</td>
            <!-- Ronde 30 nr. 7: klik om op die naam of dat IP te filteren. -->
            <td class="nw m">{#if a.user}<button class="linkish" title="Alleen {a.user}" onclick={() => (wieFilter = a.user)}>{a.user}</button>{/if}</td>
            <td class:bad={BAD.test(a.action)}>{LABELS[a.action] || a.action}</td>
            <td class="nw m">{#if a.ip}<button class="linkish" title="Alleen {a.ip}" onclick={() => (ipFilter = a.ip)}>{a.ip}</button>{/if}</td>
            <td class="m">{detail(a.detail)}</td>
            {#if auditNodes}<td class="nw m">{a.node || ''}</td>{/if}
          </tr>
        {:else}
          <tr><td colspan={auditNodes ? 6 : 5} class="m">Niets gevonden.</td></tr>
        {/each}
      </tbody>
    </table>
    {#if more}<button class="mini more" onclick={() => loadAudit(true)}>meer laden</button>{/if}
    {#if keep}
      <!-- Ronde 32 nr. 5: hoe lang het auditlog bewaard blijft. -->
      <form class="keep" onsubmit={saveKeep} data-nodirty>
        <label for="au-keep" class="hint">Bewaren:</label>
        <input id="au-keep" type="number" min={keep.min} max={keep.max} bind:value={keepDays} aria-label="Auditlog bewaren, in dagen" />
        <span class="hint">dagen (oudere regels wist de worker)</span>
        <button class="mini" disabled={keepDays === keep.dagen}>opslaan</button>
        {#if keepMsg}<span class="hint">{keepMsg}</span>{/if}
      </form>
    {/if}
  {:else if tab === 'sso'}
    {#if sso}
      {#if ssoOn || sso.linked || sso.link_stale}
        <div class="link" class:on={sso.linked}>
          {#if sso.linked}
            <span title={sso.linked_issuer}>Gekoppeld aan Authentik-gebruiker <b>{sso.linked_name || '(zonder naam)'}</b>.</span>
            <button class="mini" onclick={linkSso} disabled={!ssoOn}>opnieuw koppelen</button>
            <button class="mini x" onclick={unlinkSso}>ontkoppelen</button>
          {:else if sso.link_stale}
            <span title={sso.linked_issuer}>Gekoppeld bij een andere issuer dan die van nu: inloggen via Authentik werkt pas als je opnieuw koppelt.</span>
            <button class="btn" onclick={linkSso} disabled={!ssoOn}>Opnieuw koppelen</button>
            <button class="mini x" onclick={unlinkSso}>ontkoppelen</button>
          {:else}
            <span>Nog niet gekoppeld: inloggen via Authentik werkt pas na koppelen.</span>
            <button class="btn" onclick={linkSso}>Koppel Authentik-account</button>
          {/if}
          {#if ssoOn && ssoHost && ssoHost !== location.host}
            <small>Koppelen lukt alleen als je het dashboard via {ssoHost} open hebt: daar stuurt Authentik je naartoe terug.</small>
          {/if}
        </div>
      {/if}
      {#if ssoErr}<p class="err">{ssoErr}</p>{/if}
      {#if ssoNeedLogin}<a class="btn" href="/?aanmelden=1">aanmelden om te koppelen</a>{/if}
      <form onsubmit={saveSso}>
        <label class="chk"><input type="checkbox" bind:checked={sso.enabled} /> inloggen via Authentik toestaan</label>
        <label class="lbl" for="oi-iss">Issuer (OpenID Configuration Issuer van de provider)</label>
        <input id="oi-iss" bind:value={sso.issuer} placeholder="https://auth.example.com/application/o/homepage/" />
        <label class="lbl" for="oi-base">Basis-URL van het dashboard (leeg = afleiden uit het verzoek)</label>
        <input id="oi-base" bind:value={sso.redirect_base} placeholder="https://dashboard.example.com" autocomplete="off" />
        <div class="two">
          <div>
            <label class="lbl" for="oi-id">Client ID</label>
            <input id="oi-id" bind:value={sso.client_id} autocomplete="off" />
          </div>
          <div>
            <label class="lbl" for="oi-sec">Client secret {sso.has_secret ? '(ingesteld, leeg = behouden)' : ''}</label>
            <input id="oi-sec" type="password" bind:value={ssoSecret} autocomplete="new-password" />
          </div>
          <div>
            <label class="lbl" for="oi-lbl">Opschrift van de knop</label>
            <input id="oi-lbl" bind:value={sso.label} maxlength="40" />
          </div>
          <div>
            <label class="lbl" for="oi-claim">Naam tonen uit claim</label>
            <input id="oi-claim" bind:value={sso.username_claim} />
          </div>
        </div>
        <label class="lbl" for="oi-groups">Groep bij Authentik = account hier (voor wie geen gekoppeld account heeft)</label>
        <textarea id="oi-groups" rows="2" bind:value={ssoGroups} placeholder="homepage-kijkers=huisgenoot"></textarea>
        <label class="lbl" for="oi-gclaim">Groepen uit claim</label>
        <input id="oi-gclaim" bind:value={sso.groups_claim} placeholder="groups" />
        <p class="hint">Standaard <code>groups</code> (Authentik). Andere providers gebruiken soms <code>roles</code>; een
          punt gaat dieper, zoals <code>realm_access.roles</code> bij Keycloak. De eerste groep die past, wint. Een kijker
          heeft hier geen 2FA nodig; een beheerder wel.</p>
        <label class="chk"><input type="checkbox" bind:checked={sso.require_mfa} /> Authentik moet 2FA melden (amr-claim), anders weigeren</label>
        <label class="chk"><input type="checkbox" bind:checked={sso.insecure} /> zelfondertekend certificaat aanvaarden</label>
        <p class="hint">Redirect-URI om in Authentik in te vullen: <code class="uri">{sso.redirect_uri}</code><br />
          Het dashboard herkent je Authentik-account aan zijn vaste ID (sub), niet aan de naam: koppel het één keer
          hierboven, daarna mag je naam bij Authentik veranderen. Zet in Authentik bij de provider 'Subject mode' op
          'Based on the User's hashed ID'. Je eigen wachtwoord en 2FA blijven ook gewoon werken.</p>
        {#if sso.secret_check}<p class="hint" class:err={sso.secret_check.secret === 'fout'}>Dagelijkse controle van het client secret, {when(sso.secret_check.at)}: {sso.secret_check.error ? `Authentik niet bereikt (${sso.secret_check.error})` : SECRET_TXT[sso.secret_check.secret] || sso.secret_check.secret}</p>{/if}
        {#if sso.last}<p class="hint">Laatst aangemeld via Authentik: {sso.last.name || '?'} als {sso.last.user}{sso.last.group ? ` (groep ${sso.last.group})` : ''}, {when(sso.last.at)}</p>{/if}
        {#if ssoTest}
          {#if ssoTest.ok}<p class="ok">Authentik antwoordt: {ssoTest.keys} sleutel{ssoTest.keys === 1 ? '' : 's'}{ssoTest.end_session ? ', met afmeldadres' : ', zonder afmeldadres (afmelden gebeurt dan alleen hier)'}{ssoTest.same_issuer === false ? `. Let op: de issuer is nu ${ssoTest.issuer}; koppel je account opnieuw.` : '.'}</p>
          {:else}<p class="err">{ssoTest.error}</p>{/if}
          {#if ssoTest.secret}<p class="hint">Client secret: {SECRET_TXT[ssoTest.secret] || ssoTest.secret}</p>{/if}
          {#if ssoTest.redirect_uri && !ssoTest.redirect_https}<p class="err">De redirect-URI is {ssoTest.redirect_uri}: achter NPM hoort dat https te zijn. Kijk na of NPM X-Forwarded-Proto meestuurt, of vul hierboven de basis-URL in (https://…).</p>{/if}
          {#if ssoTest.nodes?.length}
            <p class="hint">Nodes{ssoTest.nodes.length > 1 ? '' : ' (nog maar één gemeld)'}: {#each ssoTest.nodes as n, i (n.name)}{i ? ' · ' : ''}<b>{n.name}</b>{n.name === ssoTest.node ? ' (deze)' : ''} sleutel {n.key || '?'}, secret {NODE_TXT[n.oidc] || n.oidc}{/each}</p>
            {#each ssoTest.node_problems || [] as p (p)}<p class="err">{p}</p>{/each}
          {/if}
        {/if}
        {#if ssoMsg}<p class="ok">{ssoMsg}</p>{/if}
        <div class="row foot"><button type="button" class="mini" disabled={ssoTesting || !sso.issuer} onclick={testSso}>{ssoTesting ? 'testen...' : 'Authentik nu testen'}</button><button class="btn">Opslaan</button></div>
      </form>
    {/if}
    <ForwardAuth />
    <GroepLogins />
  {:else if tab === 'tokens'}
    <ApiTokens />
  {:else if tab === 'users'}
    {#each users as u (u.id)}
      <div class="sess">
        <div class="who">
          <b>{u.username}</b>
          <small>{u.role === 'kijker' ? 'alleen lezen' : 'beheerder'}
            · {u.temp_until ? `wacht op eerste login (tot ${when(u.temp_until)})` : u.totp_enabled ? '2FA aan' : '2FA nog niet ingesteld'}
            {u.last_login_at ? ` · laatst ingelogd ${when(u.last_login_at)}` : ''}{u.oidc_name ? ` · Authentik: ${u.oidc_name}` : ''}
            {u.role === 'kijker' ? ` · pagina's: ${pageNames(u.paginas)}` : ''}{u.role === 'kijker' && plug.groeptegels ? ` · tags: ${u.tags?.length ? u.tags.map((t) => '#' + t).join(' ') : 'alle'}` : ''}</small>
        </div>
        {#if u.role === 'kijker'}
          <button class="mini" aria-expanded={pagesFor === u.id} onclick={() => editPages(u)}>pagina's</button>
          {#if plug.groeptegels}<button class="mini" aria-expanded={tagsFor === u.id} onclick={() => editTags(u)}>tags</button>{/if}
          <button class="mini" onclick={() => resetViewer(u)}>nieuw wachtwoord</button>
          <button class="mini x" onclick={() => deleteViewer(u)}>verwijderen</button>
        {/if}
      </div>
      {#if pagesFor === u.id}
        <div class="pagesel" role="group" aria-label="Pagina's voor {u.username}">
          {#each dash.pages as p (p.id)}
            <label><input type="checkbox" value={p.id} bind:group={pagesSel} /> {p.name}</label>
          {/each}
          <button class="mini" onclick={() => savePages(u)}>opslaan</button>
          <small>Niets aangevinkt: alle pagina's. {u.username} ziet ook alleen de status en geschiedenis van de tegels op die pagina's.</small>
        </div>
      {/if}
      {#if tagsFor === u.id}
        <div class="pagesel" role="group" aria-label="Tags voor {u.username}">
          {#each allTags as t (t)}
            <label><input type="checkbox" value={t} bind:group={tagsSel} /> #{t}</label>
          {:else}
            <span class="hint small">Nog geen tags op je tegels: geef tegels eerst een tag (bewerken → tags).</span>
          {/each}
          <button class="mini" onclick={() => saveTags(u)}>opslaan</button>
          <small>Niets aangevinkt: alle tegels. Anders ziet {u.username} (en elke Authentik-groep die op dit account uitkomt) alleen de tegels met een van deze tags, op de gekozen pagina's.</small>
        </div>
      {/if}
    {/each}
    {#if made}
      <div class="made" role="status">
        Tijdelijk wachtwoord voor <b>{made.username}</b>: <code>{made.password}</code>
        <small>Geef het door (het staat nergens anders). Het geldt {tempHours} uur; bij de eerste login kiest {made.username} een eigen wachtwoord en stelt 2FA in.</small>
      </div>
    {/if}
    <form class="row foot" onsubmit={addViewer} data-nodirty>
      <input id="us-name" bind:value={newUser} placeholder="naam, bv. huisgenoot" maxlength="64" autocomplete="off" aria-label="Naam van het nieuwe account" />
      <button class="btn" disabled={newUser.trim().length < 2}>Alleen-lezen account maken</button>
    </form>
    <p class="hint">Een alleen-lezen account ziet de pagina's (alle, of die je kiest met <i>pagina's</i>), de tegels en hun status, en kan een tegel openen. Geen acties, terminal, meldingen of instellingen. Let op: staat aanmelden thuis uit (⚿ → van buitenaf), dan is iedereen op je LAN beheerder; een alleen-lezen account helpt dan alleen van buitenaf.</p>
  {:else if tab === 'outside'}
    {#if out}
      <p class="where" class:away={out.outside}>
        {#if out.outside}
          Dit bezoek komt <b>van buitenaf</b> ({out.why}, {out.ip}{out.country ? ` · ${flag(out.country)} ${out.country}` : ''}).
          {out.access ? `Er stond ${ACCESS[out.access]} voor.` : 'Er stond geen Cloudflare Access of Authentik voor.'}
        {:else}
          Dit bezoek komt <b>van thuis</b> ({out.why}{out.ip ? `, ${out.ip}` : ''}).
        {/if}
      </p>
      {#if out.aanmelden}
        {@const a = out.aanmelden}
        <div class="feat login">
          <div class="fw"><b>Aanmelden</b><small>{LOGIN.find((l) => l.mode === a.mode)?.help}</small></div>
          <div class="seg" role="group" aria-label="Aanmelden">
            {#each LOGIN as l (l.mode)}
              <button class="mini" class:on={a.mode === l.mode} class:warn={l.mode === 'overal'}
                      disabled={out.outside && LOOSE[l.mode] > LOOSE[a.mode]} title={out.outside && LOOSE[l.mode] > LOOSE[a.mode] ? 'Losser zetten kan alleen thuis' : ''}
                      onclick={() => a.mode !== l.mode && setLogin(l.mode)}>{l.label}</button>
            {/each}
          </div>
        </div>
        {#if a.mode !== 'uit'}
          <p class="hint">{a.nu ? `Dit bezoek gaat zonder login (${a.why}).` : `Dit bezoek vraagt een login (${a.why}).`}
            {#if !(out.outside && a.mode === 'thuis')}{a.mode === 'thuis' ? 'Thuis gaat' : 'Zonder login gaat'} het op een
              IP-adres, localhost{a.names.length ? ` en ${a.names.join(', ')}` : ''}; op een andere naam meld je je één keer
              aan, daarna onthoudt het dashboard die naam.{/if}</p>
        {/if}
      {/if}
      <p class="hint">Van buitenaf = via Cloudflare of vanaf een publiek IP. Dan staan deze functies standaard uit, zodat
        wie je login overneemt er niets mee kan. Kijken kan altijd. Van buitenaf aanzetten (en gebruiken) vraagt een
        echte login met je 2FA-code en geeft een melding; <i>altijd</i> kan alleen thuis.</p>
      {#each out.features as f (f.key)}
        <div class="feat">
          <div class="fw"><b>{f.label}</b><small>{f.help}</small></div>
          <div class="seg" role="group" aria-label="{f.label} van buitenaf">
            <button class="mini" class:on={f.mode === 'uit'} onclick={() => setMode(f, 'uit')}>uit</button>
            <button class="mini" class:on={f.mode === 'uur'} disabled={bare && f.mode !== 'uur'} onclick={() => setMode(f, 'uur')}>{f.mode === 'uur' ? `aan tot ${until(f.until)}` : '1 uur'}</button>
            <button class="mini" class:on={f.mode === 'aan'} class:warn={f.mode === 'aan'} disabled={out.outside && f.mode !== 'aan'}
                    onclick={() => setMode(f, 'aan')} title={out.outside ? 'Kan alleen thuis' : ''}>altijd</button>
          </div>
        </div>
      {/each}
      {#if bare}<p class="hint">Zonder login gaan deze functies van buitenaf niet aan, ook niet als ze op <i>altijd</i> staan. Thuis wel.</p>{/if}
      <form onsubmit={saveHome} class="home">
        <b>wat telt als thuis</b>
        <p class="hint">Je LAN, VPN en Tailscale tellen al als thuis. Surf je thuis via Cloudflare (bv. met Private DNS op je
          gsm), dan komt dat binnen met je eigen publieke IP.</p>
        <label class="chk"><input type="checkbox" bind:checked={out.home_ip} disabled={out.outside} /> mijn eigen publieke IP telt als thuis</label>
        <label class="lbl" for="out-nets">Extra thuisnetwerken (één per regel, bv. het IPv6-voorvoegsel van je internet)</label>
        <textarea id="out-nets" bind:value={nets} rows="3" disabled={out.outside} placeholder="2a02:1810:abcd::/48"></textarea>
        {#if outMsg}<p class="ok">{outMsg}</p>{/if}
        <div class="row foot">
          <button class="btn" disabled={out.outside}>Opslaan</button>
          {#if out.outside}<span class="hint">Wijzigen kan alleen thuis.</span>{/if}
        </div>
      </form>
    {/if}
  {:else}
    <form onsubmit={changePw}>
      <label class="lbl" for="pw-cur">Huidig wachtwoord</label>
      <input id="pw-cur" type="password" bind:value={pw.current} autocomplete="current-password" required />
      <label class="lbl" for="pw-new">Nieuw wachtwoord (minstens 12 tekens)</label>
      <input id="pw-new" type="password" bind:value={pw.new} autocomplete="new-password" minlength="12" required />
      <label class="lbl" for="pw-again">Nog eens</label>
      <input id="pw-again" type="password" bind:value={pw.again} autocomplete="new-password" minlength="12" required />
      {#if pwMsg}<p class="ok">{pwMsg}</p>{/if}
      <div class="row foot"><button class="btn">Wachtwoord wijzigen</button></div>
    </form>
  {/if}
</Modal>

<style>
  .flt { flex: 1 1 140px; max-width: 220px }
  .flt.dt { flex: 0 1 150px; color-scheme: dark }
  .keep { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 12px }
  .keep input { width: 90px }
  .linkish { background: none; border: 0; padding: 0; color: inherit; font: inherit; cursor: pointer; text-decoration: underline dotted }
  .pagesel { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; padding: 8px 12px 12px; font-size: 12.5px }
  .pagesel label { display: flex; gap: 6px; align-items: center }
  .pagesel small { flex-basis: 100%; color: var(--muted); font-size: 11.5px }
  .made { padding: 10px 12px; border-radius: 10px; background: var(--fill); margin: 10px 0; font-size: 13px }
  .made code { user-select: all; font-size: 14px }
  .made small { display: block; color: var(--muted); margin-top: 4px }
  .sess { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 10px; background: var(--fill);
          border: 1px solid rgba(255, 255, 255, .08); margin-bottom: 6px }
  .sess.me { border-color: rgba(143, 214, 164, .45) }
  .who { flex: 1; min-width: 0 }
  .who b { display: block; font-weight: 500; color: var(--text-h); font-size: 13px }
  .who small { color: var(--muted); font-size: 11.5px }
  .seen { color: var(--muted); font-size: 12px; white-space: nowrap }
  .seen.live { color: var(--ok) }
  .foot { margin-top: 12px }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 10px }
  .tbl th { text-align: left; color: var(--muted); font-weight: 400; font-size: 11.5px; padding: 5px 6px; border-bottom: 1px solid rgba(255, 255, 255, .1) }
  .tbl td { padding: 5px 6px; border-bottom: 1px solid rgba(255, 255, 255, .05); vertical-align: top; word-break: break-word }
  .nw { white-space: nowrap }
  .m { color: var(--muted) }
  .bad { color: var(--err) }
  .more { margin-top: 10px }
  select { width: auto }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 0 14px }
  .chk { display: flex; gap: 8px; align-items: center; font-size: 12.5px; color: var(--text); margin: 10px 0 }
  .chk input { width: auto }
  .uri { color: var(--ok); word-break: break-all }
  .link { display: flex; flex-wrap: wrap; gap: 8px 10px; align-items: center; font-size: 13px; padding: 10px 12px;
          border-radius: 10px; border: 1px solid rgba(230, 181, 107, .5); background: var(--fill); margin-bottom: 6px }
  .link.on { border-color: rgba(143, 214, 164, .35) }
  .link span { flex: 1; min-width: 200px }
  .link b { color: var(--text-h); font-weight: 500 }
  .link small { flex-basis: 100%; color: var(--muted); font-size: 11.5px }
  .where { font-size: 13px; padding: 10px 12px; border-radius: 10px; border: 1px solid rgba(143, 214, 164, .35); background: var(--fill) }
  .where.away { border-color: rgba(230, 181, 107, .5) }
  .feat { display: flex; gap: 12px; align-items: center; padding: 10px 0; border-top: 1px solid var(--line) }
  .fw { flex: 1; min-width: 0 }
  .fw b { display: block; color: var(--text-h); font-weight: 500; font-size: 13px }
  .fw small { color: var(--muted); font-size: 11.5px }
  .seg { display: flex; gap: 4px; flex-shrink: 0 }
  .seg .warn.on { color: var(--mid); border-color: rgba(230, 181, 107, .6) }
  .login { border-top: 0; padding-top: 4px }
  .home { margin-top: 14px; border-top: 1px solid var(--line); padding-top: 12px }
  .home b { color: var(--text-h); font-weight: 500 }
  @media (max-width: 560px) { .two { grid-template-columns: 1fr } .feat { flex-direction: column; align-items: flex-start } }
</style>
