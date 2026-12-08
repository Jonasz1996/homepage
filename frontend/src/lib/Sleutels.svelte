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

  onMount(async () => { try { d = await api('/sleutels') } catch (e) { error = e.message } })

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

<Modal title="api-sleutels en verbruik" {onclose}>
  <p class="hint">Elke dienst die de homepage gebruikt, met de sleutel (alleen de laatste 4 tekens), of hij geldig is, het
    verbruik vandaag en deze maand en de vervaldatum. De sleutels zelf vul je in bij de plugin of in API-beheer.</p>
  {#if d}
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
  {:else if !error}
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
</style>
