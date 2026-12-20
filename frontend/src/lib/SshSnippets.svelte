<script>
  import { untrack } from 'svelte'
  import { api, withReauth } from './api.js'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  // Opgeslagen commando's (zoals macro's in RDM): één klik stuurt ze naar de terminal.
  let { snippets = [], onclose, onsaved } = $props()

  let list = $state(untrack(() => snippets).map((s) => ({ ...s })))
  let error = $state('')

  const add = () => list.push({ name: '', command: '', run: true })
  async function save() {
    error = ''
    try {
      const body = list.filter((s) => s.name.trim() && s.command.trim())
      onsaved(await withReauth(() => api('/ssh/snippets', { method: 'PUT', body })))
      onclose()
    } catch (e) { error = e.message }
  }
</script>

<Modal title="snippets" {onclose} wide>
  <p class="hint">{t('snippets.uitleg')}</p>
  {#each list as s, i}
    <div class="sn">
      <input bind:value={s.name} placeholder={t('snippets.naam_ph')} maxlength="60" />
      <textarea bind:value={s.command} rows="1" placeholder="apt update && apt list --upgradable" maxlength="4000"></textarea>
      <label class="chk"><input type="checkbox" bind:checked={s.run} /> {t('snippets.uitvoeren')}</label>
      <button class="mini x" onclick={() => list.splice(i, 1)} aria-label={t('alg.verwijderen')}>✕</button>
    </div>
  {/each}
  <button class="mini" onclick={add}>+ snippet</button>
  <p class="err">{error}</p>
  <div class="row">
    <button class="btn" onclick={save}>{t('alg.bewaren')}</button>
    <button class="btn alt" onclick={onclose}>{t('alg.annuleren')}</button>
  </div>
</Modal>

<style>
  .sn { display: grid; grid-template-columns: 160px 1fr auto auto; gap: 8px; align-items: center; margin-bottom: 6px }
  .sn textarea { resize: vertical; min-height: 38px; font: inherit; font-size: 12.5px }
  @media (max-width: 600px) { .sn { grid-template-columns: 1fr auto; } .sn textarea { grid-column: 1 / -1 } }
</style>
