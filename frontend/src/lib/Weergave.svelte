<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dash } from './dash.svelte.js'
  import Modal from './Modal.svelte'
  import TaalKeuze from './TaalKeuze.svelte'
  import { applyWall, shrink } from './wall.js'
  import { applyThema } from './thema.js'

  // Instellingen → Weergave: een eigen achtergrond (uploaden of van een adres), met of zonder de effecten van aiverslag
  // erboven. Geldt voor elk toestel. Of de effecten bewegen, blijft per toestel (Effecten in het menu).
  let { onclose } = $props()

  let cfg = $state(null)
  let url = $state('')
  let busy = $state(false)
  let error = $state('')
  let file = $state()
  let saveTimer

  // Klok en weer bovenaan (ronde 3 nr. 8).
  let kw = $state(null)
  let kwMsg = $state('')
  let kwError = $state('')
  async function saveKw(e) {
    e?.preventDefault()
    kwMsg = ''
    const num = (v) => (v === '' || v == null ? null : Number(String(v).replace(',', '.')))
    try {
      kw = await api('/klokweer', { method: 'PUT', body: { klok: kw.klok, weer: kw.weer, plaats: kw.plaats || '', lat: num(kw.lat), lon: num(kw.lon) } })
      kwError = ''
      kwMsg = kw.nu?.error ? kw.nu.error : 'Opgeslagen.'
      window.dispatchEvent(new Event('hp:klokweer'))
    } catch (err) { kwError = err.message }
  }

  // Een plaats op naam zoeken (ronde 5 nr. 4): pas bij "zoeken" gaat de naam naar Open-Meteo.
  let zoek = $state('')
  let gevonden = $state(null)
  async function zoekPlaats() {
    kwError = ''
    gevonden = null
    try { gevonden = await api(`/klokweer/zoek?q=${encodeURIComponent(zoek.trim())}`) } catch (err) { kwError = err.message }
  }
  function kies(p) {
    kw.plaats = p.naam
    kw.lat = p.lat
    kw.lon = p.lon
    gevonden = null
    zoek = ''
    saveKw()
  }

  // Zoekmachine voor ?vraag in het zoekveld (ronde 5 nr. 5).
  let zm = $state(null)
  let zmMsg = $state('')
  let zmError = $state('')
  async function saveZm(e) {
    e?.preventDefault()
    zmMsg = ''
    try {
      zm = await api('/zoekmachine', { method: 'PUT', body: { soort: zm.soort, adres: zm.adres || '' } })
      zmError = ''
      zmMsg = `Opgeslagen: ?vraag zoekt met ${zm.naam}.`
    } catch (err) { zmError = err.message }
  }

  // De vier delen tegelijk laden (ronde 6 nr. 7): het venster wacht niet meer op de traagste na elkaar.
  onMount(() => Promise.all([
    api('/zoekmachine').then((r) => { zm = r }, () => { /* oudere backend */ }),
    api('/klokweer').then((r) => { kw = r }, () => { /* oudere backend */ }),
    api('/achtergrond').then((r) => { cfg = r }, (e) => { error = e.message }),
    api('/thema').then((r) => { thema = r; adres = r.adres || '' }, (e) => { tError = e.message }),
  ]))

  // Thema uit cssthema: alleen de kleuren, randen, vormen en het lettertype (de --alg-*-tokens).
  let thema = $state(null)
  let adres = $state('')
  let tBusy = $state(false)
  let tError = $state('')
  const VARIANTEN = [['alg-kern', 'standaard'], ['alg-var-nord', 'Nord'], ['alg-var-dracula', 'Dracula'],
    ['alg-var-catppuccin', 'Catppuccin'], ['alg-var-gruvbox', 'Gruvbox'], ['alg-var-oceaan', 'Oceaan']]
  let origin = $derived.by(() => {
    try {
      const u = new URL(adres.trim())
      return /^https?:$/.test(u.protocol) ? u.origin : ''
    } catch { return '' }
  })
  const SWATCH = ['--alg-achtergrond-kleur', '--alg-glas', '--alg-knop', '--alg-tekst', '--alg-ok', '--alg-fout',
    '--alg-waarschuwing', '--alg-info']
  let count = $derived(Object.keys(thema?.tokens || {}).length)

  async function tRun(fn) {
    tBusy = true; tError = ''
    try {
      thema = await fn()
      applyThema(thema)
    } catch (e) {
      tError = e.message
    } finally {
      tBusy = false
    }
  }
  const zetThema = (aan) => tRun(() => api('/thema', { method: 'PUT', body: { aan, adres: adres.trim() } }))
  const vernieuw = () => tRun(() => api('/thema/vernieuwen', { method: 'POST' }))

  async function run(fn) {
    busy = true; error = ''
    try {
      cfg = await fn()
      applyWall(cfg)
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  const upload = (f) => run(async () => api('/achtergrond/beeld', { method: 'POST', body: await shrink(f) }))
  const fetchUrl = () => run(() => api('/achtergrond/url', { method: 'POST', body: { url: url.trim() } }))
  const remove = () => run(() => api('/achtergrond/beeld', { method: 'DELETE' }))

  function pick(e) {
    const f = e.currentTarget.files?.[0]
    e.currentTarget.value = ''
    if (f) upload(f)
  }

  // Schuiven en vinkjes: meteen tonen, kort daarna bewaren.
  function change() {
    applyWall(cfg)
    clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      const { effecten, dimmen, vervagen } = cfg
      api('/achtergrond', { method: 'PUT', body: { effecten, dimmen: +dimmen, vervagen: +vervagen } })
        .then((r) => { cfg = r; applyWall(r) })
        .catch((e) => { error = e.message })
    }, 400)
  }

  const when = (iso) => new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
</script>

<Modal title="weergave" {onclose}>
  <TaalKeuze />
  <h3 class="h th">Achtergrond</h3>
  <p class="hint">Een eigen foto of afbeelding achter het dashboard, op elk toestel. Kies of de effecten van aiverslag
    (de radiale gloed, scanlijnen en zwevende punten) erboven komen of niet.</p>

  {#if cfg}
    {#if cfg.beeld}
      <div class="pv" style="background-image: url(&quot;{cfg.beeld.url}&quot;)">
        <span>{cfg.beeld.bron ? 'van ' + cfg.beeld.bron : 'geüpload'} · {when(cfg.beeld.sinds)}</span>
      </div>
    {:else}
      <p class="hint">Nu: de gewone achtergrond van aiverslag.</p>
    {/if}

    <span class="lbl">afbeelding uploaden</span>
    <div class="row">
      <input bind:this={file} type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/avif" hidden onchange={pick} />
      <button class="btn" disabled={busy} onclick={() => file.click()}>Kies een afbeelding…</button>
      {#if cfg.beeld}<button class="btn alt danger" disabled={busy} onclick={remove}>Terug naar standaard</button>{/if}
    </div>

    <label class="lbl" for="wg-url">of van een adres</label>
    <form class="row" onsubmit={(e) => { e.preventDefault(); if (url.trim()) fetchUrl() }}>
      <input id="wg-url" type="url" placeholder="https://…/achtergrond.jpg" bind:value={url} />
      <button class="btn alt" disabled={busy || !url.trim()}>Ophalen</button>
    </form>
    <p class="hint small">Het dashboard haalt de afbeelding één keer op en bewaart ze zelf (werkt ook met een adres op je
      LAN). PNG, JPEG, WebP, GIF of AVIF.</p>

    {#if busy}<p class="hint">Bezig…<span class="cur"></span></p>{/if}
    {#if error}<p class="err">{error}</p>{/if}

    {#if cfg.beeld}
      <span class="lbl">effecten erboven</span>
      <label class="chk"><input type="checkbox" bind:checked={cfg.effecten} onchange={change} />
        gloed, scanlijnen en zwevende punten over de afbeelding</label>
      {#if cfg.effecten && !dash.fx}
        <p class="hint small">Op dit toestel staan de effecten uit (menu → Effecten): dan zie je ze hier ook niet.</p>
      {/if}

      <label class="lbl" for="wg-dim">dimmen: {cfg.dimmen}%</label>
      <input id="wg-dim" class="rng" type="range" min="0" max="90" step="5" bind:value={cfg.dimmen} oninput={change} />
      <label class="lbl" for="wg-blur">vervagen: {cfg.vervagen} px</label>
      <input id="wg-blur" class="rng" type="range" min="0" max="20" step="1" bind:value={cfg.vervagen} oninput={change} />
      <p class="hint small">Dimmen houdt de tegels leesbaar op een drukke of lichte foto.</p>
    {/if}
  {:else if !error}
    <p class="hint">Laden…<span class="cur"></span></p>
  {:else}
    <p class="err">{error}</p>
  {/if}

  {#if kw}
    <h3 class="h th">Klok en weer</h3>
    <form onsubmit={saveKw}>
      <label class="chk"><input type="checkbox" bind:checked={kw.klok} onchange={saveKw} /> klok en datum bovenaan</label>
      <label class="chk"><input type="checkbox" bind:checked={kw.weer} /> het weer van nu (Open-Meteo, geen sleutel nodig)</label>
      {#if kw.weer}
        <div class="row">
          <input aria-label="plaats zoeken" placeholder="plaats zoeken, bv. Gent" bind:value={zoek} maxlength="60"
                 onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (zoek.trim().length >= 2) zoekPlaats() } }} />
          <button type="button" class="mini" disabled={zoek.trim().length < 2} onclick={zoekPlaats}>zoeken</button>
        </div>
        {#if gevonden}
          {#if gevonden.length}
            <ul class="plaatsen">
              {#each gevonden as p, i (i)}
                <li><button type="button" class="mini" onclick={() => kies(p)}>{p.naam}</button>
                  <small>{[p.streek, p.land].filter(Boolean).join(', ')} · {p.lat}, {p.lon}</small></li>
              {/each}
            </ul>
          {:else}<p class="hint small">Niets gevonden voor die naam.</p>{/if}
        {/if}
        <div class="row">
          <input aria-label="plaats" placeholder="plaats (alleen om te tonen)" bind:value={kw.plaats} maxlength="60" />
          <input aria-label="breedtegraad" placeholder="breedte, bv. 51.05" bind:value={kw.lat} inputmode="decimal" />
          <input aria-label="lengtegraad" placeholder="lengte, bv. 3.72" bind:value={kw.lon} inputmode="decimal" />
          <button class="btn">Opslaan</button>
        </div>
        <p class="hint small">De container vraagt het weer hoogstens 4 keer per uur aan api.open-meteo.com, met alleen deze
          coördinaten (afgerond op ~1 km). Zoek je een plaats op naam, dan gaat alleen die naam naar
          geocoding-api.open-meteo.com, en pas als je op zoeken drukt. Of vul de coördinaten zelf in.</p>
      {/if}
    </form>
    {#if kwMsg}<p class="hint small">{kwMsg}</p>{/if}
    {#if kwError}<p class="err">{kwError}</p>{/if}
  {/if}

  {#if zm}
    <h3 class="h th">Zoeken op het web</h3>
    <form onsubmit={saveZm}>
      <p class="hint small">Begin je zoekterm in het zoekveld met <code>?</code>, dan zoekt Enter op het web met:</p>
      <div class="row">
        <select aria-label="zoekmachine" bind:value={zm.soort} onchange={() => { if (zm.soort !== 'searxng') saveZm() }}>
          {#each zm.keuzes as k (k.soort)}<option value={k.soort}>{k.naam}</option>{/each}
        </select>
        {#if zm.soort === 'searxng'}
          <input aria-label="adres van SearXNG" placeholder="https://zoek.voorbeeld.be" bind:value={zm.adres} maxlength="300" />
          <button class="btn">Opslaan</button>
        {/if}
      </div>
    </form>
    {#if zmMsg}<p class="hint small">{zmMsg}</p>{/if}
    {#if zmError}<p class="err">{zmError}</p>{/if}
  {/if}

  <h3 class="h th">Thema uit cssthema</h3>
  <p class="hint">Dezelfde kleuren, randen, vormen en hetzelfde lettertype als je andere apps: het dashboard neemt de
    tokens (<code>--alg-*</code>) over van een thema dat cssthema publiceert. De regels zelf niet, die zijn voor andere apps.
    Een nieuwe versie in cssthema komt binnen het uur vanzelf door.</p>

  {#if thema}
    {#if thema.aan && count}
      <div class="sw" aria-label="kleuren van het thema">
        {#each SWATCH.filter((k) => thema.tokens[k]) as k (k)}<span title={k} style="background: var({k})"></span>{/each}
      </div>
      <p class="hint small">Aan: {count} tokens uit <code>{thema.adres}</code>{#if thema.opgehaald}, opgehaald
        {when(thema.opgehaald)}{/if}.</p>
      {#if thema.fout}<p class="err">Laatste keer ophalen mislukt: {thema.fout}. De vorige kleuren blijven staan.</p>{/if}
    {:else}
      <p class="hint small">Nu: de eigen stijl van het dashboard (aiverslag).</p>
    {/if}

    <label class="lbl" for="wg-thema">adres van het thema</label>
    <form class="row" onsubmit={(e) => { e.preventDefault(); if (adres.trim()) zetThema(true) }}>
      <input id="wg-thema" type="url" placeholder="https://css.jouwdomein.be/host/homepage.jouwdomein.be.css" bind:value={adres} />
      <button class="btn" disabled={tBusy || !adres.trim()}>{thema.aan ? 'Toepassen' : 'Aanzetten'}</button>
    </form>
    {#if origin}
      <div class="chips">
        {#each VARIANTEN as [slug, label] (slug)}
          <button type="button" class="chip" onclick={() => (adres = `${origin}/${slug}.css`)}>{label}</button>
        {/each}
        <button type="button" class="chip" title="alles wat cssthema voor deze host geeft (pagina Hosts)"
          onclick={() => (adres = `${origin}/host/${location.hostname}.css`)}>host {location.hostname}</button>
      </div>
    {/if}
    <p class="hint small">Een thema op het publieke CSS-adres van cssthema (<code>PUBLIC_BASE_URL</code>): een kleurvariant
      zoals <code>/alg-var-nord.css</code>, <code>/alg-kern.css</code>, of <code>/host/&lt;naam&gt;.css</code> om te volgen
      wat je op de pagina Hosts koppelt. De container haalt het op (een adres op je LAN werkt ook). Krijgt het dashboard
      in NPM de <code>sub_filter</code>-regel van cssthema, zet dan in cssthema de koppeling van deze host uit: die regels
      zijn niet voor het dashboard gemaakt.</p>

    <div class="row">
      {#if thema.aan}
        <button class="btn alt" disabled={tBusy} onclick={vernieuw}>↻ nu opnieuw ophalen</button>
        <button class="btn alt danger" disabled={tBusy} onclick={() => zetThema(false)}>Uit (eigen stijl)</button>
      {/if}
    </div>
    {#if tBusy}<p class="hint">Bezig…<span class="cur"></span></p>{/if}
    {#if tError}<p class="err">{tError}</p>{/if}
  {:else if tError}
    <p class="err">{tError}</p>
  {/if}
</Modal>

<style>
  .plaatsen { list-style: none; padding: 0; margin: 6px 0; display: grid; gap: 4px }
  .plaatsen li { display: flex; gap: 8px; align-items: baseline; font-size: 13px }
  .plaatsen small { color: var(--muted) }
  .h { margin: 0 0 4px; font-size: 14px; color: var(--text-h) }
  .pv { height: 150px; border-radius: 10px; border: 1px solid var(--line-2); background: center/cover no-repeat;
        display: flex; align-items: flex-end; margin-bottom: 6px; overflow: hidden }
  .pv span { font-size: 11.5px; padding: 4px 8px; background: rgba(0, 0, 0, .65); color: var(--muted); width: 100%;
             overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  form.row input { flex: 1 }
  .rng { width: 100%; accent-color: #bbb }
  .small { font-size: 12px; margin-top: 6px }
  .th { margin-top: 22px; padding-top: 14px; border-top: 1px solid var(--line) }
  .sw { display: flex; gap: 6px; margin: 6px 0 2px; flex-wrap: wrap }
  .sw span { width: 26px; height: 26px; border-radius: 6px; border: 1px solid var(--line-2) }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px }
  .chip { font-size: 12px; padding: 3px 9px; border-radius: 999px; border: 1px solid var(--line-2);
          background: var(--fill); color: var(--text); cursor: pointer; max-width: 100%; overflow: hidden;
          text-overflow: ellipsis; white-space: nowrap }
  .chip:hover { background: var(--fill-h) }
</style>
