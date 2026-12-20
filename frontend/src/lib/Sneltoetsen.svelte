<script>
  // Ronde 9 nr. 7: de sneltoetsen van het dashboard, met ? op te roepen (zoals GitHub en Gmail).
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  let { onclose } = $props()

  const KEYS = [
    [t('keys.k_ctrlk'), t('keys.ctrlk')],
    ['Enter', t('keys.enter')],
    [t('keys.k_vraag'), t('keys.vraag')],
    ['#tag', t('keys.tag')],
    ['↓ / ↑', t('keys.pijlen')],
    ['-#tag, is:down', t('keys.filter')],
    ['Esc', t('keys.esc')],
    ['Tab', t('keys.tab')],
    ['Ctrl+Shift+← / →', t('keys.sessie')],
    ['?', t('keys.dit')],
  ]
</script>

<Modal title={t('keys.titel')} small guard={false} {onclose}>
  <table class="keys">
    <tbody>
      {#each KEYS as [k, what]}
        <tr><td><kbd>{k}</kbd></td><td>{what}</td></tr>
      {/each}
    </tbody>
  </table>
</Modal>

<style>
  .keys { width: 100%; border-collapse: collapse; font-size: 13px }
  .keys td { padding: 6px 8px; border-bottom: 1px solid rgba(255, 255, 255, 0.06); vertical-align: top }
  .keys td:first-child { white-space: nowrap; width: 1% }
  kbd { font: inherit; font-size: 12px; padding: 1px 6px; border: 1px solid var(--muted); border-radius: 4px }
</style>
