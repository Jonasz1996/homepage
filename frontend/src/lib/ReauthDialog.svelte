<script>
  import { t } from './i18n.js'
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Vraagt de 2FA-code voor een gevoelige actie (terminal openen, sleutel toevoegen, ...).
  let pending = $state(null)
  let code = $state('')
  let error = $state('')
  // Vraagt intussen nog iets een code (twee uploads tegelijk): één code beantwoordt ze allemaal.
  let more = []

  onMount(() => {
    const h = (e) => {
      if (pending) { more.push(e.detail); return }
      pending = e.detail
      code = ''
      error = ''
    }
    window.addEventListener('hp:reauth', h)
    return () => window.removeEventListener('hp:reauth', h)
  })

  async function submit(e) {
    e.preventDefault()
    try {
      await api('/auth/reauth', { method: 'POST', body: { code } })
      const all = [pending, ...more.splice(0)]
      pending = null
      all.forEach((p) => p.resolve())
    } catch (err) {
      error = err.message
    }
  }
  function cancel() {
    const all = [pending, ...more.splice(0)]
    pending = null
    all.forEach((p) => p.reject(new Error(t('alg.geannuleerd'))))
  }
</script>

{#if pending}
  <Modal title="sudo -v" guard={false} onclose={cancel}>
    <form onsubmit={submit}>
      <p class="hint">{t('reauth.uitleg')}</p>
      <label class="lbl" for="ra-code">{t('auth.code')}</label>
      <!-- svelte-ignore a11y_autofocus -->
      <input id="ra-code" bind:value={code} inputmode="numeric" autocomplete="one-time-code" maxlength="6" autofocus />
      <p class="err">{error}</p>
      <div class="row">
        <button class="btn">{t('alg.bevestigen')}</button>
        <button type="button" class="btn alt" onclick={cancel}>{t('alg.annuleren')}</button>
      </div>
    </form>
  </Modal>
{/if}
