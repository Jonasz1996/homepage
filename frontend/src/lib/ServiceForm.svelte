<script>
  import { boom } from './fx.js'
  import { untrack } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { iconIsMono, iconUrl } from './icons.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

  // service = bestaande service, of null voor een nieuwe in groupId.
  let { service = null, groupId, groups, services = [], onclose, onsaved } = $props()

  // Formulier start met de huidige waarden; wijzigingen daarna komen van de gebruiker.
  const s = untrack(() => service) || {}
  let name = $state(s.name || '')
  let url = $state(s.url || '')
  let icon = $state(s.icon || '')
  let description = $state(s.description || '')
  // Ronde 21 nr. 1: labels, met komma's gescheiden in het formulier.
  let tagsText = $state((s.tags || []).join(', '))
  let group_id = $state(s.group_id || untrack(() => groupId))
  let type = $state(s.type || 'link')
  const c0 = s.check || {}
  let checkType = $state(c0.type || '')
  let checkTarget = $state(c0.target || '')
  let checkInterval = $state(c0.interval || 60)
  let checkInsecure = $state(!!c0.insecure)
  let keyword = $state(c0.keyword || '')
  let keywordAbsent = $state(!!c0.keyword_absent)
  let keywordCase = $state(!!c0.keyword_case)
  let headerName = $state(c0.header_name || '')
  let headerValue = $state(c0.header_value || '')
  let jsonPath = $state(c0.json_path || '')
  let jsonValue = $state(c0.json_value ?? '')
  let dnsServer = $state(c0.dns_server || '')
  // tcp met TLS (ronde 7 nr. 6): LDAPS, SMTPS, IMAPS.
  let tcpTls = $state(!!c0.tls)
  let tlsName = $state(c0.tls_name || '')
  let starttls = $state(c0.starttls || '')
  let dnsExpect = $state(c0.expect || '')
  // Ronde 18 nr. 6: SNMP v2c.
  let snmpCommunity = $state(c0.community || '')
  let snmpOid = $state(c0.oid || '')
  let snmpV1 = $state(c0.snmp_version === '1')
  let snmpExpect = $state(c0.type === 'snmp' ? c0.expect || '' : '')
  let dnsRecord = $state(c0.record || 'A')
  // Ronde 17: soorten die een protocol spreken (zoals Uptime Kuma), met hun standaardpoort.
  const PROTOCOLS = { redis: ['Redis', 6379], postgres: ['PostgreSQL', 5432], mysql: ['MySQL / MariaDB', 3306],
    mqtt: ['MQTT', 1883], mongodb: ['MongoDB', 27017], rabbitmq: ['RabbitMQ', 5672], sqlserver: ['SQL Server', 1433], kafka: ['Kafka', 9092],
    steam: ['gameserver (Steam/Source)', 27015], snmp: ['SNMP', 161], minecraft: ['Minecraft-server', 25565], websocket: ['websocket', null] }
  const LOCAL = ['http', 'tcp', 'ping', 'dns', ...Object.keys(PROTOCOLS)]
  // Ronde 19 nr. 6: de soorten in groepen, de lijst is lang geworden.
  const CHECK_LABELS = { http: 'HTTP(S)', ping: 'ping', tcp: t('sf.tcp'), dns: 'DNS', push: t('sf.push'),
    container: t('sf.container'), api: t('sf.api') }
  const CHECK_GROUPS = [
    ['web', ['http', 'websocket', 'api']],
    [t('hist.k_netwerk'), ['ping', 'tcp', 'dns']],
    ['databases', ['postgres', 'mysql', 'mongodb', 'sqlserver', 'redis']],
    [t('sf.berichten'), ['mqtt', 'rabbitmq', 'kafka']],
    [t('sf.spellen'), ['minecraft', 'steam', 'snmp']],
    [t('hist.ks_overig'), ['push', 'container']],
  ]
  // Ronde 18 nr. 9: wat telt als bereikbaar, per protocol. Geen wachtwoorden: een login-vraag betekent dat het draait.
  const LOGIN = ` ${t('sf.login')}`
  const PROTOCOL_HELP = {
    redis: t('sf.p_redis') + LOGIN,
    postgres: t('sf.p_postgres'),
    mysql: t('sf.p_mysql'),
    mqtt: t('sf.p_mqtt') + LOGIN,
    mongodb: t('sf.p_mongodb') + LOGIN,
    rabbitmq: t('sf.p_rabbitmq'),
    sqlserver: t('sf.p_sqlserver'),
    kafka: t('sf.p_kafka'),
    minecraft: t('sf.p_minecraft'),
    steam: t('sf.p_steam'),
    snmp: t('sf.p_snmp'),
    websocket: t('sf.p_websocket'),
  }
  const targetHint = (ct) => ct === 'tcp' ? t('sf.th_tcp')
    : ct === 'ping' ? t('sf.th_ping')
    : ct === 'dns' ? t('sf.th_dns')
    : ct === 'websocket' ? t('sf.th_ws')
    : PROTOCOLS[ct] ? t('sf.th_proto', { p: PROTOCOLS[ct][1] })
    : t('sf.th_url')
  // Ronde 9 nr. 3: wat je bij elk soort record als verwacht antwoord invult.
  const DNS_HINT = { AAAA: 'fd00::245', CNAME: 'example.com', MX: 'mail.example.com', TXT: 'v=spf1', NS: 'ns1.cloudflare.com',
    SRV: '5060 pbx.example.com', CAA: 'letsencrypt.org', PTR: 'npm.example.com', SOA: 'ns1.cloudflare.com' }
  // Wanneer down, hoe melden, en de HTTP-opties (wat Uptime Kuma ook kon).
  const baseDown = (ct) => (ct === 'push' ? 1 : 3)
  let downAfter = $state(c0.down_after || baseDown(c0.type))
  let retryInterval = $state(c0.retry_interval || '')
  let remindHours = $state(c0.remind_hours || 0)
  let notifyMode = $state(c0.notify || 'push')
  // Ronde 17 (zoals Kuma): omgekeerd, en een eigen webhook per check.
  let invert = $state(!!c0.invert)
  let webhook = $state(c0.webhook || '')
  let paused = $state(!!c0.paused)
  // Rechtstreeks naar de server achter NPM (zonder DNS); uit = via de naam, zoals vroeger.
  let direct = $state(c0.direct !== false)
  let certNotify = $state(c0.cert_notify !== false)
  // Ronde 26 nr. 3: vanaf hoeveel dagen voor het verloopt (leeg = 14).
  let certDays = $state(c0.cert_days || '')
  let accept = $state(c0.accept || (c0.expect_status ? String(c0.expect_status) : ''))
  let followRedirects = $state(c0.follow_redirects !== false)
  let cacheBust = $state(!!c0.cache_bust)
  // Standaard is een doorverwijzing naar een andere host (de loginpagina) down; dit zet dat uit.
  let redirectOk = $state(!!c0.redirect_ok)
  let checkTimeout = $state(c0.timeout || '')
  let slowMs = $state(c0.slow_ms || '')
  let pingCount = $state(c0.ping_count || 3)
  let lossPct = $state(c0.loss_pct || '')
  let pingSize = $state(c0.ping_size || '')
  // Ronde 20 nr. 2: alle methodes zoals Uptime Kuma; een body bij POST, PUT, PATCH en DELETE.
  const METHODS = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']
  const BODY_METHODS = ['POST', 'PUT', 'PATCH', 'DELETE']
  let method = $state(c0.method || 'GET')
  let reqBody = $state(c0.body || '')
  let bodyType = $state(c0.body_type || 'json')
  let headersText = $state(Object.entries(c0.headers || {}).map(([k, v]) => `${k}: ${v}`).join('\n'))
  // Open als er al iets in staat; daarna beslist de gebruiker (anders klapt het dicht terwijl je typt).
  let reqOpen = $state(untrack(() => method !== 'GET' || !!headersText.trim()))
  // Container (via een Portainer-tegel) en de API van de tegel zelf.
  let portainerId = $state(c0.portainer_id ?? null)
  let containerName = $state(c0.container || '')
  let apiPath = $state(c0.path || '')
  let portainers = $derived(services.filter((x) => x.type === 'portainer' && x.id !== s.id))
  let containers = $state.raw([])
  let containersError = $state('')
  $effect(() => {
    const pid = portainerId
    containers = []
    containersError = ''
    if (checkType !== 'container' || !pid) return
    api(`/services/${pid}/containers`).then((r) => { if (pid === portainerId) containers = r })
      .catch((e) => { if (pid === portainerId) containersError = e.message })
  })
  function pickPortainer() {
    // Een container hangt af van zijn Portainer: valt die uit, dan één melding in plaats van één per container.
    if (portainerId && !parentId) parentId = portainerId
  }
  let parentId = $state(s.parent_id ?? null)
  // Kandidaten voor "hangt af van": alles behalve zichzelf.
  let parents = $derived(services.filter((x) => x.id !== s.id).sort((a, b) => a.name.localeCompare(b.name)))
  // MAC-adres (Wake-on-LAN) en de Zabbix-hosts hebben een eigen veld; de rest van config staat als JSON.
  const { mac: initialMac, zabbix: initialZabbix, ...restConfig } = s.config || {}
  let mac = $state(initialMac || '')
  let zabbixHosts = $state(initialZabbix || '')
  let zabbix = $state.raw(null)
  api('/zabbix').then((r) => (zabbix = r)).catch(() => {})
  let configText = $state(Object.keys(restConfig).length ? JSON.stringify(restConfig, null, 2) : '')
  let secretKeys = $state([...(s.secret_keys || [])])
  let removed = $state([])
  let newSecrets = $state([])
  let error = $state('')
  let busy = $state(false)
  let iconBroken = $state(false)

  let integrations = $state([])
  api('/integrations').then((r) => (integrations = r)).catch(() => {})
  let integ = $derived(integrations.find((i) => i.name === type))
  // API uit API-beheer: dan komen adres en sleutels daarvandaan.
  let apiId = $state(s.api_id ?? null)
  let apis = $state([])
  api('/apis').then((r) => (apis = r.apis)).catch(() => {})
  let apiSel = $derived(apis.find((a) => a.id === apiId))
  let apiCats = $derived.by(() => {
    const m = new Map()
    for (const a of apis) { if (!m.has(a.category)) m.set(a.category, []); m.get(a.category).push(a) }
    return [...m]
  })

  let preview = $derived(iconUrl(icon))
  $effect(() => { preview; iconBroken = false })

  function headersObj() {
    const out = {}
    for (const line of headersText.split('\n')) {
      if (!line.trim()) continue
      const i = line.indexOf(':')
      if (i < 1) throw new Error(t('sf.header_fout', { x: line.trim() }))
      out[line.slice(0, i).trim()] = line.slice(i + 1).trim()
    }
    return out
  }

  // Ronde 8 nr. 3: de check één keer uitvoeren met wat er nu staat, zonder op te slaan.
  let proef = $state(null) // { busy } of het antwoord van /checks/proef
  async function testCheck() {
    proef = { busy: true }
    try {
      proef = await api('/checks/proef', { method: 'POST', body: { check: buildCheck(), url: url.trim() || null } })
    } catch (e) { proef = { ok: false, error: e.message } }
  }
  const proefText = (p) => p.ok
    ? `✓ werkt${p.latency_ms != null ? ` (${Math.round(p.latency_ms)} ms)` : ''}${p.status_code ? ` · HTTP ${p.status_code}` : ''}${p.cert_expires ? ` · certificaat tot ${new Date(p.cert_expires).toLocaleDateString(dateLocale())}` : ''}${p.note ? ` · ${p.note}` : ''}`
    : `✕ ${p.error || t('rb.mislukt')}`

  let hookTest = $state(null)
  async function testWebhook() {
    hookTest = { busy: true }
    try {
      hookTest = await api('/checks/webhook-proef', { method: 'POST', body: { webhook: webhook.trim(), name: name.trim() || null } })
    } catch (e) { hookTest = { ok: false, error: e.message } }
  }

  function buildCheck() {
    const ct = checkType
    const withTarget = LOCAL.includes(ct)
    const json = (ct === 'http' || ct === 'api') && jsonPath.trim()
    const secs = Number(checkTimeout)
    const c = {
      type: ct,
      interval: Math.max(checkType === 'push' ? 60 : 15, Number(checkInterval) || 60),
      ...(withTarget && checkTarget.trim() ? { target: checkTarget.trim() } : {}),
      ...(Number(downAfter) !== baseDown(ct) ? { down_after: Number(downAfter) } : {}),
      ...(Number(retryInterval) ? { retry_interval: Number(retryInterval) } : {}),
      ...(Number(remindHours) ? { remind_hours: Number(remindHours) } : {}),
      ...(notifyMode !== 'push' ? { notify: notifyMode } : {}),
      ...(paused ? { paused: true } : {}),
      ...(['http', 'tcp', 'ping'].includes(ct) && !direct ? { direct: false } : {}),
      ...(json ? { json_path: jsonPath.trim(), json_value: String(jsonValue).trim() || null } : {}),
      ...((ct === 'http' || ct === 'api' || PROTOCOLS[ct]) && secs ? { timeout: secs } : {}),
      ...(LOCAL.includes(ct) && invert ? { invert: true } : {}),
      ...(webhook.trim() ? { webhook: webhook.trim() } : {}),
      ...(LOCAL.includes(ct) && Number(slowMs) > 0 ? { slow_ms: Math.round(Number(slowMs)) } : {}),
      ...(ct === 'ping' && Number(pingCount) !== 3 ? { ping_count: Math.min(10, Math.max(1, Math.round(Number(pingCount)) || 3)) } : {}),
      ...(ct === 'ping' && Number(lossPct) > 0 ? { loss_pct: Math.min(100, Math.round(Number(lossPct))) } : {}),
      ...(ct === 'ping' && Number(pingSize) > 0 && Math.round(Number(pingSize)) !== 56 ? { ping_size: Math.min(65500, Math.round(Number(pingSize))) } : {}),
    }
    if (ct === 'http') {
      const headers = headersObj()
      Object.assign(c, {
        ...(checkInsecure ? { insecure: true } : {}),
        ...(keyword.trim() ? { keyword: keyword.trim(), keyword_absent: keywordAbsent, ...(keywordCase ? { keyword_case: true } : {}) } : {}),
        ...(headerName.trim() ? { header_name: headerName.trim(), header_value: headerValue.trim() || null } : {}),
        ...(accept.trim() ? { accept: accept.replace(/\s/g, '') } : {}),
        ...(!followRedirects ? { follow_redirects: false } : {}),
        ...(cacheBust ? { cache_bust: true } : {}),
        ...(redirectOk ? { redirect_ok: true } : {}),
        ...(!certNotify ? { cert_notify: false } : {}),
        ...(certNotify && +certDays ? { cert_days: +certDays } : {}),
        ...(method !== 'GET' ? { method } : {}),
        ...(BODY_METHODS.includes(method) && reqBody.trim() ? { body: reqBody, body_type: bodyType } : {}),
        ...(Object.keys(headers).length ? { headers } : {}),
      })
    } else if ((ct === 'redis' || ct === 'mqtt') && tcpTls) {
      Object.assign(c, {
        tls: true,
        ...(tlsName.trim() ? { tls_name: tlsName.trim() } : {}),
        ...(checkInsecure ? { insecure: true } : {}),
        ...(!certNotify ? { cert_notify: false } : {}),
        ...(certNotify && +certDays ? { cert_days: +certDays } : {}),
      })
    } else if (ct === 'websocket' && checkInsecure) {
      c.insecure = true
    } else if (ct === 'tcp' && tcpTls) {
      Object.assign(c, {
        tls: true,
        ...(tlsName.trim() ? { tls_name: tlsName.trim() } : {}),
        ...(starttls ? { starttls } : {}),
        ...(checkInsecure ? { insecure: true } : {}),
        ...(!certNotify ? { cert_notify: false } : {}),
        ...(certNotify && +certDays ? { cert_days: +certDays } : {}),
      })
    } else if (ct === 'snmp') {
      Object.assign(c, {
        ...(snmpCommunity.trim() ? { community: snmpCommunity.trim() } : {}),
        ...(snmpOid.trim() ? { oid: snmpOid.trim() } : {}),
        ...(snmpV1 ? { snmp_version: '1' } : {}),
        ...(snmpExpect.trim() ? { expect: snmpExpect.trim() } : {}),
      })
    } else if (ct === 'dns') {
      Object.assign(c, {
        ...(dnsServer.trim() ? { dns_server: dnsServer.trim() } : {}),
        ...(dnsExpect.trim() ? { expect: dnsExpect.trim() } : {}),
        ...(dnsRecord !== 'A' ? { record: dnsRecord } : {}),
        ...(c0.dns_port ? { dns_port: c0.dns_port } : {}),
      })
    } else if (ct === 'container') {
      if (!portainerId || !containerName.trim()) throw new Error(t('sf.kies_portainer'))
      Object.assign(c, { portainer_id: portainerId, container: containerName.trim(),
        ...(c0.env != null && c0.portainer_id === portainerId ? { env: c0.env } : {}) })
    } else if (ct === 'api') {
      if (apiPath.trim()) c.path = apiPath.trim()
    }
    return c
  }

  function buildBody() {
    let config = {}
    if (configText.trim()) {
      try { config = JSON.parse(configText) } catch { throw new Error(t('sf.json_fout')) }
    }
    delete config.mac
    delete config.zabbix
    if (zabbixHosts.trim()) config.zabbix = zabbixHosts.trim()
    if (mac.trim()) {
      if (!/^([0-9a-f]{2}[:-]?){5}[0-9a-f]{2}$/i.test(mac.trim())) throw new Error(t('sf.mac_fout'))
      config.mac = mac.trim()
    }
    const check = checkType ? buildCheck() : {}
    const secrets = {}
    for (const k of removed) secrets[k] = null
    for (const row of newSecrets) if (row.key.trim() && row.value) secrets[row.key.trim()] = row.value
    return {
      group_id, name, url: url || null, icon: icon || null, description: description || null,
      type: apiId ? (apiSel?.kind || type) : type === 'rest' || !type ? 'link' : type, api_id: apiId,
      check, config, parent_id: parentId || null,
      secrets: Object.keys(secrets).length ? secrets : null,
      tags: tagsText.split(',').map((x) => x.trim().replace(/^#/, '')).filter(Boolean),
    }
  }

  async function save(e) {
    e.preventDefault()
    busy = true
    error = ''
    try {
      const body = buildBody()
      // Een ander adres of type voor een service met geheimen vraagt een recente 2FA, net als (van buitenaf) een
      // integratie met een nieuw adres, of de check stilleggen.
      if (service) await withReauth(() => api(`/services/${service.id}`, { method: 'PATCH', body }))
      else await withReauth(() => api('/services', { method: 'POST', body }))
      onsaved()
      onclose()
    } catch (err) {
      error = err.message
    } finally {
      busy = false
    }
  }

  async function del() {
    if (!(await ask(t('logrules.verwijderen', { naam: service.name }), { ok: t('alg.verwijderen'), danger: true }))) return
    error = ''
    try {
      // Een tegel met een lopende check verwijderen vraagt een recente 2FA (zoals pauzeren).
      await withReauth(() => api(`/services/${service.id}`, { method: 'DELETE' }))
    } catch (err) {
      error = err.message
      return
    }
    boom()
    onsaved()
    onclose()
  }
</script>

<Modal title={service ? `edit ${service.name}` : 'service --new'} {onclose} wide>
  <form onsubmit={save}>
    <div class="grid">
      <div>
        <label class="lbl" for="sf-name">{t('rb.naam')}</label>
        <!-- svelte-ignore a11y_autofocus -->
        <input id="sf-name" bind:value={name} maxlength="80" required autofocus />
      </div>
      <div>
        <label class="lbl" for="sf-group">{t('nsf.groep')}</label>
        <select id="sf-group" bind:value={group_id}>
          {#each groups as g (g.id)}<option value={g.id}>{g.label}</option>{/each}
        </select>
      </div>
      <div class="full">
        <label class="lbl" for="sf-url">URL</label>
        <input id="sf-url" type="url" bind:value={url} placeholder="https://proxmox50.example.com" />
      </div>
      <div class="full">
        <label class="lbl" for="sf-desc">{t('sf.omschrijving')}</label>
        <input id="sf-desc" bind:value={description} maxlength="255" />
      </div>
      <div class="full">
        <label class="lbl" for="sf-tags">Tags</label>
        <input id="sf-tags" bind:value={tagsText} placeholder={t('sf.tags_ph')} />
        <p class="hint">{@html t('sf.tags_hint')}</p>
      </div>
      <div class="full">
        <label class="lbl" for="sf-icon">{t('sf.icoon')}</label>
        <div class="row nowrap">
          <span class="prev">
            {#if preview && !iconBroken}
              <img src={preview} alt="" class:mono={iconIsMono(icon)} onerror={() => (iconBroken = true)} />
            {:else}?{/if}
          </span>
          <input id="sf-icon" bind:value={icon} placeholder={t('sf.icoon_ph')} />
        </div>
        <p class="help">
          {@html t('sf.icoon_hint')}
        </p>
      </div>
    </div>

    <details class="adv" open={!!checkType}>
      <summary>Monitoring</summary>
      <div class="grid">
        <div>
          <label class="lbl" for="sf-ct">Check</label>
          <select id="sf-ct" bind:value={checkType} onchange={() => { if (!c0.down_after) downAfter = baseDown(checkType) }}>
            <option value="">{t('alg.geen')}</option>
            {#each CHECK_GROUPS as [label, kinds]}
              <optgroup {label}>
                {#each kinds as k}<option value={k}>{CHECK_LABELS[k] || PROTOCOLS[k][0]}</option>{/each}
              </optgroup>
            {/each}
          </select>
        </div>
        <div>
          <label class="lbl" for="sf-ci">{checkType === 'push' ? t('sf.push_interval') : t('sf.interval')}</label>
          <input id="sf-ci" type="text" inputmode="numeric" bind:value={checkInterval} disabled={!checkType} />
        </div>
        {#if !['push', 'container', 'api'].includes(checkType)}
          <div class="full">
            <label class="lbl" for="sf-target">{t('sf.doel')}</label>
            <input id="sf-target" bind:value={checkTarget} disabled={!checkType}
                   placeholder={targetHint(checkType)} />
          </div>
        {/if}
      </div>
      {#if LOCAL.includes(checkType)}
        <div class="proef">
          <button type="button" class="mini" onclick={testCheck} disabled={proef?.busy}>{proef?.busy ? t('alg.bezig') : t('sf.nu_testen')}</button>
          {#if proef && !proef.busy}<span class:ok={proef.ok} class:bad={!proef.ok} role="status">{proefText(proef)}</span>{/if}
        </div>
      {/if}
      {#if ['http', 'tcp', 'ping'].includes(checkType)}
        <label class="chk"><input type="checkbox" bind:checked={direct} /> {t('sf.direct')}</label>
      {/if}
      {#if checkType === 'tcp'}
        <label class="chk"><input type="checkbox" bind:checked={tcpTls} /> {t('sf.tcp_tls')}</label>
        {#if tcpTls}
          <div class="grid">
            <div>
              <label class="lbl" for="sf-tlsname">{t('sf.tlsname')}</label>
              <input id="sf-tlsname" bind:value={tlsName} placeholder={t('sf.tlsname_ph')} />
            </div>
            <div>
              <label class="lbl" for="sf-starttls">{t('sf.starttls')}</label>
              <select id="sf-starttls" bind:value={starttls}>
                <option value="">{t('sf.meteen_tls')}</option>
                <option value="smtp">SMTP (587, 25)</option>
                <option value="imap">IMAP (143)</option>
                <option value="pop3">POP3 (110)</option>
              </select>
            </div>
          </div>
          <label class="chk"><input type="checkbox" bind:checked={checkInsecure} /> {t('sf.insecure')}</label>
          <label class="chk"><input type="checkbox" bind:checked={certNotify} /> {t('sf.cert_melding')}{#if certNotify}, {t('sf.vanaf')} <input class="certdays" type="number" min="4" max="90" placeholder="14" aria-label={t('sf.dagen_voor')} bind:value={certDays} /> {t('sf.dagen_ervoor')}{/if}</label>
        {/if}
      {/if}
      {#if checkType === 'redis' || checkType === 'mqtt'}
        <label class="chk"><input type="checkbox" bind:checked={tcpTls} /> TLS{checkType === 'mqtt' ? ` (${t('sf.mqtts')})` : ''}: {t('sf.handshake')}</label>
        {#if tcpTls}
          <label class="chk"><input type="checkbox" bind:checked={checkInsecure} /> {t('sf.insecure')}</label>
        {/if}
      {:else if checkType === 'websocket'}
        <label class="chk"><input type="checkbox" bind:checked={checkInsecure} /> {t('sf.insecure_wss')}</label>
      {/if}
      {#if PROTOCOLS[checkType]}
        <p class="help">{PROTOCOL_HELP[checkType]}</p>
        <div class="grid">
          <div>
            <label class="lbl" for="sf-to3">{t('sf.timeout')}</label>
            <input id="sf-to3" type="text" inputmode="numeric" bind:value={checkTimeout} placeholder="10" />
          </div>
        </div>
        {#if checkType === 'snmp'}
          <div class="grid">
            <div>
              <label class="lbl" for="sf-comm">Community</label>
              <input id="sf-comm" type="password" autocomplete="off" bind:value={snmpCommunity} placeholder={t('sf.community_ph')} />
            </div>
            <div>
              <label class="lbl" for="sf-oid">{t('sf.oid')}</label>
              <input id="sf-oid" bind:value={snmpOid} placeholder={t('sf.oid_ph')} />
            </div>
            <div>
              <label class="lbl" for="sf-sexp">{t('sf.verwacht_bevat')}</label>
              <input id="sf-sexp" bind:value={snmpExpect} placeholder={t('sf.bv', { x: 'Linux' })} />
            </div>
          </div>
          <label class="chk"><input type="checkbox" bind:checked={snmpV1} /> {t('sf.snmpv1')}</label>
        {/if}
      {/if}
      {#if checkType === 'http'}
        <label class="chk tls"><input type="checkbox" bind:checked={checkInsecure} /> {t('sf.insecure_http')}</label>
        <div class="grid">
          <div>
            <label class="lbl" for="sf-kw">{t('sf.woord')}</label>
            <input id="sf-kw" bind:value={keyword} placeholder={t('sf.bv', { x: 'Jellyfin' })} />
            <label class="chk"><input type="checkbox" bind:checked={keywordAbsent} disabled={!keyword.trim()} /> {t('sf.niet_staan')}</label>
            <label class="chk"><input type="checkbox" bind:checked={keywordCase} disabled={!keyword.trim()} /> {t('sf.hoofdletters')}</label>
          </div>
          <div>
            <label class="lbl" for="sf-jp">{t('sf.jsonveld')}</label>
            <div class="row nowrap">
              <input id="sf-jp" bind:value={jsonPath} placeholder={t('sf.jsonveld_ph')} />
              <input bind:value={jsonValue} placeholder="= ok" aria-label={t('sf.verwacht')} disabled={!jsonPath.trim()} />
            </div>
          </div>
          <div>
            <label class="lbl" for="sf-hn">{t('sf.header_antw')}</label>
            <div class="row nowrap">
              <input id="sf-hn" bind:value={headerName} placeholder="server" />
              <input id="sf-hv" bind:value={headerValue} placeholder={t('sf.header_ph')} aria-label={t('sf.header_bevat')} disabled={!headerName.trim()} />
            </div>
          </div>
          <div>
            <label class="lbl" for="sf-acc">{t('sf.statuscodes')}</label>
            <input id="sf-acc" bind:value={accept} placeholder={t('sf.statuscodes_ph')} />
          </div>
          <div>
            <label class="lbl" for="sf-to">{t('sf.timeout')}</label>
            <input id="sf-to" type="text" inputmode="numeric" bind:value={checkTimeout} placeholder="10" />
          </div>
        </div>
        <label class="chk"><input type="checkbox" bind:checked={followRedirects} /> {t('sf.volgen')}</label>
        <label class="chk"><input type="checkbox" bind:checked={redirectOk} /> {t('sf.redirect_ok')}</label>
        <label class="chk"><input type="checkbox" bind:checked={certNotify} /> {t('sf.cert_melding')}{#if certNotify}, {t('sf.vanaf')} <input class="certdays" type="number" min="4" max="90" placeholder="14" aria-label={t('sf.dagen_voor')} bind:value={certDays} /> {t('sf.dagen_ervoor')}{/if}</label>
        <label class="chk"><input type="checkbox" bind:checked={cacheBust} /> {@html t('sf.cachebust')}</label>
        <details class="req" bind:open={reqOpen}>
          <summary>{t('sf.verzoek')}</summary>
          <div class="grid">
            <div>
              <label class="lbl" for="sf-m">Methode</label>
              <select id="sf-m" bind:value={method}>{#each METHODS as m}<option>{m}</option>{/each}</select>
            </div>
            {#if BODY_METHODS.includes(method)}
              <div>
                <label class="lbl" for="sf-bt">{t('sf.body_als')}</label>
                <select id="sf-bt" bind:value={bodyType}><option value="json">JSON</option><option value="form">formulier</option><option value="text">tekst</option></select>
              </div>
              <div class="full">
                <label class="lbl" for="sf-body">Body</label>
                <textarea id="sf-body" bind:value={reqBody} rows="3" placeholder={'{"ping": true}'}></textarea>
              </div>
            {/if}
            <div class="full">
              <label class="lbl" for="sf-h">{t('sf.headers')}</label>
              <textarea id="sf-h" bind:value={headersText} rows="2" placeholder="Accept: application/json"></textarea>
              <p class="help">{t('sf.geen_ww')}</p>
            </div>
          </div>
        </details>
      {:else if checkType === 'dns'}
        <div class="grid">
          <div>
            <label class="lbl" for="sf-dns">{t('sf.dns_server')}</label>
            <input id="sf-dns" bind:value={dnsServer} placeholder={t('sf.dns_ph')} />
          </div>
          <div>
            <label class="lbl" for="sf-exp">{t('sf.verwacht_antw')}</label>
            <input id="sf-exp" bind:value={dnsExpect} placeholder={DNS_HINT[dnsRecord] || '192.168.40.245'} />
          </div>
          <div>
            <label class="lbl" for="sf-rec">Record</label>
            <select id="sf-rec" bind:value={dnsRecord}>
              <option value="A">A (IPv4)</option><option value="AAAA">AAAA (IPv6)</option>
              <option value="CNAME">CNAME (alias)</option><option value="MX">MX (mail)</option>
              <option value="TXT">{t('sf.txt')}</option><option value="NS">NS (nameservers)</option>
              <option value="SRV">{t('sf.srv')}</option><option value="CAA">{t('sf.caa')}</option>
              <option value="PTR">{t('sf.ptr')}</option><option value="SOA">SOA (zone)</option>
            </select>
          </div>
        </div>
      {:else if checkType === 'container'}
        <div class="grid">
          <div>
            <label class="lbl" for="sf-pt">Portainer-tegel</label>
            <select id="sf-pt" bind:value={portainerId} onchange={pickPortainer}>
              <option value={null}>{t('sf.kies')}</option>
              {#each portainers as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
            </select>
          </div>
          <div>
            <label class="lbl" for="sf-cn">Container</label>
            <input id="sf-cn" bind:value={containerName} list="sf-containers" placeholder={t('sf.bv', { x: 'jellyfin' })} autocomplete="off" />
            <datalist id="sf-containers">{#each containers as c}<option value={c.name}>{c.state}</option>{/each}</datalist>
          </div>
        </div>
        {#if !portainers.length}<p class="help">{t('sf.geen_portainer')}</p>{/if}
        {#if containersError}<p class="help">{t('sf.containers_fout', { x: containersError })}</p>{/if}
        <p class="help">{t('sf.container_help')}</p>
      {:else if checkType === 'api'}
        <div class="grid">
          <div class="full">
            <label class="lbl" for="sf-ap">{t('sf.pad')}</label>
            <input id="sf-ap" bind:value={apiPath} placeholder={t('sf.pad_ph')} />
          </div>
          <div>
            <label class="lbl" for="sf-jp2">{t('sf.jsonveld')}</label>
            <div class="row nowrap">
              <input id="sf-jp2" bind:value={jsonPath} placeholder="status" />
              <input bind:value={jsonValue} placeholder="= ok" aria-label={t('sf.verwacht')} disabled={!jsonPath.trim()} />
            </div>
          </div>
          <div>
            <label class="lbl" for="sf-to2">{t('sf.timeout')}</label>
            <input id="sf-to2" type="text" inputmode="numeric" bind:value={checkTimeout} placeholder="8" />
          </div>
        </div>
        <p class="help">{t('sf.api_help')}{#if !apiId && !integ} {t('sf.api_geen')}{/if}</p>
      {:else if checkType === 'push'}
        <p class="help">{@html t('sf.push_help')} {service ? t('sf.push_adres') : t('sf.push_eerst')}</p>
      {/if}
      {#if checkType}
        <div class="grid">
          <div>
            <label class="lbl" for="sf-da">{t('sf.down_na')}</label>
            <select id="sf-da" bind:value={downAfter}>
              {#each [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as n}<option value={n}>{t('sf.op_rij', { n })}</option>{/each}
            </select>
          </div>
          <div>
            <label class="lbl" for="sf-ri">{t('sf.retry')}</label>
            <input id="sf-ri" type="text" inputmode="numeric" bind:value={retryInterval} placeholder={t('sf.retry_ph')} disabled={checkType === 'push'} />
          </div>
          <div>
            <label class="lbl" for="sf-nm">{t('sf.melden')}</label>
            <select id="sf-nm" bind:value={notifyMode}>
              <option value="push">{t('sf.m_push')}</option>
              {#if notifyMode === 'ntfy'}<option value="ntfy">{t('sf.m_ntfy')}</option>{/if}
              <option value="centrum">{t('sf.m_centrum')}</option>
              <option value="uit">{t('sf.m_uit')}</option>
            </select>
          </div>
          <div>
            <label class="lbl" for="sf-rh">{t('sf.herinneren')}</label>
            <select id="sf-rh" bind:value={remindHours}>
              <option value={0}>{t('bk.nooit')}</option><option value={1}>{t('sf.elk_uur')}</option>
              <option value={4}>{t('sf.elke_4')}</option><option value={24}>{t('sf.elke_dag')}</option>
            </select>
          </div>
          {#if LOCAL.includes(checkType)}
            <div>
              <label class="lbl" for="sf-slow">{t('sf.traag')}</label>
              <input id="sf-slow" type="text" inputmode="numeric" bind:value={slowMs} placeholder={t('sf.leeg_nooit')} />
            </div>
          {/if}
          {#if checkType === 'ping'}
            <div>
              <label class="lbl" for="sf-pings">{t('sf.pakketten')}</label>
              <input id="sf-pings" type="number" min="1" max="10" bind:value={pingCount} />
            </div>
            <div>
              <label class="lbl" for="sf-loss">{t('sf.verlies')}</label>
              <input id="sf-loss" type="text" inputmode="numeric" bind:value={lossPct} placeholder={t('sf.leeg_x', { x: 50 })} />
            </div>
            <div>
              <label class="lbl" for="sf-psize">{t('sf.pakketgrootte')}</label>
              <input id="sf-psize" type="text" inputmode="numeric" bind:value={pingSize} placeholder={t('sf.leeg_x', { x: 56 })}
                     title={t('sf.mtu')} />
            </div>
          {/if}
        </div>
        <div class="full hook">
          <label class="lbl" for="sf-hook">{t('sf.webhook')}</label>
          <div class="row">
            <input id="sf-hook" bind:value={webhook} placeholder={t('sf.webhook_ph')} autocomplete="off" />
            <button type="button" class="mini" onclick={testWebhook} disabled={!webhook.trim() || hookTest?.busy}>{hookTest?.busy ? t('alg.bezig') : 'test'}</button>
          </div>
          {#if hookTest && !hookTest.busy}<span class:ok={hookTest.ok} class:bad={!hookTest.ok} role="status">{hookTest.ok ? '✓ aangekomen' : `✕ ${hookTest.error || 'mislukt'}`}</span>{/if}
          <p class="help">{t('sf.webhook_help')}</p>
        </div>
        {#if LOCAL.includes(checkType)}
          <label class="chk"><input type="checkbox" bind:checked={invert} /> {@html t('sf.invert')}</label>
        {/if}
        <label class="chk"><input type="checkbox" bind:checked={paused} /> {t('sf.paused')}</label>
      {/if}
      <div class="dep">
        <label class="lbl" for="sf-parent">{t('sf.parent')}</label>
        <select id="sf-parent" bind:value={parentId}>
          <option value={null}>niets</option>
          {#each parents as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
        </select>
        <p class="help">{t('sf.parent_help')}</p>
      </div>
      <div class="dep">
        <label class="lbl" for="sf-mac">{t('sf.mac')}</label>
        <input id="sf-mac" bind:value={mac} placeholder="aa:bb:cc:dd:ee:ff" autocomplete="off" />
        <p class="help">{@html t('sf.wol_help')}</p>
      </div>
      {#if (zabbix?.configured || zabbixHosts) && type !== 'zabbix'}
        <div class="dep">
          <label class="lbl" for="sf-zabbix">Zabbix-hosts</label>
          <input id="sf-zabbix" bind:value={zabbixHosts} list="sf-zabbix-hosts" placeholder={t('sf.zbx_ph')} autocomplete="off" />
          <datalist id="sf-zabbix-hosts">{#each zabbix?.hosts || [] as h}<option value={h}></option>{/each}</datalist>
          <p class="help">{@html t('sf.zbx_help')}</p>
        </div>
      {/if}
      {#if checkType}
        <p class="help">{t('sf.down_na_x', { n: downAfter })}{Number(retryInterval) ? `; ${t('sf.retry_x', { n: retryInterval })}` : ''}. {t('sf.https_cert')}</p>
      {/if}
    </details>

    <details class="adv" open={type !== 'link' || secretKeys.length > 0 || !!apiId}>
      <summary>{t('sf.integratie')}</summary>
      <div class="grid">
        <div class="full">
          <label class="lbl" for="sf-api">{t('sf.api_lbl')}</label>
          <select id="sf-api" bind:value={apiId}>
            <option value={null}>{t('sf.api_geen_opt')}</option>
            {#each apiCats as [cat, list] (cat)}
              <optgroup label={cat}>{#each list as a (a.id)}<option value={a.id}>{a.name} · {a.kind_label}</option>{/each}</optgroup>
            {/each}
          </select>
          {#if apiSel}
            <p class="help">{t('sf.api_van')} <b>{apiSel.name}</b> ({apiSel.url}). {@html t('sf.api_aanvullen')}</p>
          {:else}
            <p class="help">{@html t('sf.api_stel')}</p>
          {/if}
        </div>
        {#if !apiId}
        <div class="full">
          <label class="lbl" for="sf-type">Type</label>
          <input id="sf-type" bind:value={type} list="sf-types" />
          <datalist id="sf-types">
            <option value="link">{t('sf.link')}</option>
            {#each integrations as i}<option value={i.name}>{i.label}</option>{/each}
          </datalist>
          {#if integ}
            <div class="help ihelp">
              <b>{integ.label}</b>, {t('sf.instellingen_k')}:
              {#each Object.entries(integ.config) as [k, v]}<div><code>{k}</code> {v}</div>{/each}
              {t('sf.geheimen_k')}:
              {#each Object.entries(integ.secrets) as [k, v]}<div><code>{k}</code> {v}</div>{/each}
            </div>
          {:else if type && type !== 'link'}
            <p class="help">{t('sf.geen_integ')}</p>
          {/if}
        </div>
        {/if}
        <div class="full">
          <label class="lbl" for="sf-config">{t('sf.config')}</label>
          <textarea id="sf-config" bind:value={configText} placeholder={'{\n  "url": "https://192.168.40.50:8006",\n  "node": "pve50"\n}'}></textarea>
        </div>
      </div>
      {#if !apiId}
      <span class="lbl">{t('sf.geheimen')}</span>
      {#each secretKeys as k (k)}
        <div class="row secret">
          <code class:gone={removed.includes(k)}>{k} = ••••••</code>
          {#if removed.includes(k)}
            <button type="button" class="mini" onclick={() => (removed = removed.filter((x) => x !== k))}>{t('sf.herstel')}</button>
          {:else}
            <button type="button" class="mini x" onclick={() => (removed = [...removed, k])}>{t('sf.wis')}</button>
          {/if}
        </div>
      {/each}
      {#each newSecrets as row, i}
        <div class="row nowrap secret">
          <input bind:value={row.key} placeholder={t('sf.geheim_naam_ph')} />
          <input type="password" bind:value={row.value} placeholder={t('sf.waarde')} autocomplete="new-password" />
          <button type="button" class="mini x" onclick={() => newSecrets.splice(i, 1)}>✕</button>
        </div>
      {/each}
      <button type="button" class="mini" onclick={() => newSecrets.push({ key: '', value: '' })}>+ {t('sf.geheim')}</button>
      {/if}
    </details>

    <p class="err">{error}</p>
    <div class="row">
      <button class="btn" disabled={busy}>{t('wg.opslaan')}</button>
      <button type="button" class="btn alt" onclick={onclose}>{t('ace.annuleren')}</button>
      {#if service}<button type="button" class="btn alt danger right" onclick={del}>{t('alg.verwijderen')}</button>{/if}
    </div>
  </form>
</Modal>

<style>
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 14px }
  .full { grid-column: 1 / -1 }
  .nowrap { flex-wrap: nowrap }
  .prev {
    width: 40px; height: 40px; flex: none; display: grid; place-items: center; border-radius: 8px;
    background: rgba(255, 255, 255, .06); color: var(--muted)
  }
  .prev img { max-width: 30px; max-height: 30px }
  .prev img.mono { filter: invert(.85) }
  .help { margin: 6px 0 0; font-size: 11.5px; color: var(--muted); line-height: 1.5 }
  .adv { margin-top: 16px; border: 1px solid var(--line); border-radius: 12px; background: rgba(255, 255, 255, .03); padding: 0 14px 14px }
  .adv summary { cursor: pointer; padding: 12px 0 0; color: var(--text); list-style: none }
  .adv summary::before { content: "▸ "; color: var(--dim) }
  .adv[open] summary::before { content: "▾ " }
  .secret { margin-bottom: 6px }
  .tls { margin-top: 10px }
  .req { margin-top: 8px }
  .req summary { cursor: pointer; color: var(--muted); font-size: 12.5px }
  .dep { margin-top: 10px }
  .ihelp div { padding-left: 10px }
  .ihelp code { color: #d6e6ff }
  .secret code { font-size: 12.5px; color: #d6e6ff }
  .secret code.gone { text-decoration: line-through; color: var(--dim) }
  .right { margin-left: auto }
  @media (max-width: 560px) { .grid { grid-template-columns: 1fr } }
  .proef { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; margin: 6px 0; font-size: 12.5px }
  .proef .ok { color: var(--ok) }
  .proef .bad { color: var(--err); overflow-wrap: anywhere }
  .hook { margin: 8px 0 }
  .hook .row { display: flex; gap: 8px; align-items: center }
  .hook .row input { flex: 1; min-width: 0 }
  .hook .ok { color: var(--ok); font-size: 12.5px }
  .hook .bad { color: var(--err); font-size: 12.5px; overflow-wrap: anywhere }
  .certdays { width: 4.5em; display: inline-block; padding: 2px 4px; margin: 0 2px; }
</style>
