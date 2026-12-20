<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import CopyCmd from './CopyCmd.svelte'
  import { dateLocale, t } from './i18n.js'

  // Clusterstatus van Proxmox: quorum, nodes, Proxmox-versie per node, stemmen en QDevice, HA-resources en replicatie.
  let data = $state(null)
  let error = $state('')
  let busy = $state(false)

  async function load() {
    try { data = await api('/cluster'); error = '' } catch (e) { error = e.message }
  }
  onMount(load)

  async function refresh() {
    busy = true
    try {
      await api('/cluster/refresh', { method: 'POST' })
      for (let i = 0; i < 20; i++) {
        await new Promise((r) => setTimeout(r, 1500))
        await load()
        if (!data?.running) break
      }
    } catch (e) { error = e.message } finally { busy = false }
  }

  const ago = (ts) => {
    if (!ts) return ''
    const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000)
    return m < 60 ? t('cluster.min_geleden', { n: Math.max(m, 0) }) : t('cluster.u_geleden', { n: Math.floor(m / 60) })
  }
  const sync = (ts) => (ts ? new Date(ts * 1000).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' }) : '—')
  const release = (v) => (v || '').split('.').slice(0, 2).join('.')
  // Welke releases (8.2, 8.3) afwijken van wat de meeste nodes draaien.
  function odd(c) {
    const n = {}
    for (const x of c.nodes) if (x.version) n[release(x.version)] = (n[release(x.version)] || 0) + 1
    const keys = Object.keys(n)
    if (keys.length < 2) return new Set()
    const most = keys.sort((a, b) => n[b] - n[a])[0]
    return new Set(keys.filter((k) => k !== most))
  }
  function votes(c) {
    const nodes = c.nodes.reduce((t, n) => t + (n.votes || 1), 0)
    const total = nodes + (c.qdevice?.state ? 1 : 0)
    return { nodes, total, quorum: Math.floor(total / 2) + 1 }
  }
  // Waar corosync-qnetd komt: bij voorkeur de PBS op de Pi (draait altijd, staat los van de cluster).
  let qhost = $state('')
  $effect(() => {
    if (!qhost && data?.qnetd?.length) qhost = (data.qnetd.find((q) => /pi/i.test(q.name)) || data.qnetd[0]).host
  })
  const HA = { started: 'g', stopped: '', ignored: '', disabled: '', request_stop: 'w', migrate: 'w', relocate: 'w',
               error: 'e', fence: 'e', freeze: 'w', recovery: 'e' }
</script>

<div class="head">
  <span class="hint">{t('cluster.uitleg')}</span>
  <span class="when">{busy ? t('alg.bezig') : data?.at ? t('cluster.bekeken', { x: ago(data.at) }) : ''}</span>
  <button class="mini" disabled={busy} onclick={refresh}>⟳ {t('cluster.nu')}</button>
</div>
{#if error}<p class="err">{error}</p>{/if}
{#if data && !data.items.length}
  <p class="hint">{@html t('cluster.geen')}</p>
{/if}
<div class="grid">
  {#each data?.items || [] as c (c.service_id)}
    <div class="host" class:lv-err={c.quorate === false || c.error} class:lv-ok={c.quorate}>
      <div class="hh">
        <b>{c.cluster ? `cluster ${c.cluster}` : c.service}</b>
        {#if c.cluster}<small>{t('cluster.via', { x: c.service })}</small>{/if}
        <span class="right">
          {#if c.error}<span class="pill lv-err">{t('cluster.onbereikbaar')}</span>
          {:else if !c.cluster}<span class="pill">{t('cluster.losse')}</span>
          {:else if c.quorate}<span class="pill lv-ok">quorum</span>
          {:else}<span class="pill lv-err">{t('cluster.geen_quorum')}</span>{/if}
        </span>
      </div>
      {#if c.error}<p class="e small">{c.error}</p>{/if}
      {#if c.nodes.length}
        <div class="nodes">
          {#each c.nodes as n (n.name)}
            <span class="node" class:off={!n.online} class:odd={odd(c).has(release(n.version))}
                  title={[n.ip, n.version && `Proxmox ${n.version}`].filter(Boolean).join(' · ')}>
              <i class="dot" class:on={n.online}></i>{n.name}{#if n.version}<small>{n.version}</small>{/if}
            </span>
          {/each}
        </div>
        {#if odd(c).size}<p class="w small">{t('cluster.versies')}</p>{/if}
      {/if}
      {#if c.cluster && c.qdevice !== undefined && c.qdevice !== null}
        {@const v = votes(c)}
        <div class="votes">
          <span class="lbl">{t('cluster.stemmen')}</span>
          <span>{t('cluster.stemmen_x', { n: v.total, q: v.quorum })}</span>
          {#if c.qdevice.state}
            <span class="pill" class:lv-ok={c.qdevice.state.toLowerCase() === 'connected'}
                  class:lv-err={c.qdevice.state.toLowerCase() !== 'connected'}>QDevice {c.qdevice.host || ''}: {c.qdevice.state}</span>
          {:else if v.nodes % 2 === 0}
            <span class="pill w">{t('cluster.geen_qd')}</span>
          {:else}
            <span class="pill">{t('cluster.oneven')}</span>
          {/if}
        </div>
        {#if !c.qdevice.state && v.nodes % 2 === 0}
          <details class="qd">
            <summary>{t('cluster.qd_waarom')}</summary>
            <p>{t('cluster.qd_p1', { n: v.nodes, q: v.quorum, half: v.nodes / 2 })}</p>
            <p>{t('cluster.qd_p2')}</p>
            {#if data.qnetd?.length > 1}
              <label class="pick">{t('cluster.qd_machine')}
                <select bind:value={qhost}>{#each data.qnetd as q (q.host)}<option value={q.host}>{q.name} ({q.host})</option>{/each}</select>
              </label>
            {/if}
            <ol>
              <li>{t('cluster.qd_op', { x: data.qnetd?.find((q) => q.host === qhost)?.name || t('cluster.de_pi') })}: <CopyCmd cmd="apt install -y corosync-qnetd" /></li>
              <li>{t('cluster.qd_elke', { x: c.nodes.map((n) => n.name).join(', ') })}: <CopyCmd cmd="apt install -y corosync-qdevice" /></li>
              <li>{t('cluster.qd_een')}
                <CopyCmd cmd={`pvecm qdevice setup ${qhost || t('cluster.ip_pi')}`} /></li>
              <li>{t('cluster.qd_controle')} <CopyCmd cmd="pvecm status" /> {t('cluster.qd_controle2')}</li>
            </ol>
          </details>
        {/if}
      {/if}
      {#if c.ha.length}
        <span class="lbl">HA</span>
        <table class="tbl">
          <tbody>
            {#each c.ha as h (h.sid)}
              <tr><td>{h.sid}</td><td class={HA[h.state] || ''}>{h.state}</td><td class="m">{h.node || ''}</td></tr>
            {/each}
          </tbody>
        </table>
      {/if}
      {#if c.ha_error}<p class="m small">HA: {c.ha_error}</p>{/if}
      {#if c.replication.length}
        <span class="lbl">{t('cluster.replicatie')}</span>
        <table class="tbl">
          <tbody>
            {#each c.replication as r (`${r.node}/${r.id}`)}
              <tr>
                <td>{r.id}</td><td class="m">{r.node} → {r.target}</td><td class="m">{sync(r.last_sync)}</td>
                <td class:e={r.fail_count} class:g={!r.fail_count}>{r.fail_count ? t('cluster.mislukt', { n: r.fail_count }) : 'ok'}</td>
              </tr>
              {#if r.error}<tr><td colspan="4" class="e small">{r.error}</td></tr>{/if}
            {/each}
          </tbody>
        </table>
      {/if}
    </div>
  {/each}
</div>

<style>
  .head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; padding: 10px 0 }
  .head .hint { flex: 1; min-width: 240px; font-size: 12px; margin: 0 }
  .when { color: var(--dim); font-size: 12px }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(420px, 100%), 1fr)); gap: 12px }
  .host { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; background: var(--fill); border-left: 3px solid var(--line-2) }
  .host.lv-ok { border-left-color: var(--ok) }
  .host.lv-err { border-left-color: var(--err) }
  .hh { display: flex; gap: 8px; align-items: baseline; margin-bottom: 6px }
  .hh b { color: var(--text-h); font-weight: 500 }
  .hh small, .m { color: var(--muted); font-size: 11.5px }
  .right { margin-left: auto }
  .pill { font-size: 11px; padding: 1px 8px; border-radius: 8px; background: var(--fill-h); color: var(--muted) }
  .pill.lv-ok { color: var(--ok) }
  .pill.lv-err { color: var(--err) }
  .nodes { display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 6px }
  .node { font-size: 12px; padding: 2px 8px; border-radius: 8px; border: 1px solid var(--line-2); display: flex; gap: 6px; align-items: center }
  .node.off { color: var(--err); border-color: rgba(255, 110, 110, .4) }
  .node small { color: var(--muted); font-size: 10.5px }
  .node.odd small { color: var(--mid) }
  .node.odd { border-color: var(--mid) }
  .votes { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12px; margin: 4px 0 }
  .votes .lbl { margin: 0 }
  .pill.w { color: var(--mid) }
  .qd { font-size: 12px; margin: 4px 0 8px; border: 1px dashed var(--line-2); border-radius: 8px; padding: 6px 10px }
  .qd summary { cursor: pointer; color: var(--mid) }
  .qd p { margin: 6px 0; line-height: 1.5 }
  .qd ol { margin: 6px 0; padding-left: 18px }
  .qd li { margin: 6px 0 }
  .pick { display: flex; gap: 8px; align-items: center; margin: 6px 0 }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--err) }
  .dot.on { background: var(--ok) }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12px }
  .tbl td { padding: 4px 6px; border-top: 1px solid var(--line) }
  .g { color: var(--ok) }
  .w { color: var(--mid) }
  .e { color: var(--err) }
  .small { font-size: 11.5px; margin: 2px 0 }
</style>
