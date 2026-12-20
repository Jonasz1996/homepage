<script>
  import Modal from './Modal.svelte'
  import { install, ios, pwa } from './pwa.svelte.js'
  import { t } from './i18n.js'

  // Instellingen → App installeren (plugin): het dashboard als app, met een eigen icoon en zonder adresbalk.
  let { onclose } = $props()
  let msg = $state('')
  const secure = typeof window !== 'undefined' && window.isSecureContext
  const apple = typeof navigator !== 'undefined' && ios()

  async function go() {
    const r = await install()
    msg = r === 'accepted' ? t('pwa.geinstalleerd') : r === 'dismissed' ? t('pwa.niet_geinstalleerd') : ''
  }
</script>

<Modal title={t('pwa.titel')} {onclose}>
  {#if pwa.installed}
    <p>{t('pwa.al_app')}</p>
  {:else if !secure}
    <p>{@html t('pwa.alleen_https')}</p>
  {:else if pwa.prompt}
    <p>{t('pwa.uitleg')}</p>
    <button class="btn" onclick={go}>{t('pwa.installeren')}</button>
  {:else if apple}
    <p>{@html t('pwa.apple')}</p>
  {:else}
    <p>{@html t('pwa.anders')}</p>
  {/if}
  {#if msg}<p class="ok">{msg}</p>{/if}
  <p class="hint small">{t('pwa.zelfde')}</p>
</Modal>
