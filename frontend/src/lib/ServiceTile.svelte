<script>
  import { t, dateLocale } from './i18n.js'
  import { value } from './format.js'
  import { iconIsMono, iconUrl } from './icons.js'
  import { dash } from './dash.svelte.js'
  import { plug } from './plugins.svelte.js'
  import { liveLevel, withLive } from './livestatus.js'

  let { service, status = null, widget = null, updates = null, zbx = null, editing = false, onedit, ondetail, dragging = false, dropBefore = false, ...events } = $props()

  let src = $derived(iconUrl(service.icon))
  // Pas tonen als het icoon echt geladen is; anders de eerste letter.
  let loadedSrc = $state(null)
  let loaded = $derived(!!src && loadedSrc === src)

  function probe(img) {
    if (img.complete && img.naturalWidth > 0) loadedSrc = img.getAttribute('src')
  }
  let host = $derived.by(() => {
    try { return service.url ? new URL(service.url).host : '' } catch { return '' }
  })

  // Sparkline van de laatste checks: lijn door de latency, gaten waar een check mislukte.
  let spark = $derived.by(() => {
    const pts = status?.spark || []
    if (pts.length < 2) return ''
    const max = Math.max(1, ...pts.filter((v) => v != null))
    let d = ''
    let pen = false
    pts.forEach((v, i) => {
      if (v == null) { pen = false; return }
      const px = (i / (pts.length - 1)) * 100
      const py = 13 - (v / max) * 11
      d += `${pen ? 'L' : 'M'}${px.toFixed(1)},${py.toFixed(1)}`
      pen = true
    })
    return d
  })
  let maint = $derived(!!status?.maintenance_until)
  let paused = $derived(!!(status?.paused || service.check?.paused) && !!service.check?.type)
  // Twijfel: de laatste check mislukte, maar nog niet genoeg op rij om down te zijn.
  let doubt = $derived(status?.status === 'up' && status?.fail_count > 0)
  // De status zelf kon het dashboard al 2 keer niet ophalen: de kleur van de tegel is dan oud, dus grijs.
  let lost = $derived(dash.statusLost && !!service.check?.type)
  let own = $derived(lost ? 'lost' : maint ? 'maint' : paused ? 'paused' : status?.stale ? 'stale' : doubt ? 'doubt'
    : status?.status || (service.check?.type ? 'unknown' : null))
  // Plugin Live status: Zabbix of ClusterForge kleurt de tegel mee (ook een tegel zonder eigen check).
  let live = $derived(plug.livestatus ? liveLevel(service, zbx, widget) : null)
  let health = $derived(withLive(own, live))
  let liveDown = $derived(health === 'down' && own !== 'down')
  let uptime = $derived(status?.uptime_24h == null ? null : status.uptime_24h * 100)
  // Check van buitenaf (Netwerk → check van buitenaf): een bolletje op elke tegel in de lijst. De tekst alleen als de rest
  // van de tegel niets zegt: thuis bereikbaar, of geen check van thuis uit.
  let vb = $derived(status?.vanbuiten)
  let outText = $derived(vb?.status !== 'down' || maint ? '' : health === 'up' ? t('tile.thuis_ok_buiten_down')
    : health === null ? t('tile.buiten_down') : '')
  const pct = (v) => (v >= 99.95 ? '100' : v.toFixed(v >= 99 ? 2 : 1)) + '%'

  let certDays = $derived(status?.cert_expires_at ? Math.floor((new Date(status.cert_expires_at) - Date.now()) / 86400000) : null)
  const until = (ts) => new Date(ts).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })
  let vbTitle = $derived(!vb ? '' : t('tile.buiten') + ': ' + (vb.status === 'down' ? t('tile.down_sinds', { tijd: until(vb.since) }) + (vb.why ? ` (${vb.why})` : '')
    : vb.status === 'up' ? t('tile.state.up') + (vb.ms != null ? `, ${vb.ms} ms` : '') + (vb.colo ? ' ' + t('tile.vanuit', { colo: vb.colo }) : '') : t('tile.wacht')))
  const stateLabel = $derived({ up: t('tile.state.up'), down: t('tile.state.down'), unknown: t('tile.state.unknown'), maint: t('tile.state.maint'),
    paused: t('tile.state.paused'), stale: t('tile.state.stale'), doubt: t('tile.state.doubt'), lost: t('tile.state.lost') })
  let ms = $derived(status?.latency_ms == null ? '' : status.latency_ms < 10 ? status.latency_ms.toFixed(1) : Math.round(status.latency_ms))

  // Zabbix: rood als een host van deze service (of de node waarop ze draait) onbereikbaar is of een ernstig probleem heeft.
  let zbxTitle = $derived(zbx ? 'Zabbix: ' + zbx.hosts.map((h) => `${h.name}${h.role === 'node' ? ' (node)' : ''}: ${
    h.down ? t('tile.onbereikbaar') : h.problems.length ? h.problems.map((p) => p.name).join(', ') : t('tile.in_orde')}`).join(' · ') : '')

  function detail(e) {
    e.preventDefault()
    e.stopPropagation()
    ondetail(service)
  }

  let fav = $derived(dash.favs.includes(service.id))
  // De laatste back-up van de VM/CT achter de tegel (back-updekking, op naam): hoe oud, en hoe goed gedekt.
  let backup = $derived.by(() => {
    const b = status?.backup
    if (!b) return null
    if (b.age == null) return { level: b.level, text: t('tile.geen'), age: null }
    const age = b.age + Math.max(0, (Date.now() - new Date(b.at || Date.now())) / 1000)
    const text = age < 3600 ? `${Math.round(age / 60)} min` : age < 172800 ? t('tile.uur', { n: Math.round(age / 3600) }) : `${Math.round(age / 86400)} d`
    // Ouder dan 2 dagen: oranje, ook als de dekking verder goed is.
    return { level: age > 172800 && b.level === 'ok' ? 'warn' : b.level, text, age }
  })
  let backupTitle = $derived(status?.backup ? t('tile.backup.title', { type: status.backup.type, vmid: status.backup.vmid, naam: status.backup.name,
    leeftijd: backup?.age == null ? t('tile.geen') : t('tile.geleden', { tijd: backup.text }) }) + ` · ${status.backup.why}` : '')
  function star(e) {
    e.preventDefault()
    e.stopPropagation()
    dash.toggleFav(service.id)
  }
  function click(e) {
    if (editing) {
      e.preventDefault()
      onedit(service)
    }
  }
</script>

<a
  class="tile"
  class:editing
  class:dragging
  class:drop-before={dropBefore}
  class:up={health === 'up'}
  class:down={health === 'down'}
  class:maint
  class:doubt={health === 'doubt'}
  class:outdown={!!outText}
  class:paused={health === 'paused' || health === 'stale' || health === 'lost'}
  href={service.url || undefined}
  target="_blank"
  rel="noopener noreferrer"
  draggable={editing}
  title={[service.description || host || service.name, health && stateLabel[health], status?.last_error,
          live && `${live.bron}: ${live.level === 'err' ? live.why || t('tile.probleem') : t('tile.in_orde')}`,
          uptime != null && t('tile.uptime24', { pct: pct(uptime) }), status?.redirected_to && t('tile.verwijst', { naar: status.redirected_to }), vbTitle]
    .filter(Boolean).join(' · ')}
  onclick={click}
  {...events}
>
  <span class="ic">
    {#if src}
      {#key src}
        <img {src} alt="" class:mono={iconIsMono(service.icon)} class:hidden={!loaded}
             use:probe onload={(e) => (loadedSrc = e.currentTarget.getAttribute('src'))} />
      {/key}
    {/if}
    {#if !loaded}<span class="letter">{service.name.slice(0, 1).toUpperCase()}</span>{/if}
  </span>
  <span class="txt">
    <span class="name">{service.name}</span>
    <span class="desc">
      <!-- Ronde 26 nr. 5: de stand ook als tekst, niet alleen als kleur (bereikbaar staat anders nergens). -->
      {#if health === 'up' || health === 'unknown'}<span class="sr-only">{stateLabel[health]}, </span>{/if}
      {#if health === 'lost'}<span class="ps">{t('tile.status_onbekend')}</span>
      {:else if maint}<span class="mt">{service.config?.cf_onderhoud ? t('tile.onderhoud_cf') : t('tile.onderhoud_tot', { tijd: until(status.maintenance_until) })}</span>
      {:else if health === 'down'}<span class="downtxt">{t('tile.state.down')}</span>{#if liveDown}<span class="cause" title={live.why}>via {live.bron}</span>{:else if status?.cause}<span class="cause">via {status.cause}</span>{/if}
      {:else if health === 'paused'}<span class="ps">{t('tile.gepauzeerd')}</span>
      {:else if health === 'stale'}<span class="ps">{t('tile.check_loopt_niet')}</span>
      {:else if health === 'doubt'}<span class="dt" title={status.last_error}>{t('tile.twijfel')} ({status.fail_count}/{status.down_after || 3})</span>
      {:else if outText}<span class="od">{outText}</span>
      {:else if ms !== ''}<span class="ms">{ms} ms</span>{/if}
      {#if uptime != null && uptime < 99.9 && (health === 'up' || health === 'doubt')}<span class="ut" class:bad={uptime < 99}>{pct(uptime)}</span>{/if}
      {#if zbx}<span class="zb" class:bad={zbx.level === 'err'} title={zbxTitle}><i></i>zbx</span>{/if}
      {#if updates?.count}<span class="upd" class:sec={updates.security} title={t('tile.updates.title', { n: updates.count }) + (updates.security ? ', ' + t('tile.updates.sec', { n: updates.security }) : '')}>↑{updates.count}</span>{/if}
      {#if status?.note && health === 'up'}<span class="nt" class:slow={status.note.includes('traag:') || status.note.includes('verlies:')} title={t('tile.gezond_maar', { note: status.note })}>{status.note === 'zelfondertekend certificaat' ? t('tile.zelfondertekend') : status.note}</span>{/if}
      {#if service.config?.cf_kwijt}<span class="kw" title={t('tile.bron_kwijt.title', { sinds: service.config.cf_kwijt })}>{t('tile.bron_kwijt')}</span>{/if}
      {#if backup}<span class="bk lv-{backup.level}" title={backupTitle}>⛁ {backup.text}</span>{/if}
      {#if certDays !== null && certDays <= Math.max(21, service.check?.cert_days || 0)}<span class="cert" class:bad={certDays <= 3} class:warn={certDays <= (service.check?.cert_days || 14)}>cert {certDays} d</span>{/if}
      {#if vb}<span class="vb {vb.status}" role="img" title={vbTitle} aria-label={vbTitle}><i></i></span>{/if}
      {service.description || host}
    </span>
    {#if widget?.fields?.length}
      <span class="wf">
        <!-- Testronde 13/12 nr. 6: de check zegt down, de API van de app zegt gezond. Beide tonen, met de bron erbij:
             eerst waarom de check faalt, dan wat de API zegt. -->
        {#if health === 'down' && !maint && (status?.last_error || liveDown)}<span class="f lv-err" title={status?.last_error || live?.why}>⚠ {t('tile.check')}: {status?.last_error || live?.why}</span><span class="f src">{t('tile.api_zegt')}</span>{/if}
        {#each widget.fields as f}<span class="f lv-{f.level || 'none'}" title={f.title}><i>{f.label}</i> {value(f.value)}</span>{/each}
      </span>
    {:else if widget?.error}
      <span class="wf"><span class="f lv-err" title={widget.error}>⚠ {widget.error}</span></span>
    {:else if health === 'down' && status?.last_error && !status?.cause && !maint}
      <!-- De reden meteen tonen: "Time-out", "Name or service not known", "HTTP 502", ... -->
      <span class="wf"><span class="f lv-err" title={status.last_error}>⚠ {status.last_error}</span></span>
    {:else if outText && vb.why}
      <span class="wf"><span class="f lv-err" title={vb.why}>⚠ {t('tile.buiten_kort')}: {vb.why}</span></span>
    {/if}
  </span>
  {#if spark}
    <svg class="spark" viewBox="0 0 100 14" preserveAspectRatio="none" aria-hidden="true"><path d={spark} /></svg>
  {/if}
  {#if editing}
    <span class="edit" aria-hidden="true">✎</span>
  {:else}
    {#if !dash.viewer}<button class="info" onclick={detail} aria-label={t('dash.details_van', { naam: service.name })} title={t('dash.details')}>▤</button>{/if}
    <button class="fav" class:on={fav} class:solo={dash.viewer} onclick={star} aria-pressed={fav}
            aria-label={fav ? `${service.name} uit je favorieten` : `${service.name} bij je favorieten`}
            title={fav ? 'Uit je favorieten' : 'Bij je favorieten (bovenaan elke pagina)'}>{fav ? '★' : '☆'}</button>
  {/if}
</a>

<style>
  .tile {
    position: relative; display: flex; gap: 10px; align-items: center; padding: 10px 12px; min-height: 58px;
    border-radius: 10px; background: var(--fill); border: 1px solid rgba(255, 255, 255, .06); border-left: 3px solid #555;
    text-decoration: none; color: var(--text); transition: background .2s, border-color .2s, transform .1s;
  }
  .tile:hover { background: var(--fill-h); border-color: rgba(255, 255, 255, .18); border-left-color: #999 }
  .tile:active { transform: scale(.98) }
  .tile.editing { cursor: grab; border-style: dashed; border-left-style: solid }
  .tile.dragging { opacity: .35 }
  .tile.drop-before { box-shadow: -4px 0 0 0 var(--ok) }
  .ic { width: 32px; height: 32px; flex: none; display: grid; place-items: center }
  .ic img { max-width: 32px; max-height: 32px }
  .ic img.mono { filter: invert(.85) }
  .ic img.hidden { display: none }
  .letter {
    width: 32px; height: 32px; border-radius: 8px; display: grid; place-items: center;
    background: rgba(255, 255, 255, .1); color: var(--text-h); font-weight: 700
  }
  .txt { display: flex; flex-direction: column; min-width: 0 }
  .name { font-size: 13.5px; color: var(--text-h); white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
  .desc { font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
  .wf { display: flex; gap: 4px 10px; flex-wrap: wrap; margin-top: 3px; font-size: 11px; color: var(--text); overflow: hidden; max-height: 30px }
  .wf .f { white-space: nowrap }
  .wf i { font-style: normal; color: var(--dim) }
  .wf .lv-warn { color: var(--mid) }
  .wf .src { color: var(--mid); font-style: italic }
  .wf .lv-err { color: var(--err); overflow: hidden; text-overflow: ellipsis; max-width: 100% }
  .edit { position: absolute; top: 6px; right: 8px; font-size: 11px; color: var(--muted) }
  .tile.up { border-left-color: var(--ok) }
  .tile.down { border-left-color: var(--err); background: rgba(229, 139, 139, .08) }
  .ms { color: var(--text); margin-right: 4px }
  .tile.maint { border-left-color: var(--mid); opacity: .7 }
  .tile.doubt { border-left-color: var(--mid) }
  /* Thuis werkt het, van buitenaf niet: oranje. */
  .tile.outdown { border-left-color: var(--mid) }
  .od { color: var(--err); margin-right: 4px; text-transform: uppercase; font-size: 11px; letter-spacing: .06em }
  /* Het bolletje van de check van buitenaf: groene ring, rood gevuld als down, grijze ring als het wacht. */
  .vb { display: inline-flex; align-items: center; margin-right: 5px; vertical-align: middle }
  .vb i { width: 7px; height: 7px; border-radius: 50%; border: 1.5px solid var(--dim); box-sizing: border-box }
  .vb.up i { border-color: var(--ok) }
  .vb.down i { border-color: var(--err); background: var(--err) }
  .tile.paused { border-left-color: #666; opacity: .65 }
  .dt { color: var(--mid); margin-right: 4px }
  .ps { color: var(--dim); margin-right: 4px }
  .ut { color: var(--mid); margin-right: 4px }
  .ut.bad { color: var(--err) }
  .mt { color: var(--mid); margin-right: 4px }
  .cause { color: var(--muted); margin-right: 4px }
  .cert { color: var(--muted); margin-right: 4px }
  .cert.warn { color: var(--mid) }
  .nt { color: var(--muted); margin-right: 4px; font-size: 11px }
  .nt.slow { color: var(--mid) }
  .kw { color: var(--mid); margin-right: 4px; font-size: 11px }
  .cert.bad { color: var(--err) }
  .upd { color: var(--muted); margin-right: 4px }
  .zb { display: inline-flex; align-items: center; gap: 3px; margin-right: 5px; color: var(--muted); font-size: 11px }
  .zb i { width: 7px; height: 7px; border-radius: 50%; background: var(--ok) }
  .zb.bad { color: var(--err) }
  .zb.bad i { background: var(--err); box-shadow: 0 0 6px var(--err) }
  .upd.sec { color: var(--mid) }
  .downtxt { color: var(--err); margin-right: 4px; text-transform: uppercase; font-size: 11px; letter-spacing: .06em }
  .spark { position: absolute; left: 56px; right: 12px; bottom: 3px; width: calc(100% - 68px); height: 12px; pointer-events: none }
  .spark path { fill: none; stroke: rgba(255, 255, 255, .22); stroke-width: 1.2; vector-effect: non-scaling-stroke }
  /* Details: een echte knop van 30 px (36 px op een touchscreen) in de hoek, zodat je de link ernaast niet raakt. */
  .info {
    position: absolute; top: 3px; right: 3px; width: 30px; height: 30px; display: grid; place-items: center;
    border: 1px solid transparent; background: none; color: var(--muted); cursor: pointer; font-size: 13px;
    border-radius: 8px; opacity: 0; transition: opacity .15s
  }
  .tile:hover .info, .info:focus-visible { opacity: 1 }
  .info:hover, .info:focus-visible { color: var(--text-h); background: rgba(255, 255, 255, .1); border-color: var(--line-2) }
  .bk { margin-right: 6px; font-size: 11px; color: var(--muted) }
  .bk.lv-warn { color: var(--mid) }
  .bk.lv-err { color: var(--err) }
  /* Favoriet: naast de details, alleen bij hover; een favoriet toont zijn ster altijd. */
  .fav {
    position: absolute; top: 3px; right: 34px; width: 26px; height: 30px; display: grid; place-items: center;
    border: none; background: none; color: var(--muted); cursor: pointer; font-size: 13px; border-radius: 8px;
    opacity: 0; transition: opacity .15s
  }
  .fav.solo { right: 3px }
  .fav.on { opacity: .8; color: var(--mid) }
  .tile:hover .fav, .fav:focus-visible { opacity: 1 }
  .fav:hover, .fav:focus-visible { color: var(--text-h); background: rgba(255, 255, 255, .1) }
  @media (hover: none) {
    .fav { top: 0; right: 40px; width: 34px; height: 38px }
    .fav.solo { right: 0; opacity: 1 }
    .info { opacity: 1; top: 0; right: 0; width: 38px; height: 38px; border-radius: 0 10px 0 10px; background: rgba(255, 255, 255, .05) }
    .tile { padding-right: 40px }
  }
</style>
