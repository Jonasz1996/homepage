<script>
  import { copyText } from './copy.js'
  import { storm } from './fx.js'
  import { untrack } from 'svelte'
  import { api, poll, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dash } from './dash.svelte.js'
  import IntegrationPanel from './IntegrationPanel.svelte'
  import LatencyChart from './LatencyChart.svelte'
  import Modal from './Modal.svelte'
  import Notes from './Notes.svelte'
  import RestoreTest from './RestoreTest.svelte'
  import Tabs from './Tabs.svelte'
  import { inZone, nsDomain } from './nieuweservice.js'
  import ZabbixPanel from './ZabbixPanel.svelte'
  import HealRules from './HealRules.svelte'
  import Incidents from './Incidents.svelte'
  import Maintenance from './Maintenance.svelte'
  import PushMonitor from './PushMonitor.svelte'

  // Mini dashboard van één service: gegevens van de integratie en de monitoring-historiek.
  let { service, groups = [], onclose, onedit, onchanged, onterminal, onfiles = null, oncleanup = null } = $props()
  let copied = $state(false)
  async function copyUrl() {
    copied = await copyText(service.url)
    if (copied) setTimeout(() => (copied = false), 1500)
  }

  // "opruimen…" alleen voor een tegel op <naam>.<domein> (het domein van een nieuwe service, zonder call naar buiten).
  let domain = $state(null)
  nsDomain().then((d) => (domain = d.domain)).catch(() => {})

  // SSH-hosts die aan deze service gekoppeld zijn: knop om meteen een terminal te openen.
  let sshHosts = $state([])
  api('/ssh/hosts').then((hs) => (sshHosts = hs.filter((h) => h.service_id === service.id))).catch(() => {})

  // Laatste gebeurtenissen van deze service op de tijdlijn (storingen, herstarts, updates, acties).
  let events = $state([])
  api(`/timeline?service_id=${untrack(() => service.id)}&limit=8`).then((r) => (events = r.items)).catch(() => {})

  let wolMsg = $state('')
  async function wake() {
    if (!(await ask(`${service.name} wekken met Wake-on-LAN?`, { ok: 'Wekken' }))) return
    try {
      wolMsg = '✓ ' + (await withReauth(() => api(`/services/${service.id}/wol`, { method: 'POST' }))).message
      storm()
    } catch (e) { wolMsg = '✕ ' + e.message }
  }

  const RANGES = ['1h', '24h', '7d', '30d', '1y']
  const RANGE_TABS = RANGES.map((r) => ({ key: r, label: r }))
  let range = $state('24h')
  let data = $state(null)
  let error = $state('')

  async function load() {
    const r = range
    try {
      const d = await api(`/services/${service.id}/history?range=${r}`)
      if (r !== range) return // intussen een andere periode gekozen
      data = d
      error = ''
    } catch (e) {
      error = e.message
    }
  }

  // Hoe vaak de grafiek opnieuw laadt: bij 1 u en 24 u elke 30 s. Een week, een maand of een jaar (tijdvakken van een
  // uur tot een dag) verandert nauwelijks per halve minuut. De status van nu en de laatste checks blijven wel elke 30 s
  // vers (loadNow): het venster ligt over de tegel.
  const REFRESH = { '1h': 30000, '24h': 30000, '7d': 300000, '30d': 600000, '1y': 600000 }

  $effect(() => {
    range
    load()
  })

  $effect(() => poll(load, REFRESH[range]))

  async function loadNow() {
    const r = range
    if (REFRESH[r] <= 30000 || !data) return
    try {
      const d = await api(`/services/${service.id}/history?range=${r}&live=true`)
      if (r === range && data) data = { ...data, state: d.state, recent: d.recent }
    } catch {
      // De volgende keer opnieuw; wat er staat, blijft staan.
    }
  }

  $effect(() => poll(loadNow, 30000))

  const pct = (v) => (v == null ? '—' : `${(Math.floor(v * 1000) / 10).toFixed(1)}%`)
  const ms = (v) => (v == null ? '—' : v < 10 ? `${v.toFixed(1)} ms` : `${Math.round(v)} ms`)
  const when = (ts) => new Date(ts).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' })
  const hhmm = (ts) => (ts ? new Date(ts).toLocaleTimeString('nl-BE', { hour: '2-digit', minute: '2-digit' }) : '?')
  function ago(ts) {
    const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000)
    if (m < 60) return `${m} min`
    if (m < 48 * 60) return `${Math.floor(m / 60)} u ${m % 60} min`
    return `${Math.floor(m / 1440)} dagen`
  }
  const dur = (a, b) => {
    const m = Math.round((new Date(b) - new Date(a)) / 60000)
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)} u ${m % 60} min`
  }
  const statusText = { up: 'bereikbaar', down: 'down', unknown: 'onbekend' }

  let maintUntil = $state(untrack(() => service.maintenance_until))
  let maintActive = $derived(maintUntil && new Date(maintUntil) > new Date())
  // Onderhoud zet de meldingen (ook van wat ervan afhangt) en zelfherstel uit: beginnen of verlengen vraagt je 2FA,
  // stoppen niet.
  let maintMsg = $state('')
  async function maintenance(minutes) {
    try {
      const r = await withReauth(() => api(`/services/${service.id}/maintenance`, { method: 'POST', body: { minutes } }))
      maintUntil = r.maintenance_until
      maintMsg = ''
      onchanged?.()
    } catch (e) { maintMsg = '✕ ' + e.message }
  }
  // Pauzeren: de check loopt niet en meldt niets. Stilzetten vraagt je 2FA (wie je sessie steelt, zet zo niets stil).
  let paused = $state(untrack(() => !!service.check?.paused))
  let pauseMsg = $state('')
  async function setPaused(on) {
    if (on && !(await ask(`De check van ${service.name} pauzeren? Zolang hij gepauzeerd is, merkt het dashboard niet als dit uitvalt.`, { ok: 'Pauzeren', danger: true }))) return
    try {
      await withReauth(() => api(`/services/${service.id}/pause`, { method: 'POST', body: { paused: on } }))
      paused = on
      pauseMsg = ''
      onchanged?.()
      load()
    } catch (e) { pauseMsg = '✕ ' + e.message }
  }
  let doubt = $derived(data?.state?.status === 'up' && data?.state?.fail_count > 0)
  const PERIODS = [['24h', '24 u'], ['7d', '7 d'], ['30d', '30 d'], ['1y', '1 jaar']]
  let certDays = $derived(data?.state?.cert_expires_at ? Math.floor((new Date(data.state.cert_expires_at) - Date.now()) / 86400000) : null)

  // Ronde 10 nr. 2: zelfde check, groep en instellingen, met "(kopie)" achter de naam; zonder push-adres of geschiedenis.
  async function duplicate() {
    try {
      await withReauth(() => api(`/services/${service.id}/duplicate`, { method: 'POST' }))
      pauseMsg = ''
      onchanged?.()
      onclose()
    } catch (e) { pauseMsg = '✕ ' + e.message }
  }

  // Een tegel uit ClusterForge verbergen (ronde 1 nr. 7): weg, en de sync maakt hem niet opnieuw.
  const cfManaged = $derived(service.config?.managed_by === 'clusterforge' || !!(service.config?.cf_key && service.config?.cf_api))
  async function hideCf() {
    const ok = await ask(`${service.name} weghalen? ClusterForge kent hem nog, dus de sync zou hem terugzetten: hij blijft verborgen tot je hem terugzet in API-beheer of Tegels opruimen.`,
      { title: 'verbergen', ok: 'Verbergen', danger: true })
    if (!ok) return
    try {
      await withReauth(() => api('/opruimen', { method: 'POST', body: { ids: [service.id] } }))
      onchanged?.()
      onclose()
    } catch (e) { pauseMsg = e.message }
  }
</script>

<Modal title={`stat ${service.name.toLowerCase()}`} {onclose} wide>
  <div class="top">
    <div>
      <h3>{service.name}</h3>
      {#if service.url}<a class="url" href={service.url} target="_blank" rel="noopener noreferrer">{service.url}</a>
        <!-- Ronde 30 nr. 5: het adres kopiëren, zonder het eerst te selecteren. -->
        <button class="mini" aria-label="Adres kopiëren" onclick={copyUrl}>{copied ? '✓' : 'kopieer'}</button>{/if}
      {#if service.tags?.length}
        <div class="tags" title="Zoek met #tag in de zoekbalk (Ctrl+K)">
          {#each service.tags as t (t)}
            {#if dash.viewer}<span class="tag">#{t}</span>
            {:else}<button class="tag" onclick={() => window.dispatchEvent(new CustomEvent('hp-zoek', { detail: `#${t} ` }))}
                           title="Alle tegels met #{t}">#{t}</button>{/if}
          {/each}
        </div>
      {/if}
    </div>
    <div class="row">
      {#each sshHosts as h (h.id)}
        <button class="mini" onclick={() => onterminal?.(h.id)} title="{h.username}@{h.host}">&gt;_ {h.name}</button>
        {#if onfiles}<button class="mini" onclick={() => onfiles(h.id)} title="Bestanden op {h.name} (zoals WinSCP)">📁</button>{/if}
      {/each}
      {#if service.config?.mac}<button class="mini" onclick={wake} title="Wake-on-LAN naar {service.config.mac}">⏻ wekken</button>{/if}
      {#if service.check?.type}
        <button class="mini" onclick={() => setPaused(!paused)} title={paused ? 'De check weer laten lopen' : 'Check tijdelijk stilzetten'}>{paused ? '▶ hervatten' : '⏸ pauzeren'}</button>
      {/if}
      <!-- Met de pauze zoals ze nu is: anders zet bewaren een net gepauzeerde check stil weer aan (of omgekeerd). -->
      <button class="mini" onclick={() => dash.toggleFav(service.id)} aria-pressed={dash.favs.includes(service.id)}
              title="Favorieten staan bovenaan elke pagina">{dash.favs.includes(service.id) ? '★ favoriet' : '☆ favoriet'}</button>
      <button class="mini" onclick={() => onedit(service.check?.type ? { ...service, check: { ...service.check, paused: paused || undefined } } : service)}>✎ bewerken</button>
      <button class="mini" onclick={duplicate} title="Een kopie in dezelfde groep: zelfde check en instellingen, zonder push-adres of geschiedenis">⧉ dupliceren</button>
      {#if cfManaged}
        <button class="mini" onclick={hideCf} title="Weg van het dashboard, en de ClusterForge-sync maakt hem niet opnieuw (terug te zetten in API-beheer of Tegels opruimen)">verbergen</button>
      {/if}
      {#if oncleanup && inZone(service.url, domain)}
        <button class="mini" onclick={() => oncleanup(service)} title="proxy host, DNS, tegel en eventueel de back-up weghalen">opruimen…</button>
      {/if}
    </div>
  </div>
  {#if wolMsg}<p class="wol" class:e={wolMsg.startsWith('✕')}>{wolMsg}</p>{/if}
  {#if pauseMsg}<p class="wol e">{pauseMsg}</p>{/if}

  <div class="maint">
    {#if maintActive}
      <span class="on">onderhoud tot {when(maintUntil)}</span>
      <button class="mini" onclick={() => maintenance(0)}>onderhoud stoppen</button>
    {:else}
      <span class="lbl">onderhoud</span>
      {#each [[30, '30 min'], [60, '1 u'], [240, '4 u'], [1440, '1 dag']] as [m, l]}
        <button class="mini" onclick={() => maintenance(m)}>{l}</button>
      {/each}
    {/if}
  </div>
  {#if maintMsg}<p class="wol e">{maintMsg}</p>{/if}

  <Maintenance {service} />
  {#if service.check?.type}<Incidents {service} down={data?.state?.status === 'down'} />{/if}

  {#if service.type !== 'zabbix'}<ZabbixPanel {service} />{/if}
  {#if service.type === 'pbs'}<RestoreTest />{/if}
  <Notes {service} {onchanged} />

  {#if service.type && service.type !== 'link'}
    <IntegrationPanel {service} {groups} {onchanged} />
  {/if}

  {#if service.check?.type === 'push'}<PushMonitor {service} />{/if}

  <!-- Check van buitenaf: ook voor een tegel zonder check van thuis uit. -->
  {#if dash.status[String(service.id)]?.vanbuiten}
    {@const b = dash.status[String(service.id)].vanbuiten}
    <p class="hint" class:warn={b.status === 'down'}>Van buitenaf: {b.status === 'down' ? `onbereikbaar sinds ${hhmm(b.since)}` : b.status === 'up' ? 'bereikbaar' : 'wacht op een check'}{b.why ? ` · ${b.why}` : ''}{b.note ? ` · ${b.note}` : ''}{b.at ? ` · laatst ${ago(b.at)} geleden` : ''}{b.colo ? ` vanuit ${b.colo}` : ''}.
      <button class="mini" onclick={() => dash.open('network', { tab: 'buitencheck' })}>check van buitenaf</button></p>
  {/if}

  {#if !service.check?.type}
    <p class="hint">Voor deze service staat nog geen monitoring aan. Kies onder <b>bewerken → Monitoring</b> een check.</p>
  {:else}
    {#if paused}<p class="hint warn">De check staat gepauzeerd: het dashboard kijkt niet en meldt niets. <button class="mini" onclick={() => setPaused(false)}>▶ hervatten</button></p>{/if}
    {#if data?.state?.stale}<p class="hint warn">Er komt geen resultaat meer binnen van deze check. Kijk in <b>Infrastructuur → Gezondheid → homepage</b> of de worker nog loopt.</p>{/if}
    {#if data?.state?.redirected_to}
      <p class="hint">Deze pagina verwijst door naar <b>{data.state.redirected_to}</b>{service.check.redirect_ok ? ' (zo ingesteld: telt als gezond)' : ', dus de check ziet de loginpagina en niet de app, en staat down. Check een pad zonder login (bv. /api/health), gebruik de check "API van de tegel", of vink in bewerken "doorverwijzing naar een andere host is gezond" aan'}.</p>
    {/if}
    {#if data?.state?.note}<p class="hint">Gezond, met een kanttekening: <b>{data.state.note}</b>. Het adres is een privé-IP met een eigen certificaat; de browser vraagt er een uitzondering voor.</p>{/if}
    {#if service.config?.cf_kwijt}<p class="hint warn">Bron kwijt sinds {service.config.cf_kwijt}: ClusterForge kent deze app niet meer, maar het adres antwoordt nog. Daarom staat hij niet in het archief. Verwijder de tegel zelf als hij weg mag.</p>{/if}
    <p class="err">{error}</p>
    {#if data}
      <div class="kgrid">
        <div class="kpi {doubt ? 'doubt' : data.state?.status || 'unknown'}">
          <small>status</small>
          <b>{doubt ? `twijfel ${data.state.fail_count}/${data.state.down_after || 3}` : statusText[data.state?.status || 'unknown']}</b>
          {#if data.state}<small>sinds {ago(data.state.since)}</small>{/if}
        </div>
        <div class="kpi">
          <small>latency nu</small>
          <b>{ms(data.state?.latency_ms)}</b>
          <small>{service.check.type} {service.check.target || ''}</small>
        </div>
        <div class="kpi" class:bad={data.uptime != null && data.uptime < 0.99}>
          <small>uptime {range}</small>
          <b>{pct(data.uptime)}</b>
          <small>{data.checks} checks</small>
        </div>
        {#if certDays !== null}
          <div class="kpi" class:bad={certDays <= (service.check?.cert_days || 14)} title="Oranje vanaf {service.check?.cert_days || 14} dagen (instelbaar per check)">
            <small>certificaat</small>
            <b>{certDays} dagen</b>
            <small>tot {when(data.state.cert_expires_at)}</small>
          </div>
        {/if}
        <div class="kpi" class:bad={data.outages.length > 0}>
          <small>verstoringen {range}</small>
          <b>{data.outages.length}</b>
          <small>{data.state?.last_error || 'geen fout bij laatste check'}</small>
        </div>
      </div>

      {#if data.webhook_error}
        <p class="route warn" role="status">De webhook van deze check lukt niet sinds {when(data.webhook_error.sinds || data.webhook_error.op)}: {data.webhook_error.fout}</p>
      {/if}
      {#if data.route}
        <p class="route" class:warn={!!data.route.blocked}>
          {data.route.direct ? `De check gaat rechtstreeks naar ${data.route.to}, zonder DNS.`
            : data.route.npm ? `De check gaat via NPM op ${data.route.npm}, zonder DNS. Niet rechtstreeks: ${data.route.why}`
            : `De check gaat via de naam: ${data.route.why}`}
        </p>
      {/if}

      {#if data.uptime_all}
        <div class="upall">
          <span class="lbl">uptime</span>
          {#each PERIODS as [k, l]}
            <span class:bad={data.uptime_all[k] != null && data.uptime_all[k] < 0.99}><i>{l}</i> {pct(data.uptime_all[k])}{#if data.latency_all?.[k] != null}<small title="gemiddelde responstijd, buiten onderhoud"> · {Math.round(data.latency_all[k])} ms</small>{/if}</span>
          {/each}
        </div>
      {/if}

      <div class="rng"><Tabs items={RANGE_TABS} bind:value={range} label="Periode" />
        {#if !dash.viewer}<a class="mini csv" href="/api/services/{service.id}/history.csv?range={range === '1y' ? '30d' : range}" download
           title="De losse checks van deze periode (hoogstens 30 dagen) als CSV, voor een rekenblad">CSV</a>{/if}</div>
      <span class="lbl">Latency (ms) en uptime</span>
      <LatencyChart points={data.points} bucketSeconds={data.bucket_seconds} />

      {#if data.outages.length}
        <span class="lbl">Verstoringen</span>
        <table class="tbl">
          <thead><tr><th>begin</th><th>duur (ongeveer)</th><th>gelukt</th></tr></thead>
          <tbody>
            {#each data.outages as o}
              <tr><td>{when(o.start)}</td><td>{dur(o.start, o.end)}</td><td class="e">{pct(o.worst)}</td></tr>
            {/each}
          </tbody>
        </table>
      {/if}

      {#if events.length}
        <span class="lbl">Gebeurtenissen</span>
        <table class="tbl ev">
          <tbody>
            {#each events as ev (ev.id)}
              <tr><td>{when(ev.ts)}</td><td class={ev.level === 'err' ? 'e' : ev.level === 'ok' ? 'o' : ''}>{ev.title}</td></tr>
            {/each}
          </tbody>
        </table>
      {/if}

      {#if service.check?.type}<HealRules {service} />{/if}

      <span class="lbl">Laatste checks</span>
      <table class="tbl">
        <thead><tr><th>tijd</th><th>resultaat</th><th>latency</th><th>details</th></tr></thead>
        <tbody>
          {#each data.recent as r}
            <tr>
              <td>{when(r.ts)}</td>
              <td class={r.ok ? 'o' : 'e'}>{r.ok ? 'ok' : 'fout'}{r.maintenance ? ' (onderhoud)' : ''}</td>
              <td>{ms(r.latency_ms)}</td>
              <td>{r.status_code ?? ''} {r.error ?? ''}</td>
            </tr>
          {:else}
            <tr><td colspan="4" class="m">Nog geen checks uitgevoerd. De worker start ze binnen een minuut.</td></tr>
          {/each}
        </tbody>
      </table>
    {/if}
  {/if}
</Modal>

<style>
  .maint { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 0 0 12px }
  .wol { font-size: 12px; color: var(--ok); margin: 0 0 8px }
  .wol.e { color: var(--err) }
  .ev td:first-child { width: 150px; white-space: nowrap }
  .maint .lbl { margin: 0 4px 0 0 }
  .maint .on { color: var(--mid); font-size: 12.5px }
  .top { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 10px }
  .url { color: var(--muted); font-size: 12.5px; word-break: break-all }
  .tags { display: flex; gap: 4px; flex-wrap: wrap; margin-top: 4px }
  .tag { font-size: 11px; padding: 1px 7px; border-radius: 999px; background: var(--fill); border: 1px solid rgba(255, 255, 255, .12); color: var(--muted); font-family: inherit }
  button.tag { cursor: pointer }
  button.tag:hover { color: var(--text-h); border-color: var(--line-2) }
  .kgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 8px; margin-top: 8px }
  .kpi { padding: 10px 12px; border-radius: 10px; background: var(--fill); border: 1px solid rgba(255, 255, 255, .08) }
  .kpi b { display: block; font-size: 18px; color: var(--text-h); margin: 2px 0 }
  .kpi small { display: block; color: var(--muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .kpi.up { border-color: rgba(143, 214, 164, .5) }
  .kpi.up b { color: var(--ok) }
  .kpi.down, .kpi.bad { border-color: var(--err) }
  .kpi.doubt { border-color: var(--mid) }
  .kpi.doubt b { color: var(--mid) }
  .upall { display: flex; gap: 6px 16px; flex-wrap: wrap; align-items: baseline; margin-top: 10px; font-size: 13px; color: var(--text-h) }
  .upall .lbl { margin: 0 }
  .upall i { font-style: normal; color: var(--muted); font-size: 11.5px; margin-right: 2px }
  .upall .bad { color: var(--err) }
  .upall small { color: var(--muted); font-size: 11.5px }
  .hint.warn { color: var(--mid) }
  .route { margin: 8px 0 0; font-size: 12px; color: var(--muted) }
  .route.warn { color: var(--mid) }
  .kpi.down b, .kpi.bad b { color: var(--err) }
  .rng { margin-top: 16px }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 6px }
  .tbl th { text-align: left; color: var(--muted); font-weight: 400; font-size: 11.5px; padding: 5px 6px; border-bottom: 1px solid rgba(255, 255, 255, .1) }
  .tbl td { padding: 5px 6px; border-bottom: 1px solid rgba(255, 255, 255, .05); vertical-align: top; word-break: break-word }
  .tbl tr:hover td { background: rgba(255, 255, 255, .04) }
  .o { color: var(--ok) }
  .e { color: var(--err) }
  .m { color: var(--muted) }
  .csv { margin-left: .5rem; text-decoration: none }
</style>
