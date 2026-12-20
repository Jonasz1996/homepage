<script>
  import { api, withReauth } from './api.js'
  import Modal from './Modal.svelte'
  import { iconIsMono, iconUrl } from './icons.js'
  import { t } from './i18n.js'

  let { pages, onclose, ondone } = $props()

  let text = $state('')
  let target = $state('new')
  let pageName = $state('Homelab')
  let error = $state('')
  let result = $state(null)
  let busy = $state(false)
  // Voorvertoning (ronde 12 nr. 5): wat er zou komen, zonder iets te bewaren.
  let preview = $state(null)
  // Ronde 13 nr. 10: wat je in de voorvertoning uitvinkt ("pagina.groep.tegel") komt niet mee.
  let off = $state({})
  const nOff = $derived(Object.values(off).filter(Boolean).length)
  // Ronde 14 nr. 10: een vinkje bij de groep zet al zijn tegels aan of uit (staat er een uit, dan eerst alles aan).
  const keys = (pi, gi, g) => g.services.map((_, si) => `${pi}.${gi}.${si}`)
  function toggleGroup(pi, gi, g) {
    const ks = keys(pi, gi, g)
    const allOn = ks.every((k) => !off[k])
    off = { ...off, ...Object.fromEntries(ks.map((k) => [k, allOn])) }
  }

  // Ronde 16 nr. 5: zoeken in een lange voorvertoning (honderden bladwijzers). Op naam, check of groep; de vinkjes
  // van wat je niet ziet blijven zoals ze staan.
  let zoek = $state('')
  const q = $derived(zoek.trim().toLowerCase())
  const hit = (g, s) => !q || [s.name, s.check, s.skip, s.lost, g.name, ...(s.tags || []).map((t) => `#${t}`)].some((x) => (x || '').toLowerCase().includes(q))
  const nHits = $derived(preview && q ? preview.pages.reduce((n, p) => n + p.groups.reduce((m, g) =>
    m + g.services.filter((s) => hit(g, s)).length, 0), 0) : 0)

  async function look() {
    busy = true
    error = ''
    try {
      preview = await api('/import/preview', { method: 'POST', body: { yaml: text } })
      zoek = ''
      // Ronde 15 nr. 2: wat al op het dashboard staat (zelfde adres of checkdoel) staat standaard uit.
      off = {}
      preview.pages.forEach((p, pi) => p.groups.forEach((g, gi) => g.services.forEach((s, si) => {
        if (s.exists) off[`${pi}.${gi}.${si}`] = true
      })))
    } catch (err) {
      error = err.message
      preview = null
    } finally {
      busy = false
    }
  }

  async function pick(e) {
    const f = e.currentTarget.files?.[0]
    if (f) text = await f.text()
    preview = null
  }

  // Ronde 13 nr. 6: een bestand op het tekstvak laten vallen. Gesleepte tekst (geen bestand) laat de browser zelf doen.
  let dragging = $state(false)
  const hasFile = (e) => [...(e.dataTransfer?.types || [])].includes('Files')
  function over(e) {
    if (!hasFile(e)) return
    e.preventDefault()
    dragging = true
  }
  async function drop(e) {
    if (!hasFile(e)) return
    e.preventDefault()
    dragging = false
    const f = e.dataTransfer.files?.[0]
    if (!f) return
    text = await f.text()
    preview = null
    error = ''
  }

  async function go(e) {
    e.preventDefault()
    busy = true
    error = ''
    try {
      // Van buitenaf vragen tegels met een integratie (die zelf iets ophalen) een verse 2FA.
      result = await withReauth(() => api('/import', {
        method: 'POST',
        body: {
          yaml: text, page_id: target === 'new' ? null : Number(target), page_name: pageName,
          // Alleen met een voorvertoning van deze tekst: elke wijziging aan de tekst wist ze (en dus ook de vinkjes).
          skip: preview ? Object.keys(off).filter((k) => off[k]) : [],
        },
      }))
      ondone(result)
    } catch (err) {
      error = err.message
    } finally {
      busy = false
    }
  }
</script>

<Modal title={t('import.titel')} {onclose} wide>
  <p class="hint">{@html t('import.uitleg')}</p>
  <form onsubmit={go}>
    <input type="file" accept=".yaml,.yml,.json,.conf,.html,.htm,text/yaml,application/json,text/html" onchange={pick} />
    <label class="lbl" for="imp-text">{t('import.tekst')}</label>
    <textarea id="imp-text" class:dragging bind:value={text} rows="14" required oninput={() => (preview = null)}
      ondragover={over} ondragleave={() => (dragging = false)} ondrop={drop}></textarea>
    <div class="row two">
      <div>
        <label class="lbl" for="imp-target">{t('import.toevoegen_aan')}</label>
        <select id="imp-target" bind:value={target}>
          <option value="new">{t('import.nieuwe_pagina')}</option>
          {#each pages as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
        </select>
      </div>
      {#if target === 'new'}
        <div>
          <label class="lbl" for="imp-name">{t('import.naam_pagina')}</label>
          <input id="imp-name" bind:value={pageName} maxlength="80" />
        </div>
      {/if}
    </div>
    <p class="err">{error}</p>
    {#if preview}
      <div class="preview" aria-label={t('import.voorvertoning_k')}>
        <p class="hint">{t('import.telling', { n: preview.services, checks: preview.checks })}{#if preview.skipped}, <b>{t('import.zonder_check', { n: preview.skipped })}</b>{/if}{#if preview.existing}, {t('import.bestaan', { n: preview.existing })}{/if}{#if preview.lost}, <b>{t('import.lost', { n: preview.lost })}</b> {t('import.lost2')}{/if}.{#if preview.truncated} {t('import.ingekort')}{/if}
          {t('import.vink_uit')}{#if nOff}: <b>{t('import.n_niet', { n: nOff })}</b>{/if}.</p>
        {#if preview.services > 15}
          <div class="zoek"><input type="search" bind:value={zoek} placeholder={t('import.zoeken')} aria-label={t('import.zoeken_lbl')} />
            {#if q}<span class="hint" role="status">{t('import.gevonden', { n: nHits })}</span>{/if}</div>
        {/if}
        {#each preview.pages as p, pi (pi)}
          {#if p.name && (!q || p.groups.some((g) => g.services.some((s) => hit(g, s))))}<div class="pg">{p.name}</div>{/if}
          {#each p.groups as g, gi (gi)}
            {#if !q || g.services.some((s) => hit(g, s))}
            {@const ks = keys(pi, gi, g)}
            {@const nGroupOff = ks.filter((k) => off[k]).length}
            <div class="grp">{#if ks.length}<label><input type="checkbox" checked={nGroupOff === 0}
              indeterminate={nGroupOff > 0 && nGroupOff < ks.length} onchange={() => toggleGroup(pi, gi, g)}
              aria-label={t('import.groep', { naam: g.name })} /> {g.name}</label>{:else}{g.name}{/if}</div>
            <ul>
              {#each g.services as s, si (si)}
                {@const k = `${pi}.${gi}.${si}`}
                {#if hit(g, s)}
                <li class:skip={s.skip} class:off={off[k]}><label class="nm"><input type="checkbox" checked={!off[k]}
                  onchange={(e) => (off = { ...off, [k]: !e.currentTarget.checked })} />{#if iconUrl(s.icon)}<img class="ic" class:mono={iconIsMono(s.icon)} src={iconUrl(s.icon)} alt="" loading="lazy" title={s.icon} onerror={(e) => (e.currentTarget.style.visibility = 'hidden')} />{:else}<span class="ic"></span>{/if} {s.name}</label>
                  {#if s.exists}<span class="tag">{t('npmimport.bestaat')}</span>{/if}
                  {#if s.check}<code>{s.check}</code>{#if s.lost}<span class="lost">{s.lost}</span>{/if}{:else if s.skip}<span class="why">{s.skip}</span>{:else}<span class="why">{t('import.link')}</span>{/if}{#each s.tags || [] as tg (tg)}<span class="tag lbl">#{tg}</span>{/each}</li>
                {/if}
              {/each}
            </ul>
            {/if}
          {/each}
        {/each}
      </div>
    {/if}
    {#if result}<p class="ok">{t('import.klaar', { groepen: result.groups, n: result.services })}</p>
      {#if result.checks_skipped?.length}<p class="hint">{t('import.overgeslagen', { n: result.checks_skipped.length, namen: result.checks_skipped.slice(0, 8).join(', ') + (result.checks_skipped.length > 8 ? ' …' : '') })}</p>{/if}
    {/if}
    <div class="row">
      <button type="button" class="btn alt" disabled={busy || !text.trim()} onclick={look}>{t('import.voorvertoning')}</button>
      <button class="btn" disabled={busy || !text.trim()}>{t('import.importeren')}</button>
      <button type="button" class="btn alt" onclick={onclose}>{t('alg.sluiten')}</button>
    </div>
  </form>
</Modal>

<style>
  textarea.dragging {
    outline: 2px dashed rgb(var(--accent));
    outline-offset: -4px;
  }
  .two > div { flex: 1; min-width: 200px }
  .preview { max-height: 40vh; overflow: auto; border: 1px solid var(--line); border-radius: 6px; padding: 6px 10px; margin: 6px 0 }
  .preview .zoek { display: flex; gap: 8px; align-items: center; margin: 4px 0 6px }
  .preview .zoek input { flex: 1; min-width: 0 }
  .preview ul { list-style: none; margin: 0 0 6px; padding: 0 }
  .preview li { display: flex; gap: 8px; flex-wrap: wrap; padding: 1px 0 }
  .preview .pg { font-weight: 600; margin-top: 4px }
  .preview .grp { opacity: .8; margin-top: 4px }
  .preview .nm { min-width: 10em }
  .preview .why { opacity: .7 }
  .preview .ic { width: 16px; height: 16px; flex: none; object-fit: contain }
  .preview .ic.mono { filter: invert(.85) }
  .preview .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--line); border-radius: 8px; opacity: .8 }
  .preview .tag.lbl { margin-left: 4px; color: var(--muted) }
  .preview li.off { opacity: .45; text-decoration: line-through }
  .preview .grp label { display: inline-flex; gap: 6px; align-items: center; cursor: pointer }
  .preview label.nm { display: inline-flex; gap: 6px; align-items: center; cursor: pointer }
  .preview li.skip .nm { color: var(--mid) }
  .preview .lost { color: var(--warn); font-size: 12px }
</style>
