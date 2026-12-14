<script>
  import { t } from './i18n.js'
  import { answer, dialogs } from './dialog.svelte.js'
  import Modal from './Modal.svelte'

  // Eén plek voor alle vragen van ask() en askText(), boven elk ander venster.
  let values = $state({})

  function submit(e, d) {
    e.preventDefault()
    answer(d, d.kind === 'text' ? (values[d.id] ?? d.value) : true)
  }
  const cancel = (d) => answer(d, d.kind === 'text' ? null : false)
  // Bij iets dat niet terug kan (rood), staat de focus op Annuleren: een Enter te veel verwijdert dan niets.
  const safeFocus = (node, on) => { if (on) queueMicrotask(() => node.focus({ preventScroll: true })) }
</script>

{#each dialogs.list as d (d.id)}
  <Modal title={d.title || (d.kind === 'text' ? 'read -p' : t('alg.bevestigen_titel'))} small onclose={() => cancel(d)}>
    <form onsubmit={(e) => submit(e, d)}>
      <p class="q">{d.text}</p>
      {#if d.lines?.length}
        <ul class="lines" aria-label={t('alg.wat_verandert')}>{#each d.lines as l, i (i)}<li>{l}</li>{/each}</ul>
      {/if}
      {#if d.kind === 'text'}
        <input value={values[d.id] ?? d.value} oninput={(e) => (values[d.id] = e.currentTarget.value)}
               type={d.type || 'text'} inputmode={d.inputmode} placeholder={d.placeholder} aria-label={d.text} />
      {/if}
      <div class="row">
        <button class="btn" class:danger={d.danger}>{d.ok || 'OK'}</button>
        <button type="button" class="btn alt" onclick={() => cancel(d)} use:safeFocus={d.danger && d.kind !== 'text'}>{t('alg.annuleren')}</button>
      </div>
    </form>
  </Modal>
{/each}

<style>
  .q { margin: 0 0 14px; white-space: pre-line; line-height: 1.55; color: var(--text) }
  input { margin-bottom: 14px }
  .lines { margin: -6px 0 14px; padding-left: 16px; max-height: 40vh; overflow: auto; font-size: 12.5px; color: var(--muted) }
  .btn.danger { background: #a84a4a }
  .btn.danger:hover { background: #c05656 }
</style>
