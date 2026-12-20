<script>
  import { onMount, untrack } from 'svelte'
  import { api } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dateLocale, t, tHtml } from './i18n.js'

  // Apparaten op het netwerk (ARP en DHCP van OPNsense). Onbekende staan bovenaan; geef ze een naam.
  let data = $state(null)
  let error = $state('')
  let { initialQuery = '' } = $props()
  let q = $state(untrack(() => initialQuery))
  let edit = $state(null)
  let busy = $state('')

  async function load() {
    try { data = await api('/devices'); error = '' } catch (e) { error = e.message }
  }
  onMount(load)

  async function refresh() {
    busy = 'refresh'
    try { await api('/devices/refresh', { method: 'POST' }); await load() } catch (e) { error = e.message } finally { busy = '' }
  }
  async function save(d, body) {
    try { await api(`/devices/${d.mac}`, { method: 'PATCH', body }); edit = null; await load() } catch (e) { error = e.message }
  }
  async function scan(d) {
    busy = d.mac
    try { await api(`/devices/${d.mac}/scan`, { method: 'POST' }); await load() } catch (e) { error = e.message } finally { busy = '' }
  }
  // Onbekende apparaten en het oude adres van een toestel met een privé-adres verdwijnen na 30 dagen vanzelf, tenzij ze
  // een naam, notitie of "volgen" hebben; een ander gekend apparaat niet.
  async function forget(d) {
    if (!(await ask(t('devices.vergeten_vraag', { naam: d.name || d.hostname || d.mac }), { ok: t('groep.vergeten_k'), danger: true }))) return
    try { await api(`/devices/${d.mac}`, { method: 'DELETE' }); edit = null; await load() } catch (e) { error = e.message }
  }
  const PRIVATE = t('devices.prive_uitleg')

  const ago = (ts) => {
    const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000)
    return m < 60 ? `${Math.max(m, 0)} min` : m < 2880 ? t('alg.n_u', { n: Math.floor(m / 60) }) : `${Math.floor(m / 1440)} d`
  }
  let rows = $derived((data?.items || []).filter((d) => {
    const hay = `${d.name || ''} ${d.hostname || ''} ${d.vendor || ''} ${d.ip || ''} ${d.mac} ${d.intf || ''} ${d.private ? t('devices.prive') : ''}`.toLowerCase()
    return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))
  }))
</script>

{#if error}<p class="err">{error}</p>{/if}
<div class="top">
  {#if data}<span class="sum">{@html tHtml('devices.online', { n: data.summary.online, totaal: data.summary.total })}
    {#if data.summary.unknown}<span class="w">· {t('devices.zonder_naam', { n: data.summary.unknown })}</span>{/if}</span>{/if}
  <input class="q" bind:value={q} placeholder={t('devices.zoeken')} />
  <button class="mini" disabled={busy === 'refresh'} onclick={refresh}>{busy === 'refresh' ? t('alg.bezig') : t('devices.ophalen')}</button>
</div>
{#if data?.last?.errors?.length}{#each data.last.errors as e}<p class="e small">{e.source}: {e.error}</p>{/each}{/if}
<table class="tbl">
  <thead><tr><th></th><th>{t('devices.apparaat')}</th><th>IP</th><th>{t('devices.mac')}</th><th>{t('devices.poorten')}</th><th></th></tr></thead>
  <tbody>
    {#each rows as d (d.mac)}
      <tr class:new={!d.known}>
        <td><i class="dot" class:on={d.online} title={d.online ? 'online' : t('devices.laatst', { x: ago(d.last_seen) })}></i></td>
        <td>
          {#if edit?.mac === d.mac}
            <input class="nm" bind:value={edit.name} placeholder={t('devices.naam')} onkeydown={(e) => e.key === 'Enter' && save(d, { name: edit.name, known: true })} />
          {:else}
            <b>{d.name || d.hostname || '—'}</b>{#if !d.known}<span class="tag">{t('alg.nieuw')}</span>{/if}
            {#if d.name && d.hostname && d.hostname !== d.name}<small class="m"> {d.hostname}</small>{/if}
          {/if}
          <small class="m block"><span class="mip">{d.ip || ''} ·{' '}</span>{d.intf || ''} · {t('devices.sinds', { datum: new Date(d.first_seen).toLocaleDateString(dateLocale()) })}</small>
        </td>
        <td class="mono">{d.ip || '—'}</td>
        <td><span class="mono">{d.mac}</span><small class="m block">{#if d.private}<span class="pv" title={PRIVATE}>{t('devices.prive')}</span>{#if d.vendor} · {d.vendor}{/if}{:else}{d.vendor || t('devices.onbekend')}{/if}</small></td>
        <td>
          {#if d.ports?.length}<span class="ports">{#each d.ports as p}<span title={d.port_names[p]}>{p}</span>{/each}</span>
          {:else if d.ports}<small class="m">{t('devices.geen_open')}</small>{/if}
          <label class="chk" title={t('devices.volgen_t')}><input type="checkbox" checked={d.scan}
                 onchange={(e) => save(d, { scan: e.currentTarget.checked })} /> {t('devices.volgen')}</label>
        </td>
        <td class="act">
          {#if edit?.mac === d.mac}
            <button class="mini" onclick={() => save(d, { name: edit.name, known: true })}>{t('alg.bewaren_k')}</button>
          {:else}
            <button class="mini" onclick={() => (edit = { mac: d.mac, name: d.name || d.hostname || '' })}>{t('devices.naam')}</button>
            {#if !d.known}<button class="mini" onclick={() => save(d, { known: true })}>{t('devices.ken_ik')}</button>{/if}
            <button class="mini" disabled={busy === d.mac || !d.ip} onclick={() => scan(d)}>{busy === d.mac ? t('devices.scannen') : 'scan'}</button>
            <button class="mini" onclick={() => forget(d)} title={t('devices.vergeten_t')}>{t('groep.vergeten')}</button>
          {/if}
        </td>
      </tr>
    {:else}
      <tr><td colspan="6" class="m">{data ? t('devices.geen') : t('alg.laden')}</td></tr>
    {/each}
  </tbody>
</table>

<style>
  .top { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 8px }
  .sum { font-size: 13px }
  .sum b { font-size: 17px; color: var(--text-h); font-weight: 500 }
  .q { flex: 1; min-width: 180px }
  .w { color: var(--mid) }
  .e { color: var(--err) }
  .small { font-size: 12px; margin: 2px 0 }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12.5px }
  .tbl th { text-align: left; font-weight: 400; color: var(--muted); font-size: 11.5px; padding: 5px 6px; border-bottom: 1px solid var(--line) }
  .tbl td { padding: 6px; border-bottom: 1px solid var(--line); vertical-align: top }
  .tbl b { font-weight: 500; color: var(--text-h) }
  tr.new td { background: rgba(240, 180, 107, .06) }
  .tag { margin-left: 6px; font-size: 10.5px; padding: 0 6px; border-radius: 6px; background: rgba(240, 180, 107, .16); color: var(--mid) }
  .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--dim); margin-top: 5px }
  .dot.on { background: var(--ok) }
  .m { color: var(--muted); font-size: 11.5px }
  .block { display: block }
  .mono { font-size: 12px }
  .pv { cursor: help; border-bottom: 1px dotted var(--line-2) }
  .ports { display: flex; flex-wrap: wrap; gap: 3px; margin-bottom: 3px }
  .ports span { font-size: 11px; padding: 0 5px; border-radius: 5px; border: 1px solid var(--line-2); color: #a9c7ff }
  .chk { display: flex; gap: 4px; align-items: center; font-size: 11.5px; color: var(--muted) }
  .chk input { width: auto }
  .act { white-space: nowrap; text-align: right }
  .nm { width: 160px }
  .mip { display: none }
  @media (max-width: 700px) {
    .tbl th:nth-child(3), .tbl td:nth-child(3), .tbl th:nth-child(4), .tbl td:nth-child(4) { display: none }
    .mip { display: inline }
    .act { white-space: normal; width: 1% }
    .act button { display: block; width: 100%; margin-bottom: 3px }
  }
</style>
