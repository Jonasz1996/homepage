<script>
  import { t } from './i18n.js'

  // "Nieuwe versie, herladen": na een update (nieuwe service worker, of een venster van de oude versie dat niet meer
  // laadt). Herlaadt niet zelf: open terminals en halve formulieren blijven tot je zelf kiest.
  let shown = $state(false)
  let venster = $state(false)

  $effect(() => {
    const on = (e) => {
      shown = true
      if (e.detail === 'venster') venster = true
    }
    window.addEventListener('hp-nieuwe-versie', on)
    return () => window.removeEventListener('hp-nieuwe-versie', on)
  })
</script>

{#if shown}
  <div class="updtoast card" role="status">
    <span>{venster ? t('update.venster') : t('update.nieuw')}</span>
    <button class="mini" onclick={() => location.reload()}>{t('update.herladen')}</button>
    <button class="mini" onclick={() => (shown = false)} aria-label={t('update.later')}>✕</button>
  </div>
{/if}

<style>
  .updtoast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); z-index: 90; padding: 10px 14px;
              display: flex; gap: 10px; align-items: center; font-size: 13px; max-width: calc(100vw - 24px) }
</style>
