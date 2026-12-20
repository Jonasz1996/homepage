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
  import { dateLocale, t } from './i18n.js'

  // Beveiliging: waar je ingelogd bent, wat er gebeurd is (auditlog), je wachtwoord en wat er van buitenaf mag.

  let { onclose, tab: initialTab = null, error: oidcError = '' } = $props()

  let tab = $state(untrack(() => initialTab) || 'sessions')
  const TABS = [
    { key: 'sessions', label: t('sec.tab_sessies') },
    { key: 'audit', label: t('sec.tab_audit') },
    { key: 'password', label: t('sec.tab_ww') },
    { key: 'sso', label: 'authentik' },
    { key: 'outside', label: t('sec.tab_buiten') },
    { key: 'users', label: t('sec.tab_users') },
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
  const groupsMap = (txt) => Object.fromEntries(txt.split('\n').map((l) => l.split('=')).filter((p) => p.length === 2 && p[0].trim() && p[1].trim()).map(([a, b]) => [a.trim(), b.trim()]))
  let ssoMsg = $state('')
  // Fout van een koppeling: komt terug van Authentik via de adresbalk (?oidc_error=...).
  let ssoErr = $state(untrack(() => oidcError) || '')
  // Staat het opgeslagen aan (niet: is het vinkje net aangezet)? Pas dan kan je koppelen.
  let ssoOn = $state(false)
  // Authentik stuurt terug naar dit adres; het state-cookie staat alleen op het adres waar je nu bent.
  // Hoe een sessie aanmeldde (ronde 1 nr. 6): een vreemde sessie valt zo op.
  const METHOD = { wachtwoord: t('sec.m_ww'), authentik: 'via Authentik', forward: 'via forward-auth (NPM)' }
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
      keepMsg = t('cfg.bewaard')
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
    if (!(await ask(t('sec.reset_vraag', { naam: u.username }), { ok: t('sec.reset_ok'), danger: true }))) return
    try {
      const r = await withReauth(() => api(`/users/${u.id}/reset`, { method: 'POST' }))
      made = { username: r.username, password: r.password }
      await loadUsers()
    } catch (err) { error = err.message }
  }
  async function deleteViewer(u) {
    if (!(await ask(t('sec.del_vraag', { naam: u.username }), { ok: t('alg.verwijderen'), danger: true }))) return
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
  let allTags = $derived([...new Set((dash.services || []).flatMap((s) => (s.tags || []).map((x) => String(x).toLowerCase())))].sort())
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
      outMsg = t('wg.opgeslagen')
      error = ''
    } catch (err) { error = err.message }
  }
  // Aanmelden (zonder login, zie backend/app/zonderlogin.py): uit = altijd login met 2FA.
  const LOGIN = [
    { mode: 'uit', label: t('sec.l_uit'), help: t('sec.l_uit_h') },
    { mode: 'thuis', label: t('sec.l_thuis'), help: t('sec.l_thuis_h') },
    { mode: 'overal', label: t('sec.l_overal'), help: t('sec.l_overal_h') },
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
        && !(await ask(t('sec.aanmelden_vraag'), { ok: t('wg.aanzetten') }))) return
    try {
      const r = await withReauth(() => api('/outside/aanmelden', { method: 'PUT', body: { mode } }))
      out = { ...out, aanmelden: r }
      error = ''
      if (!r.nu && !r.sessie) window.dispatchEvent(new Event('hp:unauth'))
    } catch (e) { error = e.message }
  }
  const until = (ts) => new Date(ts).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })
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
      ssoMsg = sso.enabled ? t('sec.sso_aan') : t('sec.sso_uit')
      error = ''
    } catch (err) { error = err.message }
  }
  // Authentik nu controleren: discovery, sleutels en afmeldadres (ronde 3 nr. 7).
  let ssoTest = $state(null)
  const SECRET_TXT = { ok: t('sec.s_ok'), fout: t('sec.s_fout'), niet_te_lezen: t('sec.s_onleesbaar'),
    geen: t('sec.s_geen'), onbekend: t('sec.s_onbekend') }
  const NODE_TXT = { ok: t('hl.leesbaar'), fout: t('hl.niet_leesbaar_hfd'), geen: t('alg.geen') }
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
    if (!(await ask(t('sec.ontkoppel_vraag'), { ok: t('sec.ontkoppelen_k'), danger: true }))) return
    ssoErr = ''
    ssoMsg = ''
    try {
      const r = await withReauth(() => api('/auth/oidc/link', { method: 'DELETE' }))
      sso = { ...sso, linked: r.linked, linked_name: r.linked_name, linked_issuer: r.linked_issuer, link_stale: r.link_stale }
      ssoMsg = t('sec.ontkoppeld')
    } catch (e) { ssoErr = e.message }
  }
  async function changePw(e) {
    e.preventDefault()
    pwMsg = ''
    if (pw.new !== pw.again) { error = t('sec.ww_ongelijk'); return }
    try {
      await withReauth(() => api('/auth/password', { method: 'POST', body: { current: pw.current, new: pw.new } }))
      pw = { current: '', new: '', again: '' }
      pwMsg = t('sec.ww_ok')
      error = ''
    } catch (err) { error = err.message }
  }

  const when = (ts) => new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' })
  function ago(ts) {
    const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000)
    if (m < 6) return t('sec.nu_actief')
    if (m < 60) return t('cluster.min_geleden', { n: m })
    if (m < 48 * 60) return t('cluster.u_geleden', { n: Math.floor(m / 60) })
    return t('sec.dagen_geleden', { n: Math.floor(m / 1440) })
  }
  // Vlag-emoji uit een landcode (BE → 🇧🇪).
  const flag = (cc) => (cc ? String.fromCodePoint(...[...cc].map((c) => 0x1f1a5 + c.charCodeAt(0))) : '')
  function device(ua) {
    if (!ua) return t('sec.onbekend_app')
    const os = /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iOS' : /Windows/.test(ua) ? 'Windows'
      : /Mac OS/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : ''
    const br = /wv\)/.test(ua) ? 'app' : /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox'
      : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : ''
    return [br, os].filter(Boolean).join(` ${t('cronjob.op')} `) || ua.slice(0, 60)
  }

  const LABELS = {
    api_token_aangemaakt: t('audit.api_token_aangemaakt'), api_token_ingetrokken: t('audit.api_token_ingetrokken'),
    api_token_nieuw_ip: t('audit.api_token_nieuw_ip'), api_token_vernieuwd: t('audit.api_token_vernieuwd'), export_auditlog: t('audit.export_auditlog'), node_vergeten: t('audit.node_vergeten'), audit_bewaren: t('audit.audit_bewaren'),
    login: t('audit.login'), login_failed: t('audit.login_failed'), login_failed_totp: t('audit.login_failed_totp'), logout: t('audit.logout'),
    setup: t('audit.setup'), totp_enabled: t('audit.totp_enabled'), reauth_failed: t('audit.reauth_failed'),
    password_changed: t('audit.password_changed'), session_revoked: t('audit.session_revoked'), sessions_revoked: t('audit.sessions_revoked'),
    integration_action: t('audit.integration_action'), integration_action_failed: t('audit.integration_action_failed'), service_deleted: t('audit.service_deleted'),
    service_secrets_changed: t('audit.service_secrets_changed'), import: t('audit.import'), export: t('audit.export'), npm_import: t('audit.npm_import'),
    ssh_defaults_changed: t('audit.ssh_defaults_changed'), ssh_hosts_imported: t('audit.ssh_hosts_imported'), ssh_snippets_changed: t('audit.ssh_snippets_changed'),
    cron_monitor: t('audit.cron_monitor'), cron_run: t('audit.cron_run'), cron_job_changed: t('audit.cron_job_changed'),
    health_settings: t('audit.health_settings'), offsite_key_set: t('audit.offsite_key_set'), snapshot_delete: t('audit.snapshot_delete'),
    updates_install: t('audit.updates_install'), updates_rollback: t('audit.updates_rollback'), updates_settings: t('audit.updates_settings'),
    heal_rule_added: t('audit.heal_rule_added'), heal_rule_changed: t('audit.heal_rule_changed'), heal_rule_deleted: t('audit.heal_rule_deleted'), heal_rule_tested: t('audit.heal_rule_tested'), heal_rule_proef: t('audit.heal_rule_proef'),
    webhook_added: t('audit.webhook_added'), webhook_changed: t('audit.webhook_changed'), webhook_rotated: t('audit.webhook_rotated'), webhook_deleted: t('audit.webhook_deleted'),
    maintenance_planned: t('audit.maintenance_planned'), maintenance_unplanned: t('audit.maintenance_unplanned'), incident_note: t('audit.incident_note'), restoretest_settings: t('audit.restoretest_settings'), restoretest_run: t('audit.restoretest_run'),
    api_created: t('audit.api_created'), api_target_changed: t('audit.api_target_changed'), api_secrets_changed: t('audit.api_secrets_changed'), api_deleted: t('audit.api_deleted'), api_bulk: t('audit.api_bulk'), api_adopt: t('audit.api_adopt'),
    service_target_changed: t('audit.service_target_changed'),
    config_download: t('audit.config_download'), diagnose_download: t('audit.diagnose_download'),
    noodplan_view: t('audit.noodplan_view'), noodplan_run: t('audit.noodplan_run'),
    pbs_sync_create: t('audit.pbs_sync_create'), pbs_sync_proef: t('audit.pbs_sync_proef'), config_settings: t('audit.config_settings'), device_changed: t('audit.device_changed'), device_scan: t('audit.device_scan'),
    ssh_open: t('audit.ssh_open'), ssh_close: t('audit.ssh_close'), ssh_key_added: t('audit.ssh_key_added'),
    sftp_open: t('audit.sftp_open'), sftp_read: t('audit.sftp_read'), sftp_edit: t('audit.sftp_edit'), sftp_download: t('audit.sftp_download'),
    sftp_upload: t('audit.sftp_upload'), sftp_mkdir: t('audit.sftp_mkdir'), sftp_rename: t('audit.sftp_rename'),
    sftp_delete: t('audit.sftp_delete'), sftp_chmod: t('audit.sftp_chmod'),
    ssh_key_deleted: t('audit.ssh_key_deleted'), ssh_host_added: t('audit.ssh_host_added'), ssh_host_changed: t('audit.ssh_host_changed'),
    ssh_host_deleted: t('audit.ssh_host_deleted'), ssh_hostkey_accepted: t('audit.ssh_hostkey_accepted'),
    ssh_hostkey_mismatch: t('audit.ssh_hostkey_mismatch'), ssh_hostkey_forgotten: t('audit.ssh_hostkey_forgotten'),
    syslog_rollout: t('audit.syslog_rollout'), login_failed_oidc: t('audit.login_failed_oidc'), oidc_settings_changed: t('audit.oidc_settings_changed'), maintenance: t('audit.maintenance'), revision_restored: t('audit.revision_restored'),
    page_deleted: t('audit.page_deleted'), group_deleted: t('audit.group_deleted'), log_rule_added: t('audit.log_rule_added'),
    log_rule_changed: t('audit.log_rule_changed'), log_rule_deleted: t('audit.log_rule_deleted'), wol: t('audit.wol'),
    outside_mode: t('audit.outside_mode'), aanmelden: t('audit.aanmelden'), outside_settings: t('audit.outside_settings'), ssh_pin: t('audit.ssh_pin'),
    ssh_unpin: t('audit.ssh_unpin'), secret_key_saved: t('audit.secret_key_saved'),
    oidc_linked: t('audit.oidc_linked'), forward_auth_settings: t('audit.forward_auth_settings'), oidc_unlinked: t('audit.oidc_unlinked'), oidc_link_failed: t('audit.oidc_link_failed'),
    password_change_failed: t('audit.password_change_failed'), attention_ignored: t('audit.attention_ignored'), check_silenced: t('audit.check_silenced'),
    device_forgotten: t('audit.device_forgotten'), check_paused: t('audit.check_paused'), check_resumed: t('audit.check_resumed'),
    npm_routes: t('audit.npm_routes'),
    nieuwe_service_proef: t('audit.nieuwe_service_proef'), nieuwe_service_maken: t('audit.nieuwe_service_maken'),
    nieuwe_service_opruimen: t('audit.nieuwe_service_opruimen'), nieuwe_service_ongedaan: t('audit.nieuwe_service_ongedaan'),
    nieuwe_service_echt: t('audit.nieuwe_service_echt'),
    exposure_intended: t('audit.exposure_intended'), exposure_intended_removed: t('audit.exposure_intended_removed'),
    push_created: t('audit.push_created'), push_rotated: t('audit.push_rotated'), push_changed: t('audit.push_changed'),
    webpush_added: t('audit.webpush_added'), webpush_changed: t('audit.webpush_changed'), webpush_removed: t('audit.webpush_removed'),
    webpush_renewed: t('audit.webpush_renewed'),
    buitencheck_settings: t('audit.buitencheck_settings'), buitencheck_off: t('audit.buitencheck_off'),
    buitencheck_url: t('audit.buitencheck_url'), buitencheck_tiles: t('audit.buitencheck_tiles'),
    buitencheck_tiles_removed: t('audit.buitencheck_tiles_removed'), buitencheck_token_next: t('audit.buitencheck_token_next'),
    buitencheck_token_next_cancelled: t('audit.buitencheck_token_next_cancelled'), buitencheck_token_in_gebruik: t('audit.buitencheck_token_in_gebruik'),
    buitencheck_deploy_proef: t('audit.buitencheck_deploy_proef'), buitencheck_deployed: t('audit.buitencheck_deployed'),
    kijker_aangemaakt: t('audit.kijker_aangemaakt'), kijker_reset: t('audit.kijker_reset'), kijker_verwijderd: t('audit.kijker_verwijderd'), kijker_paginas: t('audit.kijker_paginas'), kijker_tags: t('audit.kijker_tags'),
    runbook_created: t('audit.runbook_created'), runbook_changed: t('audit.runbook_changed'), runbook_deleted: t('audit.runbook_deleted'), runbook_run: t('audit.runbook_run'), runbook_stop: t('audit.runbook_stop'),
    buitencheck_deploy_failed: t('audit.buitencheck_deploy_failed'), buitencheck_workers_token_removed: t('audit.buitencheck_workers_token_removed'),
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
          <small>{s.ip || '?'}{s.country ? ` · ${s.country}` : ''} · {t('sec.ingelogd', { tijd: when(s.created_at) })}{s.method ? ` · ${METHOD[s.method] || s.method}` : ''}{s.via_group ? `, ${t('fs.groep')} ${s.via_group}` : ''}</small>
        </div>
        <span class="seen" class:live={s.current}>{s.current ? t('sec.dit_app') : ago(s.last_seen_at)}</span>
        {#if !s.current}<button class="mini x" onclick={() => revoke(s)}>{t('sec.afmelden')}</button>{/if}
      </div>
    {/each}
    {#if sessions.length > 1}
      <div class="row foot"><button class="btn alt" onclick={revokeOthers}>{t('sec.alle_afmelden')}</button></div>
    {/if}
    <p class="hint">{t('sec.land')}</p>
  {:else if tab === 'audit'}
    <div class="row">
      <select bind:value={filter} aria-label={t('hooks.soort')}>
        <option value="">{t('cve.alles')}</option>
        <option value="login">logins</option>
        <option value="login_failed">{t('sec.mislukte_logins')}</option>
        <option value="integration_action">{t('hist.ks_actie')}</option>
        <option value="export">exports</option>
        <option value="ssh">{t('sec.terminal_sleutels')}</option>
        <option value="session">{t('sec.tab_sessies')}</option>
        <option value="api_token">API-tokens</option>
      </select>
      <!-- data-nodirty: filters, niets om te bewaren. -->
      <input data-nodirty class="flt" placeholder={t('sec.ip_ph')} aria-label={t('sec.filter_ip')} bind:value={ipFilter} />
      <input data-nodirty class="flt" placeholder={t('sec.gebruiker')} aria-label={t('sec.filter_user')} bind:value={wieFilter} />
      <input data-nodirty class="flt dt" type="date" aria-label={t('sec.vanaf')} title={t('sec.vanaf_t')} bind:value={vanFilter} max={totFilter || undefined} />
      <input data-nodirty class="flt dt" type="date" aria-label={t('sec.tot')} title={t('sec.tot_t')} bind:value={totFilter} min={vanFilter || undefined} />
      <!-- Ronde 30 nr. 2: hetzelfde, als CSV (hoogstens 10 000 regels). -->
      <a class="mini" href={auditCsv} download>CSV</a>
    </div>
    <table class="tbl">
      <thead><tr><th>{t('sd.tijd')}</th><th>{t('sec.wie')}</th><th>{t('cronjob.wat')}</th><th>ip</th><th>{t('sl.details')}</th>{#if auditNodes}<th>node</th>{/if}</tr></thead>
      <tbody>
        {#each audit as a (a.id)}
          <tr>
            <td class="nw">{when(a.ts)}</td>
            <!-- Ronde 30 nr. 7: klik om op die naam of dat IP te filteren. -->
            <td class="nw m">{#if a.user}<button class="linkish" title={t('sec.alleen', { x: a.user })} onclick={() => (wieFilter = a.user)}>{a.user}</button>{/if}</td>
            <td class:bad={BAD.test(a.action)}>{LABELS[a.action] || a.action}</td>
            <td class="nw m">{#if a.ip}<button class="linkish" title={t('sec.alleen', { x: a.ip })} onclick={() => (ipFilter = a.ip)}>{a.ip}</button>{/if}</td>
            <td class="m">{detail(a.detail)}</td>
            {#if auditNodes}<td class="nw m">{a.node || ''}</td>{/if}
          </tr>
        {:else}
          <tr><td colspan={auditNodes ? 6 : 5} class="m">{t('am.niets')}</td></tr>
        {/each}
      </tbody>
    </table>
    {#if more}<button class="mini more" onclick={() => loadAudit(true)}>{t('logs.meer')}</button>{/if}
    {#if keep}
      <!-- Ronde 32 nr. 5: hoe lang het auditlog bewaard blijft. -->
      <form class="keep" onsubmit={saveKeep} data-nodirty>
        <label for="au-keep" class="hint">{t('alg.bewaren')}:</label>
        <input id="au-keep" type="number" min={keep.min} max={keep.max} bind:value={keepDays} aria-label={t('sec.keep_lbl')} />
        <span class="hint">{t('sec.keep_hint')}</span>
        <button class="mini" disabled={keepDays === keep.dagen}>{t('hs.opslaan')}</button>
        {#if keepMsg}<span class="hint">{keepMsg}</span>{/if}
      </form>
    {/if}
  {:else if tab === 'sso'}
    {#if sso}
      {#if ssoOn || sso.linked || sso.link_stale}
        <div class="link" class:on={sso.linked}>
          {#if sso.linked}
            <span title={sso.linked_issuer}>{t('sec.gekoppeld')} <b>{sso.linked_name || t('sec.zonder_naam')}</b>.</span>
            <button class="mini" onclick={linkSso} disabled={!ssoOn}>{t('sec.opnieuw_koppelen')}</button>
            <button class="mini x" onclick={unlinkSso}>{t('sec.ontkoppelen')}</button>
          {:else if sso.link_stale}
            <span title={sso.linked_issuer}>{t('sec.andere_issuer')}</span>
            <button class="btn" onclick={linkSso} disabled={!ssoOn}>{t('sec.opnieuw_koppelen_k')}</button>
            <button class="mini x" onclick={unlinkSso}>{t('sec.ontkoppelen')}</button>
          {:else}
            <span>{t('sec.niet_gekoppeld')}</span>
            <button class="btn" onclick={linkSso}>{t('sec.koppel')}</button>
          {/if}
          {#if ssoOn && ssoHost && ssoHost !== location.host}
            <small>{t('sec.via_host', { x: ssoHost })}</small>
          {/if}
        </div>
      {/if}
      {#if ssoErr}<p class="err">{ssoErr}</p>{/if}
      {#if ssoNeedLogin}<a class="btn" href="/?aanmelden=1">{t('sec.aanmelden_koppelen')}</a>{/if}
      <form onsubmit={saveSso}>
        <label class="chk"><input type="checkbox" bind:checked={sso.enabled} /> {t('sec.sso_toestaan')}</label>
        <label class="lbl" for="oi-iss">{t('sec.issuer')}</label>
        <input id="oi-iss" bind:value={sso.issuer} placeholder="https://auth.example.com/application/o/homepage/" />
        <label class="lbl" for="oi-base">{t('sec.base')}</label>
        <input id="oi-base" bind:value={sso.redirect_base} placeholder="https://dashboard.example.com" autocomplete="off" />
        <div class="two">
          <div>
            <label class="lbl" for="oi-id">Client ID</label>
            <input id="oi-id" bind:value={sso.client_id} autocomplete="off" />
          </div>
          <div>
            <label class="lbl" for="oi-sec">Client secret {sso.has_secret ? `(${t('sec.secret_ingesteld')})` : ''}</label>
            <input id="oi-sec" type="password" bind:value={ssoSecret} autocomplete="new-password" />
          </div>
          <div>
            <label class="lbl" for="oi-lbl">{t('sec.knop')}</label>
            <input id="oi-lbl" bind:value={sso.label} maxlength="40" />
          </div>
          <div>
            <label class="lbl" for="oi-claim">{t('sec.naam_claim')}</label>
            <input id="oi-claim" bind:value={sso.username_claim} />
          </div>
        </div>
        <label class="lbl" for="oi-groups">{t('sec.groepen_map')}</label>
        <textarea id="oi-groups" rows="2" bind:value={ssoGroups} placeholder="homepage-kijkers=huisgenoot"></textarea>
        <label class="lbl" for="oi-gclaim">{t('sec.groepen_claim')}</label>
        <input id="oi-gclaim" bind:value={sso.groups_claim} placeholder="groups" />
        <p class="hint">{@html t('sec.groepen_hint')}</p>
        <label class="chk"><input type="checkbox" bind:checked={sso.require_mfa} /> {t('sec.mfa')}</label>
        <label class="chk"><input type="checkbox" bind:checked={sso.insecure} /> {t('sec.insecure')}</label>
        <p class="hint">{t('sec.redirect')}: <code class="uri">{sso.redirect_uri}</code><br />
          {t('sec.sub')}</p>
        {#if sso.secret_check}<p class="hint" class:err={sso.secret_check.secret === 'fout'}>{t('sec.dagelijks', { tijd: when(sso.secret_check.at) })}: {sso.secret_check.error ? t('sec.niet_bereikt', { x: sso.secret_check.error }) : SECRET_TXT[sso.secret_check.secret] || sso.secret_check.secret}</p>{/if}
        {#if sso.last}<p class="hint">{t('sec.laatst_sso', { naam: sso.last.name || '?', user: sso.last.user })}{sso.last.group ? ` (${t('fs.groep')} ${sso.last.group})` : ''}, {when(sso.last.at)}</p>{/if}
        {#if ssoTest}
          {#if ssoTest.ok}<p class="ok">{t('sec.antwoordt', { n: ssoTest.keys })}{ssoTest.end_session ? `, ${t('sec.met_afmeld')}` : `, ${t('sec.zonder_afmeld')}`}{ssoTest.same_issuer === false ? `. ${t('sec.issuer_nu', { x: ssoTest.issuer })}` : '.'}</p>
          {:else}<p class="err">{ssoTest.error}</p>{/if}
          {#if ssoTest.secret}<p class="hint">Client secret: {SECRET_TXT[ssoTest.secret] || ssoTest.secret}</p>{/if}
          {#if ssoTest.redirect_uri && !ssoTest.redirect_https}<p class="err">{t('sec.redirect_http', { x: ssoTest.redirect_uri })}</p>{/if}
          {#if ssoTest.nodes?.length}
            <p class="hint">Nodes{ssoTest.nodes.length > 1 ? '' : ` (${t('sec.een_node')})`}: {#each ssoTest.nodes as n, i (n.name)}{i ? ' · ' : ''}<b>{n.name}</b>{n.name === ssoTest.node ? ` (${t('hl.deze')})` : ''} {t('sl.sleutel')} {n.key || '?'}, secret {NODE_TXT[n.oidc] || n.oidc}{/each}</p>
            {#each ssoTest.node_problems || [] as p (p)}<p class="err">{p}</p>{/each}
          {/if}
        {/if}
        {#if ssoMsg}<p class="ok">{ssoMsg}</p>{/if}
        <div class="row foot"><button type="button" class="mini" disabled={ssoTesting || !sso.issuer} onclick={testSso}>{ssoTesting ? t('sec.testen') : t('sec.test_sso')}</button><button class="btn">{t('wg.opslaan')}</button></div>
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
          <small>{u.role === 'kijker' ? t('sec.alleen_lezen') : t('sec.beheerder')}
            · {u.temp_until ? t('sec.wacht_login', { tijd: when(u.temp_until) }) : u.totp_enabled ? t('sec.mfa_aan') : t('sec.mfa_nog_niet')}
            {u.last_login_at ? ` · ${t('sec.laatst_ingelogd', { tijd: when(u.last_login_at) })}` : ''}{u.oidc_name ? ` · Authentik: ${u.oidc_name}` : ''}
            {u.role === 'kijker' ? ` · ${t('sec.paginas')}: ${pageNames(u.paginas)}` : ''}{u.role === 'kijker' && plug.groeptegels ? ` · tags: ${u.tags?.length ? u.tags.map((x) => '#' + x).join(' ') : t('sec.alle')}` : ''}</small>
        </div>
        {#if u.role === 'kijker'}
          <button class="mini" aria-expanded={pagesFor === u.id} onclick={() => editPages(u)}>{t('sec.paginas')}</button>
          {#if plug.groeptegels}<button class="mini" aria-expanded={tagsFor === u.id} onclick={() => editTags(u)}>tags</button>{/if}
          <button class="mini" onclick={() => resetViewer(u)}>{t('sec.nieuw_ww')}</button>
          <button class="mini x" onclick={() => deleteViewer(u)}>{t('rb.verwijder')}</button>
        {/if}
      </div>
      {#if pagesFor === u.id}
        <div class="pagesel" role="group" aria-label={t('sec.paginas_voor', { naam: u.username })}>
          {#each dash.pages as p (p.id)}
            <label><input type="checkbox" value={p.id} bind:group={pagesSel} /> {p.name}</label>
          {/each}
          <button class="mini" onclick={() => savePages(u)}>{t('hs.opslaan')}</button>
          <small>{t('sec.paginas_hint', { naam: u.username })}</small>
        </div>
      {/if}
      {#if tagsFor === u.id}
        <div class="pagesel" role="group" aria-label={t('sec.tags_voor', { naam: u.username })}>
          {#each allTags as tg (tg)}
            <label><input type="checkbox" value={tg} bind:group={tagsSel} /> #{tg}</label>
          {:else}
            <span class="hint small">{t('sec.geen_tags')}</span>
          {/each}
          <button class="mini" onclick={() => saveTags(u)}>{t('hs.opslaan')}</button>
          <small>{t('sec.tags_hint', { naam: u.username })}</small>
        </div>
      {/if}
    {/each}
    {#if made}
      <div class="made" role="status">
        {t('sec.tijdelijk')} <b>{made.username}</b>: <code>{made.password}</code>
        <small>{t('sec.tijdelijk_hint', { n: tempHours, naam: made.username })}</small>
      </div>
    {/if}
    <form class="row foot" onsubmit={addViewer} data-nodirty>
      <input id="us-name" bind:value={newUser} placeholder={t('sec.naam_ph')} maxlength="64" autocomplete="off" aria-label={t('sec.naam_lbl')} />
      <button class="btn" disabled={newUser.trim().length < 2}>{t('sec.kijker_maken')}</button>
    </form>
    <p class="hint">{@html t('sec.kijker_hint')}</p>
  {:else if tab === 'outside'}
    {#if out}
      <p class="where" class:away={out.outside}>
        {#if out.outside}
          {@html t('sec.bezoek_buiten')} ({out.why}, {out.ip}{out.country ? ` · ${flag(out.country)} ${out.country}` : ''}).
          {out.access ? t('sec.access', { x: ACCESS[out.access] }) : t('sec.geen_access')}
        {:else}
          {@html t('sec.bezoek_thuis')} ({out.why}{out.ip ? `, ${out.ip}` : ''}).
        {/if}
      </p>
      {#if out.aanmelden}
        {@const a = out.aanmelden}
        <div class="feat login">
          <div class="fw"><b>{t('sec.aanmelden_t')}</b><small>{LOGIN.find((l) => l.mode === a.mode)?.help}</small></div>
          <div class="seg" role="group" aria-label={t('sec.aanmelden_t')}>
            {#each LOGIN as l (l.mode)}
              <button class="mini" class:on={a.mode === l.mode} class:warn={l.mode === 'overal'}
                      disabled={out.outside && LOOSE[l.mode] > LOOSE[a.mode]} title={out.outside && LOOSE[l.mode] > LOOSE[a.mode] ? t('sec.losser') : ''}
                      onclick={() => a.mode !== l.mode && setLogin(l.mode)}>{l.label}</button>
            {/each}
          </div>
        </div>
        {#if a.mode !== 'uit'}
          <p class="hint">{a.nu ? t('sec.zonder_login', { x: a.why }) : t('sec.met_login', { x: a.why })}
            {#if !(out.outside && a.mode === 'thuis')}{a.mode === 'thuis' ? t('sec.thuis_gaat') : t('sec.zonder_gaat')} {t('sec.op_ip')}{a.names.length ? ` ${t('bk.en')} ${a.names.join(', ')}` : ''}; {t('sec.andere_naam')}{/if}</p>
        {/if}
      {/if}
      <p class="hint">{@html t('sec.buiten_hint')}</p>
      {#each out.features as f (f.key)}
        <div class="feat">
          <div class="fw"><b>{f.label}</b><small>{f.help}</small></div>
          <div class="seg" role="group" aria-label={t('sec.f_buiten', { x: f.label })}>
            <button class="mini" class:on={f.mode === 'uit'} onclick={() => setMode(f, 'uit')}>{t('sl.uit')}</button>
            <button class="mini" class:on={f.mode === 'uur'} disabled={bare && f.mode !== 'uur'} onclick={() => setMode(f, 'uur')}>{f.mode === 'uur' ? t('sec.aan_tot', { x: until(f.until) }) : t('sec.een_uur')}</button>
            <button class="mini" class:on={f.mode === 'aan'} class:warn={f.mode === 'aan'} disabled={out.outside && f.mode !== 'aan'}
                    onclick={() => setMode(f, 'aan')} title={out.outside ? t('sec.alleen_thuis') : ''}>{t('sec.altijd')}</button>
          </div>
        </div>
      {/each}
      {#if bare}<p class="hint">{@html t('sec.bare')}</p>{/if}
      <form onsubmit={saveHome} class="home">
        <b>{t('sec.thuis_t')}</b>
        <p class="hint">{t('sec.thuis_hint')}</p>
        <label class="chk"><input type="checkbox" bind:checked={out.home_ip} disabled={out.outside} /> {t('sec.eigen_ip')}</label>
        <label class="lbl" for="out-nets">{t('sec.nets')}</label>
        <textarea id="out-nets" bind:value={nets} rows="3" disabled={out.outside} placeholder="2a02:1810:abcd::/48"></textarea>
        {#if outMsg}<p class="ok">{outMsg}</p>{/if}
        <div class="row foot">
          <button class="btn" disabled={out.outside}>{t('wg.opslaan')}</button>
          {#if out.outside}<span class="hint">{t('sec.wijzigen_thuis')}</span>{/if}
        </div>
      </form>
    {/if}
  {:else}
    <form onsubmit={changePw}>
      <label class="lbl" for="pw-cur">{t('sec.huidig')}</label>
      <input id="pw-cur" type="password" bind:value={pw.current} autocomplete="current-password" required />
      <label class="lbl" for="pw-new">{t('sec.nieuw')}</label>
      <input id="pw-new" type="password" bind:value={pw.new} autocomplete="new-password" minlength="12" required />
      <label class="lbl" for="pw-again">{t('sec.nog_eens')}</label>
      <input id="pw-again" type="password" bind:value={pw.again} autocomplete="new-password" minlength="12" required />
      {#if pwMsg}<p class="ok">{pwMsg}</p>{/if}
      <div class="row foot"><button class="btn">{t('sec.wijzigen')}</button></div>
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
