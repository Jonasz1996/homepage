<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { dash } from './dash.svelte.js'
  import { lang, t } from './i18n.js'

  // Weergave → Taal (Jonas, 2026-12-13): je eigen taal, en voor een beheerder de standaardtaal van de installatie.
  // Een andere taal herlaadt de pagina (i18n.js).
  let d = $state(null)
  let error = $state('')
  let busy = $state(false)

  onMount(async () => { try { d = await api('/taal') } catch (e) { error = e.message } })

  async function zet(fn) {
    busy = true; error = ''
    try {
      d = await fn()
      if (d.taal !== lang()) location.reload()
    } catch (e) { error = e.message } finally { busy = false }
  }
  const eigen = (e) => zet(() => api('/taal', { method: 'PUT', body: { taal: e.currentTarget.value || null } }))
  const standaard = (e) => { const v = e.currentTarget.value; zet(() => withReauth(() => api('/taal/standaard', { method: 'PUT', body: { taal: v } }))) }
  const naam = (code) => d?.talen.find((x) => x.code === code)?.naam || code
</script>

<h3 class="h">{t('taal.titel')} <span class="hint small">Language</span></h3>
{#if d}
  <p class="hint">{t('taal.uitleg')}</p>
  <div class="rij">
    <label class="lbl" for="taal-eigen">{t('taal.eigen')}</label>
    <select id="taal-eigen" data-nodirty disabled={busy} value={d.eigen || ''} onchange={eigen}>
      <option value="">{t('taal.standaard_volgen', { naam: naam(d.standaard) })}</option>
      {#each d.talen as l (l.code)}<option value={l.code}>{l.naam}</option>{/each}
    </select>
  </div>
  {#if !dash.viewer}
    <div class="rij">
      <label class="lbl" for="taal-std">{t('taal.standaard')}</label>
      <select id="taal-std" data-nodirty disabled={busy} value={d.standaard} onchange={standaard}>
        {#each d.talen as l (l.code)}<option value={l.code}>{l.naam}</option>{/each}
      </select>
    </div>
  {/if}
  {#if d.taal !== 'nl'}<p class="hint small">{t('taal.niet_alles')}</p>{/if}
  {#if busy}<p class="hint small">{t('taal.herladen')}</p>{/if}
{/if}
{#if error}<p class="err">{error}</p>{/if}

<style>
  .h { margin: 0 0 4px; font-size: 14px; color: var(--text-h) }
  .rij { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 4px 0 }
  .rij .lbl { min-width: 220px; margin: 0 }
  .small { font-size: 12px }
</style>
