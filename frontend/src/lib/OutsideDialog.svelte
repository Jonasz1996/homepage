<script>
  import { onMount } from 'svelte'
  import { api, outsideName, withReauth } from './api.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t, tHtml } from './i18n.js'

  // Verschijnt als iets van buitenaf uit staat (de server antwoordde "buiten:<functie>"): voor één uur aanzetten,
  // of naar de instellingen. zonder: van buitenaf zonder login; dan gaat het niet aan (zonderlogin.py).
  let { zonder = false, onsettings } = $props()
  let feature = $state(null)
  let done = $state('')
  let error = $state('')

  onMount(() => {
    const h = (e) => { feature = e.detail.feature; done = ''; error = '' }
    window.addEventListener('hp:outside', h)
    return () => window.removeEventListener('hp:outside', h)
  })

  async function hour() {
    error = ''
    try {
      const r = await withReauth(() => api(`/outside/features/${feature}`, { method: 'PUT', body: { mode: 'uur' } }))
      const f = r.features.find((x) => x.key === feature)
      done = t('outside.aan_tot', { tijd: new Date(f.until).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' }) })
    } catch (e) { error = e.message }
  }
</script>

{#if feature}
  <Modal title={t('outside.titel')} onclose={() => (feature = null)}>
    {#if zonder}
      <p>{@html tHtml('outside.zonder', { functie: outsideName(feature) })}</p>
      <p class="hint">{@html t('outside.zonder_tip')}</p>
    {:else}
      <p>{@html tHtml('outside.met', { functie: outsideName(feature) })}</p>
    {/if}
    {#if done}
      <p class="ok">✓ {done}</p>
    {:else if !zonder}
      <p class="hint">{t('outside.nodig')}</p>
    {/if}
    <p class="err">{error}</p>
    <div class="row">
      {#if !done && !zonder}<button class="btn" onclick={hour}>{t('outside.uur')}</button>{/if}
      <button class="btn alt" onclick={() => { feature = null; onsettings() }}>{t('outside.instellingen')}</button>
      <button class="btn alt" onclick={() => (feature = null)}>{done || zonder ? t('alg.sluiten') : t('outside.niet_nu')}</button>
    </div>
  </Modal>
{/if}
