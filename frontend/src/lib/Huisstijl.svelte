<script>
  import { t } from './i18n.js'
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { dash } from './dash.svelte.js'
  import Modal from './Modal.svelte'
  import { applyHuisstijl } from './huisstijl.svelte.js'
  import { loadPlugins } from './plugins.svelte.js'
  import { hexToRgb, rgbToHex, PALET } from './huisstijl.js'
  import { shrink } from './wall.js'

  // Instellingen → Huisstijl (plugins, Jonas 2026-12-07): eigen logo, naam en accentkleur, met een live voorbeeld.
  // De achtergrond zelf staat in Weergave. Je eigen login en de knop van Authentik zijn geen plugin: die werken altijd.
  let { onclose } = $props()

  let cfg = $state(null)
  let plugins = $state([])
  let accent = $state('#aaaaaa')
  let rgb = $state([170, 170, 170])
  let titel = $state('')
  let url = $state('')
  let busy = $state(false)
  let error = $state('')
  let msg = $state('')
  let file = $state()

  function fill(r) {
    cfg = r
    accent = r.accent || '#aaaaaa'
    rgb = hexToRgb(accent).split(', ').map(Number)
    titel = r.titel || ''
    applyHuisstijl(r)
  }

  onMount(async () => {
    try {
      fill(await api('/huisstijl'))
      plugins = await api('/plugins')
    } catch (e) { error = e.message }
  })

  // Live voorbeeld: meteen op het hele dashboard, pas bewaard met "opslaan". Sluiten zonder opslaan zet terug.
  function preview(hex) {
    accent = hex
    rgb = hexToRgb(hex).split(', ').map(Number)
    applyHuisstijl({ ...cfg, actief: true, accent: hex, titel })
  }
  const fromRgb = () => preview(rgbToHex(rgb))

  async function run(fn, ok = '') {
    busy = true; error = ''; msg = ''
    try {
      fill(await fn())
      msg = ok
    } catch (e) { error = e.message } finally { busy = false }
  }
  const save = () => run(() => api('/huisstijl', { method: 'PUT', body: { accent, titel: titel.trim() } }), 'Opgeslagen.')
  const reset = () => run(() => api('/huisstijl', { method: 'PUT', body: { accent: null, titel: titel.trim() } }), 'Terug naar de gewone kleur.')
  const upload = (f) => run(async () => api('/huisstijl/logo', { method: 'POST', body: await shrink(f, 512, 500_000) }))
  const fetchUrl = () => run(() => api('/huisstijl/logo/url', { method: 'POST', body: { url: url.trim() } }))
  const removeLogo = () => run(() => api('/huisstijl/logo', { method: 'DELETE' }))

  function pick(e) {
    const f = e.currentTarget.files?.[0]
    e.currentTarget.value = ''
    if (f) upload(f)
  }

  async function toggle(p) {
    error = ''
    try {
      plugins = await withReauth(() => api(`/plugins/${p.key}`, { method: 'PUT', body: { aan: !p.aan } }))
      fill(await api('/huisstijl'))
      loadPlugins()
      window.dispatchEvent(new Event('hp:widgets'))
    } catch (e) { error = e.message }
  }

  function close() {
    if (cfg) applyHuisstijl(cfg) // een niet bewaarde kleur terugzetten
    onclose?.()
  }

  let aan = $derived(cfg?.plugins?.huisstijl)
  // Alleen een kleur of naam die nog niet bewaard is, vraagt bij sluiten om bevestiging (de rest bewaart meteen).
  const unsaved = () => !!cfg && aan && (accent !== (cfg.accent || '#aaaaaa') || titel.trim() !== (cfg.titel || ''))
</script>

<Modal title="huisstijl" onclose={close} guard={unsaved}>
  <h3 class="h">Plugins</h3>
  <ul class="pl">
    {#each plugins as p (p.key)}
      <li>
        <label class="chk"><input type="checkbox" checked={p.aan} onchange={() => toggle(p)} aria-label="Plugin {p.naam}" />
          <b>{p.naam}</b></label>
        {#if p.experimental}<span class="exp" title={t('plugin.experimental.title')}>{t('plugin.experimental')}</span>{/if}
        <span class="hint small">{p.uitleg}</span>
      </li>
    {/each}
  </ul>
  <p class="hint small">Aanmelden met je eigen wachtwoord en 2FA is geen plugin en werkt altijd. Inloggen met Authentik
    zet je aan onder ⚿ → authentik; een Authentik-account koppel je daar zelf aan je account (nooit vanzelf).</p>

  {#if cfg && aan}
    <h3 class="h th">Accentkleur</h3>
    <div class="palet" role="group" aria-label="palet">
      {#each PALET as c (c)}
        <button class="sw" class:sel={c === accent} style="background: {c}" aria-label="kleur {c}" onclick={() => preview(c)}></button>
      {/each}
    </div>
    <div class="row rgb">
      <input type="color" value={accent} oninput={(e) => preview(e.currentTarget.value)} aria-label="Kleurkiezer" />
      {#each ['R', 'G', 'B'] as k, i (k)}
        <label>{k} <input type="number" min="0" max="255" bind:value={rgb[i]} oninput={fromRgb} aria-label="{k} (0-255)" /></label>
      {/each}
      <code>{accent}</code>
    </div>

    <label class="lbl" for="hs-titel">naam (titel van het tabblad en het loginscherm)</label>
    <input id="hs-titel" maxlength="40" placeholder="homepage" bind:value={titel} />

    <h3 class="h th">Logo</h3>
    <div class="row">
      <input bind:this={file} type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/avif" hidden onchange={pick} />
      <button class="btn alt" disabled={busy} onclick={() => file.click()}>Kies een logo…</button>
      {#if cfg.logo}<button class="btn alt danger" disabled={busy} onclick={removeLogo}>Logo weg</button>{/if}
    </div>
    <form class="row" onsubmit={(e) => { e.preventDefault(); if (url.trim()) fetchUrl() }}>
      <input type="url" placeholder="https://…/logo.png" bind:value={url} aria-label="Logo van een adres" />
      <button class="btn alt" disabled={busy || !url.trim()}>Ophalen</button>
    </form>
    <p class="hint small">PNG, JPEG, WebP, GIF of AVIF (geen SVG), hoogstens 500 kB; een grote foto wordt eerst verkleind.</p>

    <h3 class="h th">Voorbeeld</h3>
    <div class="pv" aria-label="voorbeeld" style="--accent: {rgb.join(', ')}">
      <div class="bar">
        {#if cfg.logo}<img src={cfg.logo.url} alt="" />{/if}
        <span>{titel.trim() || 'homepage'}</span>
      </div>
      <div class="tile"><i class="dot"></i> Plex <small>bereikbaar</small></div>
      <button class="btn" tabindex="-1">Knop</button>
    </div>

    <div class="row">
      <button class="btn" disabled={busy} onclick={save}>opslaan</button>
      {#if cfg.accent}<button class="btn alt" disabled={busy} onclick={reset}>gewone kleur</button>{/if}
      <button class="btn alt" onclick={() => dash.open('weergave')}>achtergrond…</button>
    </div>
  {:else if cfg}
    <p class="hint">De plugin Huisstijl staat uit: het dashboard toont de gewone kleuren.</p>
  {/if}
  {#if msg}<p class="ok" role="status">{msg}</p>{/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .exp { display: inline-block; margin-left: 6px; padding: 0 6px; border-radius: 6px; font-size: 10.5px;
         border: 1px solid var(--mid, #c90); color: var(--mid, #c90); vertical-align: middle }
  .pl { list-style: none; padding: 0; margin: 0 0 6px }
  .pl li { display: flex; flex-direction: column; margin: 6px 0 }
  .palet { display: flex; flex-wrap: wrap; gap: 8px; margin: 6px 0 10px }
  .sw { width: 26px; height: 26px; border-radius: 50%; border: 2px solid var(--line-2); cursor: pointer; padding: 0 }
  .sw.sel { border-color: var(--text-h); box-shadow: 0 0 0 2px rgba(var(--accent), .5) }
  .rgb { align-items: center; gap: 8px; flex-wrap: wrap }
  .rgb input[type=number] { width: 62px; background: var(--fill); color: var(--text-h); border: 1px solid var(--line-2);
                            border-radius: 6px; padding: 4px 6px }
  .rgb input[type=color] { width: 44px; height: 32px; padding: 0; border: 0; background: none }
  .pv { border: 1px solid var(--line); border-radius: var(--radius); padding: 12px; margin: 6px 0 12px;
        display: grid; gap: 10px; background: var(--card) }
  .pv .bar { display: flex; align-items: center; gap: 8px; color: rgb(var(--accent)); font-weight: 600 }
  .pv .bar img { height: 24px; max-width: 120px; object-fit: contain }
  .pv .tile { border: 1px solid rgba(var(--accent), .45); border-radius: 10px; padding: 8px 10px;
              box-shadow: 0 0 12px rgba(var(--accent), .25) }
  .pv .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--ok) }
  .pv .btn { justify-self: start; border-color: rgb(var(--accent)) }
  .ok { color: var(--ok); font-size: 12.5px }
</style>
