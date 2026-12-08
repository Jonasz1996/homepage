<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Plugin API-sleutels en verbruik (Jonas, 2026-12-08): per dienst de sleutel (alleen de laatste 4 tekens), geldig of
  // niet, het verbruik vandaag en deze maand tegenover het quotum, en de vervaldatum. Alleen lezen: de sleutels zelf
  // vul je in bij de plugin of in API-beheer. Backend: backend/app/routers/sleutels.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let tab = $state('apps')
  let busy = $state(false)
  let ok = $state('')
  // Cloudservices per app (8/12): instellingen van de extra metingen. Sleutels: leeg laten = ongewijzigd.
  let f = $state({ opensubtitles_url: '', brevo_quotum: 300, anthropic_budget_usd: 0, crowdsec_gedeeld: true })
  let keys = $state({ brevo_key: '', tmdb_key: '', anthropic_admin_key: '' })

  const fill = (x) => {
    d = x
    const i = x.instellingen || {}
    f = { opensubtitles_url: i.opensubtitles_url || '', brevo_quotum: i.brevo_quotum ?? 300,
      anthropic_budget_usd: i.anthropic_budget_usd ?? 0, crowdsec_gedeeld: i.crowdsec_gedeeld ?? true }
  }
  onMount(async () => { try { fill(await api('/sleutels')) } catch (e) { error = e.message } })

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { fill(await fn()); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const vernieuw = () => run(() => api('/sleutels/vernieuwen', { method: 'POST' }))
  const bewaar = () => run(async () => {
    const body = { ...f, brevo_quotum: Number(f.brevo_quotum) || 0, anthropic_budget_usd: Number(f.anthropic_budget_usd) || 0 }
    for (const [k, v] of Object.entries(keys)) if (v.trim()) body[k] = v.trim()
    const r = await api('/sleutels/settings', { method: 'PUT', body })
    keys = { brevo_key: '', tmdb_key: '', anthropic_admin_key: '' }
    return r
  }, 'Bewaard.')
  const wis = (k) => run(async () => {
    const r = await api('/sleutels/settings', { method: 'PUT', body: { ...f, [k]: '' } })
    return r
  }, 'Sleutel gewist.')
  const unsaved = () => {
    if (!d) return false
    const i = d.instellingen || {}
    return Object.values(keys).some((v) => v.trim()) || (f.opensubtitles_url || '') !== (i.opensubtitles_url || '')
      || Number(f.brevo_quotum) !== (i.brevo_quotum ?? 300) || Number(f.anthropic_budget_usd) !== (i.anthropic_budget_usd ?? 0)
      || f.crowdsec_gedeeld !== (i.crowdsec_gedeeld ?? true)
  }
  const ST = { ok: 'ok', geweigerd: 'geweigerd', fout: 'fout', 'niet ingesteld': 'niet ingesteld',
    'nog niet opgehaald': 'nog niet opgehaald', 'niet gemeten': 'niet gemeten' }
  const stLvl = (s) => s === 'ok' ? 'ok' : (s === 'geweigerd' ? 'err' : (s === 'fout' ? 'warn' : ''))
  const usePct = (x) => x.quotum && x.gebruikt !== null && x.gebruikt !== undefined ? Math.min(100, Math.round(100 * x.gebruikt / x.quotum)) : null
  const fmt = (v) => typeof v === 'number' && !Number.isInteger(v) ? v.toFixed(2) : n(v)
  const KEYS = [['brevo_key', 'Brevo API-sleutel', 'api.brevo.com, v3'], ['tmdb_key', 'TMDB-sleutel', 'v3-sleutel of v4-leestoken'],
    ['anthropic_admin_key', 'Anthropic admin-sleutel', 'sk-ant-admin…, alleen voor de kosten']]

  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
  const date = (iso) => iso ? new Date(iso).toLocaleDateString('nl-BE', { day: 'numeric', month: 'short', year: 'numeric' }) : ''
  const n = (x) => (x ?? 0).toLocaleString('nl-BE')
  const days = (iso) => iso ? Math.floor((new Date(iso) - Date.now()) / 86400000) : null
  const STATUS = { ok: 'geldig', geweigerd: 'geweigerd', fout: 'fout', 'geen sleutel': 'geen sleutel', 'nog niet gebruikt': 'nog niet gebruikt' }
  const lvl = (s) => s === 'ok' ? 'ok' : (s === 'geweigerd' ? 'err' : (s === 'fout' || s === 'geen sleutel' ? 'warn' : ''))
  const pct = (r) => r.quotum && (r.per === 'dag' || r.per === 'maand') ? Math.min(100, Math.round(100 * r.gebruikt / r.quotum)) : null
  const apiLvl = (a) => {
    const x = days(a.verloopt)
    if (a.geldig === false || (x !== null && x < 0)) return 'err'
    if ((x !== null && x < 30) || a.fout) return 'warn'
    return a.geldig ? 'ok' : ''
  }
  const apiText = (a) => {
    const x = days(a.verloopt)
    if (x !== null && x < 0) return 'verlopen'
    if (a.geldig === false) return 'geweigerd'
    if (a.geldig) return 'geldig'
    return a.fout ? 'fout' : 'niet gecontroleerd'
  }
</script>

<Modal title="api-sleutels en verbruik" {onclose} guard={unsaved}>
  <p class="hint">Elke dienst die de homepage gebruikt, met de sleutel (alleen de laatste 4 tekens), of hij geldig is, het
    verbruik vandaag en deze maand en de vervaldatum. De sleutels zelf vul je in bij de plugin of in API-beheer.</p>
  <div class="tabs" role="tablist">
    <button role="tab" aria-selected={tab === 'apps'} class:on={tab === 'apps'} onclick={() => (tab = 'apps')}>Per app</button>
    <button role="tab" aria-selected={tab === 'details'} class:on={tab === 'details'} onclick={() => (tab = 'details')}>Details</button>
    <button role="tab" aria-selected={tab === 'inst'} class:on={tab === 'inst'} onclick={() => (tab = 'inst')}>Instellingen</button>
    {#if d}<button class="mini" disabled={busy} onclick={vernieuw}>{busy ? 'Bezig…' : 'Vernieuwen'}</button>{/if}
  </div>
  {#if d && tab === 'apps'}
    <p class="hint small">Uit de inventaris van ClusterForge: welke externe dienst door welke app gebruikt wordt, met wat de
      homepage ervan meet. "Niet gemeten" staat alleen in de inventaris.</p>
    {#each d.per_app as a (a.app)}
      <h3 class="h">{a.app} <span class="hint small">{a.diensten.length}</span></h3>
      <ul class="svc">
        {#each a.diensten as x (x.id)}
          <li>
            <span class="nm"><b>{x.naam}</b>
              {#if x.apps.length > 1}<span class="hint small"> · ook {x.apps.filter((y) => y !== a.app).join(', ')}</span>{/if}</span>
            <span class="st {stLvl(x.status)}">{ST[x.status] || x.status}</span>
            {#if x.verouderd}<span class="tag">verouderd</span>{/if}
            <span class="small">{#if x.sleutel}<code>{x.sleutel}</code> {:else}<span class="hint">sleutel: {x.sleutel_soort}</span> {/if}</span>
            <br /><span class="small" class:hint={x.status === 'niet gemeten' || x.status === 'niet ingesteld'}>{x.tekst}</span>
            {#if usePct(x) !== null}
              <span class="small"> · {fmt(x.gebruikt)} / {fmt(x.quotum)} per {x.per}</span>
              <span class="bar" title="{usePct(x)}%"><span class="fill {usePct(x) >= 80 ? 'warn' : ''}" style="width:{usePct(x)}%"></span></span>
            {/if}
          </li>
        {/each}
      </ul>
    {/each}
  {/if}
  {#if d && tab === 'inst'}
    <p class="hint small">Voor de extra metingen. Sleutels vul je in de sleutelronde in; zonder sleutel staat er "niet ingesteld"
      en vraagt de homepage niets op.</p>
    <label class="lbl" for="sl-os">statusadres van media voor OpenSubtitles (zonder sleutel)</label>
    <input id="sl-os" type="url" bind:value={f.opensubtitles_url} placeholder="http://192.168.x.x/api/status/opensubtitles" autocomplete="off" />
    <label class="lbl" for="sl-bq">Brevo: credits per dag</label>
    <input id="sl-bq" type="number" min="0" bind:value={f.brevo_quotum} />
    <label class="lbl" for="sl-ab">Anthropic: budget per maand in USD (monthly_budget_usd uit ClusterForge, 0 = geen)</label>
    <input id="sl-ab" type="number" min="0" step="1" bind:value={f.anthropic_budget_usd} />
    <label class="chk"><input type="checkbox" bind:checked={f.crowdsec_gedeeld} /> CrowdSec CTI: zelfde sleutel als AI-verslag (gedeeld quotum)</label>
    {#each KEYS as [k, label, ph] (k)}
      <label class="lbl" for="sl-{k}">{label} {d.instellingen[k] ? `(${d.instellingen[k]})` : '(niet ingesteld)'}</label>
      <div class="row">
        <input id="sl-{k}" type="password" bind:value={keys[k]} placeholder={d.instellingen[k] ? 'leeg laten = ongewijzigd' : ph} autocomplete="new-password" />
        {#if d.instellingen[k]}<button class="mini" disabled={busy} onclick={() => wis(k)}>Wissen</button>{/if}
      </div>
    {/each}
    <div class="row"><button class="btn" disabled={busy} onclick={bewaar}>Bewaren</button></div>
    {#if ok}<p class="good">{ok}</p>{/if}
  {/if}
  {#if d && tab === 'details'}
    <h3 class="h">Beveiliging</h3>
    {#if d.diensten.length}
      <div class="tbl" role="table" aria-label="diensten">
        <div class="tr th" role="row"><span role="columnheader">dienst</span><span role="columnheader">sleutel</span><span role="columnheader">status</span><span role="columnheader">vandaag</span><span role="columnheader">maand</span><span role="columnheader">quotum</span></div>
        {#each d.diensten as r (r.dienst)}
          <div class="tr" role="row" class:off={!r.aan}>
            <span role="cell"><b>{r.naam}</b><br /><span class="hint small">{r.plugin_naam}{r.aan ? '' : ' (uit)'}</span></span>
            <span role="cell"><code>{r.sleutel || (r.sleutel_mogelijk ? '—' : 'geen nodig')}</code></span>
            <span role="cell"><span class="st {lvl(r.status)}">{STATUS[r.status] || r.status}</span>
              {#if r.fout}<br /><span class="hint small" title={r.fout}>{r.fout}</span>{/if}
              {#if r.laatst}<br /><span class="hint small">laatst {when(r.laatst)}</span>{/if}</span>
            <span role="cell">{n(r.vandaag)}</span>
            <span role="cell">{n(r.maand)}</span>
            <span role="cell">
              {#if r.quotum}
                {#if pct(r) !== null}
                  {n(r.gebruikt)} / {n(r.quotum)} per {r.per}
                  <span class="bar" title="{pct(r)}%"><span class="fill {pct(r) >= 80 ? 'warn' : ''}" style="width:{pct(r)}%"></span></span>
                {:else}limiet {n(r.quotum)}{/if}
                {#if r.over !== null && r.over !== undefined}<br /><span class="hint small">nog {n(r.over)} over</span>{/if}
              {:else}<span class="hint">—</span>{/if}
            </span>
          </div>
        {/each}
      </div>
    {:else}
      <p class="hint">Nog geen security-plugin aan of gebruikt.</p>
    {/if}

    {#if d.brave}
      <h3 class="h">Zoeken</h3>
      <p class="small"><b>{d.brave.naam}</b> <code>{d.brave.sleutel}</code> <span class="hint">· {d.brave.opmerking}</span></p>
    {/if}

    <h3 class="h">API-beheer</h3>
    {#if d.apis.length}
      <ul class="apis">
        {#each d.apis as a (a.id)}
          <li>
            <b>{a.naam}</b> <span class="hint small">{a.soort}</span>
            <span class="st {apiLvl(a)}">{apiText(a)}</span>
            {#if a.verloopt}<span class="small">verloopt {date(a.verloopt)} ({days(a.verloopt)} d)</span>
            {:else if a.nooit}<span class="hint small">verloopt nooit</span>{/if}
            <br />
            {#each a.sleutels as k (k.naam)}<span class="small key">{k.naam} <code>{k.masker}</code></span>{/each}
            {#if a.fout}<br /><span class="err small">{a.fout}</span>{/if}
          </li>
        {/each}
      </ul>
      <p class="hint small">Geldigheid en vervaldatum komen van de tokencontrole van de worker (twee keer per dag), waar de
        API dat zelf vertelt: Cloudflare, Proxmox, PBS, Home Assistant, GitHub en Authentik.
        {#if d.apis[0].gecontroleerd}Laatst: {when(d.apis[0].gecontroleerd)}.{/if}
        Het verbruik van deze API's telt de homepage niet.</p>
    {:else}
      <p class="hint">Geen API's met een sleutel.</p>
    {/if}
  {:else if !d && !error}
    <p class="hint">Laden…</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .h { margin: 12px 0 4px; font-size: 14px; color: var(--text-h) }
  .tbl { display: grid; font-size: 12.5px; overflow-x: auto }
  .tr { display: grid; grid-template-columns: 1.4fr 1fr 1.3fr .6fr .6fr 1.4fr; gap: 8px; padding: 5px 0;
    border-bottom: 1px solid color-mix(in srgb, var(--mid) 25%, transparent); align-items: start; min-width: 560px }
  .th { color: var(--mid); font-size: 11.5px }
  .off { opacity: .55 }
  .st { font-size: 11.5px; padding: 0 6px; border-radius: 5px; border: 1px solid var(--mid); color: var(--mid) }
  .st.ok { border-color: var(--ok, #8fd6a4); color: var(--ok, #8fd6a4) }
  .st.warn { border-color: var(--warn, #e6b450); color: var(--warn, #e6b450) }
  .st.err { border-color: var(--err, #ff6b6b); color: var(--err, #ff6b6b) }
  .bar { display: block; height: 4px; margin-top: 3px; background: color-mix(in srgb, var(--mid) 25%, transparent); border-radius: 2px }
  .fill { display: block; height: 100%; background: var(--ok, #8fd6a4); border-radius: 2px }
  .fill.warn { background: var(--warn, #e6b450) }
  .apis { margin: 0; padding-left: 16px; font-size: 12.5px; display: grid; gap: 6px }
  .key { margin-right: 10px }
  .small { font-size: 12px }
  .tabs { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 6px 0 }
  .tabs button[role=tab] { background: none; border: 1px solid color-mix(in srgb, var(--mid) 40%, transparent); color: var(--mid);
    border-radius: 6px; padding: 2px 10px; cursor: pointer; font: inherit; font-size: 12.5px }
  .tabs button.on { color: var(--text-h); border-color: var(--accent-c, var(--mid)) }
  .svc { margin: 0; padding-left: 16px; font-size: 12.5px; display: grid; gap: 6px }
  .svc .st { margin-left: 6px }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--mid); color: var(--mid); border-radius: 5px }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 12.5px; margin-top: 8px }
  .row { display: flex; gap: 6px; align-items: center }
  .good { color: var(--ok, #8fd6a4) }
</style>
