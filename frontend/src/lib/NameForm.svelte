<script>
  import { untrack } from 'svelte'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  // Formulier voor pagina's en groepen: naam + optioneel icoon.
  let { title, initial = {}, onsave, ondelete = null, onclose } = $props()

  const start = untrack(() => initial) || {}
  let name = $state(start.name || '')
  let icon = $state(start.icon || '')
  let error = $state('')
  let busy = $state(false)

  async function save(e) {
    e.preventDefault()
    busy = true
    try {
      await onsave({ name, icon: icon || null })
      onclose()
    } catch (err) {
      error = err.message
    } finally {
      busy = false
    }
  }

  async function del() {
    if (!(await ask(t('nameform.verwijderen_vraag', { naam: initial.name }), { ok: t('alg.verwijderen'), danger: true }))) return
    try {
      await ondelete()
      onclose()
    } catch (err) {
      error = err.message
    }
  }
</script>

<Modal {title} {onclose}>
  <form onsubmit={save}>
    <label class="lbl" for="nf-name">{t('alg.naam')}</label>
    <!-- svelte-ignore a11y_autofocus -->
    <input id="nf-name" bind:value={name} maxlength="80" required autofocus />
    <label class="lbl" for="nf-icon">{t('nameform.icoon')}</label>
    <input id="nf-icon" bind:value={icon} placeholder={t('nameform.icoon_ph')} />
    <p class="err">{error}</p>
    <div class="row">
      <button class="btn" disabled={busy}>{t('alg.bewaren')}</button>
      {#if ondelete}<button type="button" class="btn alt danger" onclick={del}>{t('alg.verwijderen')}</button>{/if}
    </div>
  </form>
</Modal>
