<script>
  import Backups from './Backups.svelte'
  import Cluster from './Cluster.svelte'
  import SecurityCheck from './SecurityCheck.svelte'
  import ProefPlan from './ProefPlan.svelte'
  import Tabs from './Tabs.svelte'
  import Window from './Window.svelte'
  import { onMount, untrack } from 'svelte'
  import { api, poll, withReauth } from './api.js'
  import { rel } from './cronfmt.js'
  import { ask } from './dialog.svelte.js'
  import { bytes } from './format.js'
  import { dash } from './dash.svelte.js'
  import { dateLocale, t } from './i18n.js'

  // Gezondheid van de hardware en van de homepage zelf: schijven (SMART, ZFS), temperaturen en throttling,
  // vergeten snapshots, vervaldatum van domeinen, en of de worker, de back-up en de kopie buiten de container in orde zijn.
  let { open = false, initial = null, onclose, onfix } = $props()

  let data = $state(null)
  let error = $state('')
  let tab = $state('schijven')
  let now = $state(Date.now())
  let hours = $state(24)
  let temps = $state(null)
  let form = $state(null)
  let saving = $state(false)
  let note = $state('')
  let pass = $state('')
  let pass2 = $state('')
  let busy = $state('')
  let snapProef = $state(null)
  let proefBusy = $state('')

  async function load() {
    try {
      data = await api('/health')
      error = ''
      if (!form) form = JSON.parse(JSON.stringify(data.settings))
    } catch (e) { error = e.message }
  }
  async function loadTemps() {
    try { temps = await api(`/health/temps?hours=${hours}`) } catch (e) { error = e.message }
  }
  async function scan(what) {
    try {
      await api(`/health/scan/${what}`, { method: 'POST' })
      await load()
    } catch (e) { error = e.message }
  }

  $effect(() => { if (open) untrack(load) })
  $effect(() => { if (initial?.tab) untrack(() => (tab = initial.tab)) })
  $effect(() => { if (open && tab === 'temperatuur') { hours; untrack(loadTemps) } })

  onMount(() => {
    const a = poll(() => open && load(), 30000)
    const b = poll(() => open && data?.running?.length && load(), 3000)
    const c = poll(() => (now = Date.now()), 20000)
    return () => { a(); b(); c() }
  })

  // De klok van de browser kan iets achterlopen op die van de server: nooit "zo meteen" voor iets dat al gebeurde.
  const ago = (ts) => rel(ts, Math.max(now, Date.parse(ts)))
  const LEVEL = { ok: t('exp.f_ok'), warn: t('hl.opletten'), err: t('bk.probleem'), unknown: t('sd.onbekend') }
  // Waarom de syslog-ontvanger regels niet bewaarde (AppState "syslog", loss.why).
  const LOSS = { vol: t('hl.loss_vol'), geweigerd: t('hl.loss_geweigerd'), gestopt: t('hl.loss_gestopt') }
  const num = (n) => (n ?? 0).toLocaleString(dateLocale())
  const age = (h) => h == null ? '—' : h >= 8760 ? t('hl.jaar', { n: (h / 8760).toFixed(1) }) : h >= 720 ? t('hl.maanden', { n: Math.round(h / 720) }) : t('hist.dagen', { n: Math.round(h / 24) })
  const day = (s) => s ? new Date(s).toLocaleDateString(dateLocale(), { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
  const behind = (h) => h < 48 ? t('hl.uur', { n: h }) : t('hist.dagen', { n: Math.floor(h / 24) })
  let running = $derived(new Set(data?.running || []))
  let hosts = $derived(data?.hardware?.hosts || [])
  let snaps = $derived(data?.snapshots?.items || [])
  let oldSnaps = $derived(snaps.filter((s) => (s.age_days || 0) >= (data?.settings?.snapshot_days || 14)))
  let sc = $derived(data?.selfcheck || {})
  let rx = $derived(data?.syslog)
  let rt = $derived(sc.restore || {})
  let rtTables = $derived(Object.entries(rt.tables || {}))
  let s = $derived(data?.summary)
  // Tabbladen met een teller: oranje opletten, rood probleem.
  const problems = (x) => (x?.err + x?.warn) || 0
  let tabs = $derived([
    { key: 'schijven', label: t('hl.tab_schijven') },
    { key: 'temperatuur', label: t('hl.tab_temp') },
    { key: 'snapshots', label: 'snapshots', count: s?.old_snapshots, level: 'warn' },
    { key: 'domeinen', label: t('hl.tab_domeinen'), count: s?.domains_soon, level: 'warn' },
    { key: 'cluster', label: 'cluster', count: problems(s?.cluster), level: s?.cluster?.err ? 'err' : 'warn' },
    { key: 'backups', label: t('bk.backups'), count: problems(s?.backups) && (s.backups.err || s.backups.warn), level: s?.backups?.err ? 'err' : 'warn' },
    { key: 'homepage', label: t('hl.tab_zelf'), count: s?.problems?.length, level: 'err' },
    { key: 'beveiliging', label: t('sl.beveiliging').toLowerCase() },
  ])

  // Ronde 32 nr. 3: een node die weg is uit het cluster, meteen uit de tabel halen.
  async function forgetNode(n) {
    if (!(await ask(t('hl.vergeten_vraag', { naam: n.name }), { ok: t('hl.vergeten') }))) return
    try {
      await withReauth(() => api(`/health/nodes/${encodeURIComponent(n.name)}`, { method: 'DELETE' }))
      await load()
    } catch (e) { error = e.message }
  }

  async function delSnap(x) {
    if (!(await ask(t('hl.snap_vraag', { naam: x.name, gast: x.guest, id: x.vmid }), { ok: t('alg.verwijderen'), danger: true }))) return
    busy = `${x.vmid}/${x.name}`
    try {
      await withReauth(() => api('/health/snapshots/delete', { method: 'POST', body: { service_id: x.service_id, node: x.node, type: x.type, vmid: x.vmid, name: x.name } }))
      if (snapProef?.key === snapKey(x)) snapProef = null
      await load()
    } catch (e) { error = e.message } finally { busy = '' }
  }
  // Proef: wat verwijderen zou doen (bestaat ze nog, RAM, snapshots erna, rechten), zonder iets te verwijderen.
  const snapKey = (x) => `${x.node}/${x.vmid}/${x.name}`
  async function proefSnap(x) {
    if (snapProef?.key === snapKey(x)) { snapProef = null; return }
    proefBusy = snapKey(x)
    try {
      const plan = await api('/health/snapshots/proef', { method: 'POST', body: { service_id: x.service_id, node: x.node, type: x.type, vmid: x.vmid, name: x.name } })
      snapProef = { key: snapKey(x), plan }
    } catch (e) { error = e.message } finally { proefBusy = '' }
  }

  async function save() {
    saving = true
    note = ''
    try {
      const body = { ...form, domains: form.domains.filter((d) => d.name.trim()).map((d) => ({ name: d.name.trim(), expires: d.expires || null })) }
      form = await api('/health/settings', { method: 'PUT', body })
      note = t('cfg.bewaard')
      await load()
      if (body.domains.length) scan('domains')
    } catch (e) { note = e.message } finally { saving = false }
  }

  async function setKey() {
    if (pass !== pass2) { note = t('hl.verschillen'); return }
    try {
      await withReauth(() => api('/health/offsite-key', { method: 'PUT', body: { passphrase: pass } }))
      pass = pass2 = ''
      note = t('hl.versleuteld')
      await load()
      scan('selfcheck')
    } catch (e) { note = e.message }
  }

  // --- temperatuurgrafiek ---
  const W = 900, Hh = 220, PAD = 34
  const COLORS = ['#8fd6a4', '#a9c7ff', '#f0b46b', '#e58fb8', '#c7a9ff', '#7fd8d8', '#e6d27a', '#ff8f7a']
  let chart = $derived.by(() => {
    if (!temps?.series?.length) return null
    const names = Object.fromEntries(hosts.map((h) => [h.key, h.name]))
    const disks = Object.fromEntries(hosts.flatMap((h) => (h.disks || []).map((d) => [d.key, d.model || d.dev])))
    const lines = temps.series.map((x, i) => ({
      ...x, color: COLORS[i % COLORS.length],
      label: `${names[x.target] || x.target} · ${x.sensor === 'cpu' ? 'cpu' : disks[x.sensor.slice(5)] || 'schijf'}`,
    }))
    const all = lines.flatMap((l) => l.points)
    const t0 = Math.min(...all.map((p) => p[0])), t1 = Math.max(...all.map((p) => p[0]), t0 + 1)
    const lo = Math.floor(Math.min(...all.map((p) => p[1]), 30) / 10) * 10
    const hi = Math.ceil(Math.max(...all.map((p) => p[1]), (data?.settings?.cpu_warn || 85) + 5) / 10) * 10
    const x = (ts) => PAD + (ts - t0) / (t1 - t0) * (W - PAD - 8)
    const y = (v) => 8 + (hi - v) / (hi - lo) * (Hh - 30)
    const ticks = []
    for (let v = lo; v <= hi; v += 10) ticks.push(v)
    return { lines: lines.map((l) => ({ ...l, d: l.points.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('') })),
             ticks, y, t0, t1, warn: y(data?.settings?.cpu_warn || 85), dwarn: y(data?.settings?.disk_warn || 55) }
  })
  let hidden = $state(new Set())
</script>

<Window {open} title="smartctl --alles &amp;&amp; zpool status" label={t('win.health')} {onclose}>
  <Tabs items={tabs} bind:value={tab} pad />

  {#if error}<p class="err pad">{error}</p>{/if}

  <div class="body">
  {#if tab === 'schijven'}
    <div class="head">
      <span class="hint">{t('hl.schijven_uitleg')}</span>
      <span class="when">{running.has('hardware') ? t('alg.bezig') : data?.hardware?.checked_at ? t('cluster.bekeken', { x: ago(data.hardware.checked_at) }) : t('hl.niet_bekeken')}</span>
      <button class="mini" disabled={running.has('hardware')} onclick={() => scan('hardware')}>⟳ {t('cluster.nu')}</button>
    </div>
    {#if data && !hosts.length}
      <p class="hint pad">{t('hl.geen_machines')}</p>
    {/if}
    <div class="grid">
      {#each hosts as h (h.key)}
        <div class="host lv-{h.level}">
          <div class="hh">
            <b>{h.name}</b>
            <small>{h.model || h.host}</small>
            <span class="right">
              {#if h.cpu_temp != null}<span class="t" class:hot={h.cpu_temp >= data.settings.cpu_warn}>cpu {h.cpu_temp.toFixed(0)} °C</span>{/if}
              <span class="pill lv-{h.level}">{h.error ? t('cluster.onbereikbaar') : h.todo ? t('hl.in_te_stellen') : LEVEL[h.level]}</span>
            </span>
          </div>
          {#if h.error}<p class="e small">{h.error}</p>{/if}
          {#if h.todo}<p class="dim small">{h.todo}{#if h.host_id}{' '}<button class="mini" onclick={() => dash.open('terminal', { hostId: h.host_id })}>{t('bk.terminal')}</button>{/if}</p>{/if}
          {#if h.parse_errors?.length}<p class="w small">{t('hl.niet_leesbaar')}: {h.parse_errors.join(' · ')}</p>{/if}
          {#if h.throttle?.now?.length}<p class="w small">⚡ {t('cap.nu')}: {h.throttle.now.join(', ')} — {t('hl.pi5')}</p>
          {:else if h.throttle?.since_boot?.length}<p class="dim small">{t('hl.sinds_boot')}: {h.throttle.since_boot.join(', ')}</p>{/if}
          {#if !h.error && h.smartctl === false}<p class="dim small">{t('hl.smartctl')}: <code>apt install smartmontools</code></p>{/if}
          {#each h.disks || [] as d (d.key)}
            <div class="disk">
              <i class="dot lv-{d.standby && !d.why?.length ? 'sleep' : d.level}" title={d.standby ? t('hl.slaapt') : LEVEL[d.level]}></i>
              <span class="dn"><b>{d.model || d.dev}</b><small>{d.dev} · {d.ssd ? (d.protocol === 'NVMe' ? 'NVMe' : 'SSD') : d.ssd === false ? 'HDD' : '?'} · {bytes(d.size)}{d.serial ? ` · ${d.serial}` : ''}</small></span>
              <span class="dv">
                {#if d.temp != null}<span class:hot={d.temp >= data.settings.disk_warn}>{d.temp} °C</span>{/if}
                {#if d.wear_used != null}<span title={t('hl.wear_t')}>{t('hl.wear', { n: d.wear_used })}</span>{/if}
                {#if d.hours != null}<span title={t('hl.uren_t')}>{age(d.hours)}</span>{/if}
                {#if d.standby}<span class="dim">{t('hl.slaapt')}</span>{/if}
              </span>
              {#if d.why?.length}<span class="why lv-{d.level}">{d.why.join(' · ')}</span>{/if}
            </div>
          {/each}
          {#each h.pools || [] as p (p.name)}
            <div class="disk pool">
              <i class="dot lv-{p.level}"></i>
              <span class="dn"><b>zfs {p.name}</b><small>{p.health} · {t('hl.vol', { n: p.cap })} · frag {p.frag}%</small></span>
              <span class="dv"><span>{p.scrubbing ? t('hl.scrub_bezig') : p.scrub_at ? `scrub ${day(p.scrub_at)}` : t('hl.nooit_scrub')}</span></span>
              {#if p.why?.length}<span class="why lv-{p.level}">{p.why.join(' · ')}</span>{/if}
            </div>
          {/each}
        </div>
      {/each}
    </div>

  {:else if tab === 'temperatuur'}
    <div class="head">
      {#each [[6, t('hl.uur', { n: 6 })], [24, t('hl.uur', { n: 24 })], [168, '7 d'], [720, '30 d']] as [h, label]}
        <button class="mini" class:on={hours === h} onclick={() => (hours = h)}>{label}</button>
      {/each}
      <span class="hint">{t('hl.temp_uitleg', { cpu: data?.settings?.cpu_warn, disk: data?.settings?.disk_warn })}</span>
    </div>
    {#if chart}
      <svg class="chart" viewBox="0 0 {W} {Hh}" preserveAspectRatio="none" role="img" aria-label={t('hl.temperaturen')}>
        {#each chart.ticks as v}
          <line x1={PAD} x2={W - 8} y1={chart.y(v)} y2={chart.y(v)} class="grid-l" />
          <text x={PAD - 6} y={chart.y(v) + 4} class="ax">{v}°</text>
        {/each}
        <line x1={PAD} x2={W - 8} y1={chart.warn} y2={chart.warn} class="lim" />
        <line x1={PAD} x2={W - 8} y1={chart.dwarn} y2={chart.dwarn} class="lim d" />
        {#each chart.lines as l (l.target + l.sensor)}
          {#if !hidden.has(l.target + l.sensor)}<path d={l.d} stroke={l.color} class="ln" />{/if}
        {/each}
      </svg>
      <div class="legend">
        {#each chart.lines as l (l.target + l.sensor)}
          {@const k = l.target + l.sensor}
          <button class="lg" class:off={hidden.has(k)} onclick={() => { const n = new Set(hidden); n.has(k) ? n.delete(k) : n.add(k); hidden = n }}>
            <i style="background:{l.color}"></i>{l.label} <b>{l.points.at(-1)[1].toFixed(0)}°</b>
          </button>
        {/each}
      </div>
    {:else}
      <p class="hint pad">{temps ? t('hl.geen_metingen') : t('alg.laden')}</p>
    {/if}

  {:else if tab === 'snapshots'}
    <div class="head">
      <span class="hint">{t('hl.snap_uitleg', { n: data?.settings?.snapshot_days })}</span>
      <span class="when">{running.has('snapshots') ? t('alg.bezig') : data?.snapshots?.checked_at ? t('cluster.bekeken', { x: ago(data.snapshots.checked_at) }) : t('hl.niet_bekeken')}</span>
      <button class="mini" disabled={running.has('snapshots')} onclick={() => scan('snapshots')}>⟳ {t('cluster.nu')}</button>
    </div>
    {#each data?.snapshots?.errors || [] as e}<p class="e small pad">{e.service}{e.guest ? ` · ${e.guest}` : ''}: {e.error}</p>{/each}
    <table class="tbl">
      <thead><tr><th>vm/ct</th><th>snapshot</th><th>{t('hl.gemaakt')}</th><th>{t('hl.leeftijd')}</th><th>node</th><th></th></tr></thead>
      <tbody>
        {#each snaps as x (x.node + x.vmid + x.name)}
          <tr class:old={(x.age_days || 0) >= data.settings.snapshot_days}>
            <td><b>{x.guest}</b> <small>{x.type === 'qemu' ? 'VM' : 'CT'} {x.vmid}</small></td>
            <td>{x.name}{#if x.vmstate}<small class="dim"> + RAM</small>{/if}{#if x.description}<small class="dim block">{x.description}</small>{/if}</td>
            <td>{x.snaptime ? day(x.snaptime * 1000) : '—'}</td>
            <td class="num">{x.age_days != null ? `${Math.floor(x.age_days)} d` : '—'}</td>
            <td>{x.node}</td>
            <td class="acts">
              <button class="mini" class:on={snapProef?.key === snapKey(x)} disabled={proefBusy === snapKey(x)} onclick={() => proefSnap(x)}
                      title={t('hl.proef_t')}>{t('proef.tag')}</button>
              <button class="mini danger" disabled={busy === `${x.vmid}/${x.name}`} onclick={() => delSnap(x)}>{t('rb.verwijder')}</button>
            </td>
          </tr>
          {#if snapProef?.key === snapKey(x)}
            <tr class="proefrow"><td colspan="6"><ProefPlan plan={snapProef.plan} onclose={() => (snapProef = null)} /></td></tr>
          {/if}
        {:else}
          <tr><td colspan="6" class="hint">{data?.snapshots?.checked_at ? t('hl.geen_snaps') : t('hl.snaps_niet')}</td></tr>
        {/each}
      </tbody>
    </table>
    {#if oldSnaps.length}<p class="hint pad">{t('hl.vergeten_snaps', { n: oldSnaps.length })}</p>{/if}

  {:else if tab === 'domeinen'}
    <div class="head">
      <span class="hint">{t('hl.dom_uitleg')}</span>
      <span class="when">{running.has('domains') ? t('alg.bezig') : data?.domains?.checked_at ? t('cluster.bekeken', { x: ago(data.domains.checked_at) }) : ''}</span>
      <button class="mini" disabled={running.has('domains') || !data?.settings?.domains?.length} onclick={() => scan('domains')}>⟳ {t('cluster.nu')}</button>
    </div>
    <table class="tbl">
      <thead><tr><th>{t('hl.domein')}</th><th>{t('hl.verloopt')}</th><th>registrar</th><th>nameservers</th></tr></thead>
      <tbody>
        {#each data?.domains?.items || [] as d (d.name)}
          <tr>
            <td><b>{d.name}</b>{#if d.error}<small class="e block">{d.error}</small>{/if}</td>
            <td class:e={d.days_left != null && d.days_left <= 7} class:w={d.days_left != null && d.days_left > 7 && d.days_left <= 30}>
              {d.expires ? `${day(d.expires)} (${d.days_left} d)` : '—'}{#if d.source === 'manueel'}<small class="dim"> · {t('hl.zelf_ingevuld')}</small>{/if}</td>
            <td>{d.registrar || '—'}</td>
            <td><small>{(d.nameservers || []).join(', ') || '—'}</small></td>
          </tr>
        {/each}
      </tbody>
    </table>
    {#if form}
      <div class="form">
        <span class="lbl">{t('hl.tab_domeinen')}</span>
        {#each form.domains as d, i}
          <div class="row">
            <input bind:value={d.name} placeholder="example.com" />
            <input type="date" bind:value={d.expires} title={t('hl.rdap_t')} />
            <button class="mini" onclick={() => form.domains.splice(i, 1)} aria-label={t('hl.domein_weg')}>✕</button>
          </div>
        {/each}
        <button class="mini" onclick={() => form.domains.push({ name: '', expires: null })}>+ {t('hl.domein')}</button>
        <span class="lbl">{t('hl.grenzen')}</span>
        <div class="row">
          <label>{t('hl.processor')} °C <input type="number" min="40" max="110" bind:value={form.cpu_warn} /></label>
          <label>{t('cap.schijf')} °C <input type="number" min="30" max="80" bind:value={form.disk_warn} /></label>
          <label>{t('hl.snap_na')} <input type="number" min="1" max="365" bind:value={form.snapshot_days} /></label>
        </div>
        <div class="row"><button class="btn" disabled={saving} onclick={save}>{t('alg.bewaren_k')}</button><span class="note">{note}</span></div>
      </div>
    {/if}

  {:else if tab === 'cluster'}
    <Cluster />
  {:else if tab === 'backups'}
    <Backups {onfix} />
  {:else if tab === 'beveiliging'}
    <SecurityCheck onfix={(fix) => (fix.window === 'health' ? (tab = fix.tab) : onfix?.(fix))} />
  {:else}
    <div class="head">
      <span class="hint">{t('hl.zelf_uitleg')}</span>
      <span class="when">{running.has('selfcheck') ? t('alg.bezig') : sc.checked_at ? t('cluster.bekeken', { x: ago(sc.checked_at) }) : ''}</span>
      <button class="mini" disabled={running.has('selfcheck')} onclick={() => scan('selfcheck')}>⟳ {t('cluster.nu')}</button>
    </div>
    <div class="grid">
      <div class="host lv-{data?.worker?.ok ? 'ok' : 'err'}">
        <div class="hh"><b>worker</b><span class="right"><span class="pill lv-{data?.worker?.ok ? 'ok' : 'err'}">{data?.worker?.ok ? t('hl.draait') : t('hl.draait_niet')}</span></span></div>
        <p class="small">{data?.worker?.ok ? t('hl.leven', { a: ago(data.worker.started), b: ago(data.worker.at) }) : data?.worker?.why}</p>
        {#if !data?.worker?.ok}<p class="dim small">{t('hl.op_container')}: <code>systemctl status homepage-worker</code></p>{/if}
      </div>
      {#if data?.nodes?.nodes?.length}
        <!-- Ronde 31 nr. 2: de nodes van het dashboard (een cluster van ClusterForge): versie, sleutel en client secret. -->
        <div class="host nodes lv-{data.nodes.problemen.length ? 'warn' : 'ok'}" aria-label={t('hl.nodes_lbl')}>
          <div class="hh"><b>nodes</b><span class="right"><span class="pill lv-{data.nodes.problemen.length ? 'warn' : 'ok'}">{t('hl.n_nodes', { n: data.nodes.nodes.length })}</span></span></div>
          <table class="small">
            <thead><tr><th>node</th><th>code</th><th>{t('upd.gestart')}</th><th>{t('hl.klok')}</th><th>secret.key</th><th>client secret</th><th>worker</th><th>{t('hl.schijf_vrij')}</th><th>load</th><th>{t('hl.gemeld')}</th><th></th></tr></thead>
            <tbody>
              {#each data.nodes.nodes as n (n.name)}
                <tr class:dim={!n.levend}>
                  <td>{n.name}{n.deze ? ` (${t('hl.deze')})` : ''}{#if n.vip} <span class="vip" title={t('hl.vip_t')}>VIP</span>{/if}</td>
                  <td><code>{n.code || '?'}</code>{n.stale ? ` · ${t('upd.herstart')}` : ''}</td>
                  <td>{n.started ? ago(n.started) : '?'}</td>
                  <td class:w={Math.abs(n.skew ?? 0) > 30}>{n.skew == null ? '?' : `${n.skew > 0 ? '+' : ''}${n.skew} s`}</td>
                  <td><code>{n.key || '?'}</code></td>
                  <td>{({ ok: t('hl.leesbaar'), fout: t('hl.niet_leesbaar_hfd'), geen: '–' })[n.oidc] || '?'}</td>
                  <td>{n.worker ? ago(n.worker) : '–'}</td>
                  <td class:w={n.disk_free_pct != null && (n.disk_free_pct < 10 || n.disk_free_gb < 2)}>{n.disk_free_gb == null ? '–' : `${n.disk_free_gb} GB (${n.disk_free_pct} %)`}</td>
                  <td class:w={n.load > 1.5}>{n.load ?? '–'}</td>
                  <td>{ago(n.at)}</td>
                  <td>{#if !n.deze && !n.levend}<button class="mini" onclick={() => forgetNode(n)} aria-label={t('hl.vergeet_lbl', { naam: n.name })}>{t('hl.vergeet')}</button>{/if}</td>
                </tr>
              {/each}
            </tbody>
          </table>
          {#each data.nodes.problemen as p (p)}<p class="small w">{p}</p>{/each}
        </div>
      {/if}
      <div class="host lv-{!rx ? 'unknown' : !rx.ok || rx.loss || rx.down_since ? 'warn' : 'ok'}">
        <div class="hh"><b>{t('hl.syslog')}</b>
          {#if rx}<span class="right"><span class="pill lv-{rx.ok ? 'ok' : 'warn'}">{rx.ok ? t('hl.draait') : t('hl.draait_niet')}</span></span>{/if}</div>
        {#if !rx}
          <p class="dim small">{t('hl.niet_gemeld')}</p>
        {:else}
          <p class="small">{rx.ok ? t('hl.leven', { a: ago(rx.started), b: ago(rx.at) }) : rx.why}</p>
          <p class="dim small">{t('hl.regels', { a: num(rx.received), b: num(rx.stored), c: num(rx.lost) })}</p>
          {#if rx.down_since}<p class="small w">{t('hl.wacht_db', { tijd: ago(rx.down_since), n: num(rx.backlog) })}</p>{/if}
          {#if rx.loss}<p class="small w">{t('hl.loss', { n: num(rx.loss.n), a: ago(rx.loss.since), b: ago(rx.loss.at) })}{LOSS[rx.loss.why] ? ` (${LOSS[rx.loss.why]})` : ''}</p>{/if}
          {#if rx.last_error}<p class="dim small">{t('hl.db_fout', { tijd: ago(rx.last_error.since) })}{rx.last_error.until ? `, ${t('hl.opgelost', { tijd: ago(rx.last_error.until) })}` : ''}: {rx.last_error.error}</p>{/if}
          {#if !rx.ok}<p class="dim small">{t('hl.op_container')}: <code>systemctl status homepage-syslog</code></p>{/if}
        {/if}
      </div>
      <div class="host lv-{!sc.checked_at ? 'unknown' : sc.stale || sc.verified?.ok === false || rt.status === 'fout' ? 'err' : rt.status === 'overgeslagen' ? 'warn' : 'ok'}">
        <div class="hh"><b>back-up</b><small>{sc.backup_dir}</small>
          {#if sc.checked_at}<span class="right"><span class="pill lv-{sc.stale ? 'err' : 'ok'}">{sc.stale ? t('hl.te_oud') : t('hl.recent')}</span></span>{/if}</div>
        {#if !sc.checked_at}<p class="dim small">{t('hl.niet_bekeken')}</p>{/if}
        {#if sc.verified?.name}
          <p class="small">{sc.verified.name}: {sc.verified.ok ? `${t('hl.leesbaar')} (${sc.verified.why})` : sc.verified.ok === false ? `${t('hl.onleesbaar')} — ${sc.verified.why}` : `${t('hl.niet_nagekeken')} (${sc.verified.why})`}</p>
        {/if}
        <!-- De maandelijkse test: de nieuwste dump terugzetten in een testdatabase (deploy/homepage-backuptest.sh). -->
        {#if rt.status === 'ok'}
          <p class="small">{t('hl.rt_ok', { tijd: ago(rt.at) })}: {rt.tables?.services ?? '?'} services, {t('exp.gebruikers', { n: rt.tables?.users ?? '?' })}, {t('hl.migratie')} {rt.alembic} · {rt.seconds} s</p>
        {:else if rt.status === 'fout'}
          <p class="small e">{t('hl.rt_fout', { tijd: ago(rt.at) })} — {rt.why}</p>
        {:else if rt.status === 'overgeslagen'}
          <p class="small w">{t('hl.rt_skip', { tijd: ago(rt.at) })} — {rt.why}</p>
        {:else if sc.checked_at}
          <p class="dim small">{t('hl.rt_nog')}: <code>systemctl start homepage-backuptest</code></p>
        {/if}
        {#if rtTables.length}
          <details class="small tbls"><summary class="dim">{rt.dump} · {t('hl.tabellen', { n: rtTables.length })}{rt.timescaledb ? ` · TimescaleDB ${rt.timescaledb}` : ''}{rt.postgresql ? ` · PostgreSQL ${rt.postgresql}` : ''}</summary>
            {#each rtTables as [tb, n]}<p class="dim small row2"><span>{tb}</span><span>{n.toLocaleString(dateLocale())}</span></p>{/each}
          </details>
        {/if}
        {#each (sc.backups || []).slice(0, 5) as b}<p class="dim small">{b.name} · {bytes(b.size)} · {ago(b.at)}</p>{/each}
        {#if sc.checked_at && !(sc.backups || []).length}<p class="small e">{t('hl.geen_dumps')}</p>{/if}
      </div>
      <div class="host lv-{sc.rollup?.late ? 'warn' : 'ok'}">
        <div class="hh"><b>database</b><span class="right">{bytes(sc.db?.total)}</span></div>
        {#each sc.db?.tables || [] as tb}<p class="dim small row2"><span>{tb.name}</span><span>{bytes(tb.size)}</span></p>{/each}
        {#each sc.disks || [] as d}<p class="small row2" class:w={d.pct >= 75 && d.pct < 90} class:e={d.pct >= 90}><span>{t('cap.schijf')} {d.path}</span><span>{d.pct}% · {t('hl.vrij', { x: bytes(d.free) })}</span></p>{/each}
        {#if sc.rollup}
          <!-- De worker telt de checks per uur op; de grafiek en de uptime over 7 dagen tot een jaar lezen die uren. -->
          <p class="small row2" class:w={sc.rollup.late}><span>{t('hl.rollup')}</span><span>{sc.rollup.late ? t('hl.achter', { x: behind(sc.rollup.behind_h) }) : sc.rollup.until ? t('hl.opgeteld', { tijd: ago(sc.rollup.until) }) : t('hl.niets_optellen')}</span></p>
          {#if sc.rollup.late}<p class="small w">{t('hl.rollup_fout')}: <code>journalctl -u homepage-worker | grep uurtotalen</code></p>{/if}
        {/if}
      </div>
      <div class="host wide lv-{!data?.settings?.offsite ? 'unknown' : sc.offsite?.key_stale ? 'err' : sc.offsite?.error ? 'warn' : 'ok'}">
        <div class="hh"><b>{t('hl.offsite')}</b><small>{data?.offsite_dir}</small></div>
        {#if form}
          <label class="chk"><input type="checkbox" bind:checked={form.offsite} onchange={save} /> {t('hl.offsite_aan')}</label>
        {/if}
        {#if data?.settings?.offsite}
          {#if sc.offsite?.error}<p class="small w">{sc.offsite.error}</p>{/if}
          {#if sc.offsite?.latest}<p class="small">{t('hl.dumps_daar', { n: sc.offsite.count, x: sc.offsite.latest.name })}{sc.offsite.key && !sc.offsite.key_stale ? ` · ${t('sl.sleutel')} ✓` : ''}</p>{/if}
          {#if sc.offsite?.key_stale}<p class="small e">{t('hl.key_stale')}</p>{/if}
        {/if}
        <p class="dim small">{t('hl.koppel1', { dir: data?.offsite_dir })} <code>pct set &lt;id&gt; -mp0 /mnt/nas/homepage,mp={data?.offsite_dir}</code>) {t('hl.koppel2')}</p>
        <p class="small">{data?.offsite_key?.set ? t('hl.wachtzin_ok', { tijd: ago(data.offsite_key.at) }) : t('hl.geen_wachtzin')}</p>
        <div class="row">
          <input type="password" bind:value={pass} placeholder={t('hl.wachtzin_ph')} autocomplete="new-password" />
          <input type="password" bind:value={pass2} placeholder={t('hl.nog_eens')} autocomplete="new-password" />
          <button class="mini" disabled={pass.length < 12} onclick={setKey}>{data?.offsite_key?.set ? t('hl.wijzigen') : t('np.instellen')}</button>
        </div>
        {#if note}<p class="small note">{note}</p>{/if}
      </div>
    </div>
  {/if}
  </div>
</Window>

<style>
  .body { flex: 1; overflow: auto; padding: 4px 12px 24px; margin-top: 8px; border-top: 1px solid var(--line) }
  .head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; padding: 10px 0 }
  .head .hint { flex: 1; min-width: 240px; font-size: 12px; margin: 0 }
  .when { color: var(--dim); font-size: 12px }
  .pad { padding: 0 2px }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(420px, 100%), 1fr)); gap: 12px }
  .host { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; background: var(--fill); border-left: 3px solid var(--line-2) }
  .host.wide { grid-column: span 2 }
  .host.lv-ok { border-left-color: var(--ok) }
  .host.lv-warn { border-left-color: var(--mid) }
  .host.lv-err { border-left-color: var(--err) }
  .hh { display: flex; gap: 8px; align-items: baseline; margin-bottom: 6px }
  .hh b { color: var(--text-h); font-weight: 500 }
  .hh small { color: var(--muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .hh .right { margin-left: auto; display: flex; gap: 8px; align-items: baseline; font-size: 12px; white-space: nowrap }
  .pill { font-size: 11px; padding: 1px 8px; border-radius: 8px; background: var(--fill-h); color: var(--muted) }
  .pill.lv-ok { color: var(--ok) }
  .pill.lv-warn { color: var(--mid) }
  .pill.lv-err { color: var(--err) }
  .t { color: var(--muted) }
  .hot { color: var(--err) !important }
  .disk { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto; gap: 4px 10px; align-items: center; padding: 5px 0; border-top: 1px solid var(--line) }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--dim) }
  .dot.lv-ok { background: var(--ok) }
  .dot.lv-warn { background: var(--mid) }
  .dot.lv-err { background: var(--err) }
  .dot.lv-sleep { background: #5f7f68 }
  .dn { min-width: 0; display: flex; flex-direction: column }
  .dn b { font-weight: 500; font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .dn small { color: var(--dim); font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .dv { display: flex; gap: 10px; font-size: 12px; color: var(--muted); white-space: nowrap }
  .why { grid-column: 2 / -1; font-size: 11.5px }
  .why.lv-warn, .w { color: var(--mid) }
  .vip { font-size: .75em; padding: 0 .35em; border: 1px solid var(--accent, currentColor); border-radius: 4px; opacity: .85 }
  .why.lv-err, .e { color: var(--err) }
  .why.lv-unknown, .dim { color: var(--dim) }
  .small { font-size: 12px; margin: 3px 0 }
  .nodes { grid-column: 1 / -1 }
  .nodes table { width: 100%; border-collapse: collapse; display: block; overflow-x: auto }
  .nodes th, .nodes td { text-align: left; padding: 3px 10px 3px 0; white-space: nowrap }
  .nodes th { color: var(--dim); font-weight: 400 }
  .nodes tr.dim { opacity: .55 }
  .block { display: block }
  .row2 { display: flex; justify-content: space-between; gap: 10px }
  .tbls summary { cursor: pointer }
  code { font-size: 11.5px }
  .chart { width: 100%; height: 260px; display: block }
  .grid-l { stroke: var(--line); stroke-width: 1 }
  .lim { stroke: var(--err); stroke-dasharray: 4 4; opacity: .55 }
  .lim.d { stroke: var(--mid) }
  .ax { fill: var(--dim); font-size: 10px; text-anchor: end }
  .ln { fill: none; stroke-width: 1.6; vector-effect: non-scaling-stroke }
  .legend { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px }
  .lg { display: flex; gap: 6px; align-items: center; background: none; border: 1px solid var(--line); border-radius: 8px; padding: 2px 8px; color: var(--text); font: inherit; font-size: 12px; cursor: pointer }
  .lg i { width: 10px; height: 3px; border-radius: 2px }
  .lg b { font-weight: 500; color: var(--text-h) }
  .lg.off { opacity: .4 }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12.5px }
  .tbl th { text-align: left; font-weight: 400; color: var(--muted); font-size: 11.5px; padding: 6px 8px; border-bottom: 1px solid var(--line) }
  .tbl td { padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top }
  .tbl td b { font-weight: 500; color: var(--text-h) }
  .tbl small { color: var(--muted) }
  .tbl tr.old td:nth-child(4) { color: var(--mid) }
  .num { text-align: right; white-space: nowrap }
  .danger { color: var(--err) }
  .acts { white-space: nowrap }
  .proefrow td { padding-top: 0 }
  .form { margin-top: 18px; display: flex; flex-direction: column; gap: 8px; max-width: 720px }
  .lbl { font-size: 11.5px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); margin-top: 6px }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
  .row input { flex: 1; min-width: 140px }
  .row label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--muted) }
  .row label input { width: 120px; flex: none }
  .note { font-size: 12px; color: var(--muted) }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 12.5px; margin: 4px 0 }
  @media (max-width: 700px) {
    .grid { grid-template-columns: 1fr }
    .host.wide { grid-column: auto }
    .hh { flex-wrap: wrap }
    .hh .right { margin-left: 0 }
    .dv { grid-column: 2 / -1; flex-wrap: wrap; white-space: normal }
    .tbl th:nth-child(3), .tbl td:nth-child(3), .tbl th:nth-child(5), .tbl td:nth-child(5) { display: none }
  }
</style>
