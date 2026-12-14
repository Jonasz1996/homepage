<script module>
  // Alleen het bovenste venster reageert op Escape (bv. de 2FA-vraag boven een ander venster).
  const stack = []
</script>

<script>
  import { t } from './i18n.js'
  import { onMount, tick } from 'svelte'
  import Card from './Card.svelte'
  import { ask } from './dialog.svelte.js'
  import { layer } from './nav.js'

  // small: een korte vraag (bevestigen, één veld); op de gsm dan niet schermvullend.
  // guard=false: niet vragen bij sluiten (korte vragen zoals bevestigen of de 2FA-code).
  let { title, onclose, children, wide = false, small = false, guard = !small } = $props()
  const me = {}
  let box = $state()
  let ov = $state()
  // Iets ingetypt of aangevinkt (geen zoekveld): dan vraagt sluiten met een klik ernaast, Escape of ✕ eerst of je de
  // wijzigingen wil weggooien. Opslaan sluit via de eigen code van het venster en vraagt niets.
  let dirty = false
  // Begon de klik op de achtergrond? Tekst selecteren en de muis buiten het venster loslaten sluit dan niet.
  let downOnOv = false

  function edited(e) {
    const t = e.target
    // Alleen velden van dit venster zelf: een venster dat erin genest is (bv. bewerken vanuit de details), telt apart.
    if (!(t instanceof HTMLElement) || t.closest('[data-nodirty]') || t.closest('[role="dialog"]') !== box) return
    if (t instanceof HTMLInputElement && ['search', 'button', 'submit'].includes(t.type)) return
    if (t.matches('input, textarea, select, [contenteditable]')) dirty = true
  }

  async function close() {
    // guard kan ook een functie zijn: het venster weet dan zelf of er iets niet bewaard is.
    const unsaved = typeof guard === 'function' ? guard() : guard && dirty
    if (unsaved && !(await ask('Je wijzigingen in dit venster weggooien?', { ok: 'Weggooien', danger: true }))) return
    onclose()
  }

  onMount(() => {
    stack.push(me)
    // De terugknop van de gsm sluit dit venster.
    const release = layer(() => close())
    const before = document.activeElement
    tick().then(() => {
      if (box && !box.contains(document.activeElement)) box.querySelector('input, select, textarea, button:not(.x)')?.focus({ preventScroll: true })
    })
    return () => {
      stack.splice(stack.indexOf(me), 1)
      release()
      if (before && document.contains(before)) before.focus?.({ preventScroll: true })
    }
  })

  // Tab blijft in het bovenste venster: anders loopt de focus naar knoppen en tegels erachter.
  function trap(e) {
    if (e.key !== 'Tab' || stack.at(-1) !== me || !box) return
    const items = [...box.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')]
      .filter((el) => el.offsetParent !== null)
    if (!items.length) return
    const first = items[0]
    const last = items.at(-1)
    if (!box.contains(document.activeElement)) {
      e.preventDefault()
      first.focus()
    } else if (e.shiftKey && document.activeElement === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault()
      first.focus()
    }
  }

  function key(e) {
    trap(e)
    if (e.key !== 'Escape' || stack.at(-1) !== me) return
    // Ook niet als er een groot venster boven dit venster ligt (bv. de terminal, geopend vanuit een cronjob): elk
    // venster bedekt het hele scherm, dus wat linksboven ligt, ligt bovenaan.
    const top = document.elementFromPoint(0, 0)?.closest('.ov')
    if (top && top !== ov) return
    close()
  }
</script>


<svelte:window onkeydown={key} />

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="ov" class:small bind:this={ov} onpointerdown={(e) => (downOnOv = e.target === e.currentTarget)}
     onclick={(e) => e.target === e.currentTarget && downOnOv && close()}>
  <div class="box" class:wide class:small role="dialog" aria-modal="true" aria-label={title} bind:this={box}
       oninput={edited} onchange={edited}>
    <Card {title} glow>
      {#snippet right()}<button class="mini x" onclick={close} aria-label={t('alg.sluiten')}>✕</button>{/snippet}
      <div class="body">{@render children()}</div>
    </Card>
  </div>
</div>

<style>
  .ov {
    position: fixed; inset: 0; z-index: 65; display: flex; align-items: flex-start; justify-content: center;
    padding: 6vh 14px; background: rgba(0, 0, 0, .6); overflow: auto;
  }
  .box { width: 100%; max-width: 640px; transition: transform .15s ease-out }
  .box.wide { max-width: 860px }
  .box.small { max-width: 460px; margin-top: 8vh }
  /* Op de gsm schermvullend, met ruimte voor de notch en de navigatiebalk. Een korte vraag blijft een kaart. */
  @media (max-width: 600px) {
    .ov:not(.small) { padding: env(safe-area-inset-top) 0 0; align-items: stretch }
    .box:not(.small) { max-width: none; min-height: 100% }
    .box:not(.small) :global(.card) { border-radius: 0; min-height: 100%; padding-bottom: env(safe-area-inset-bottom) }
    .box :global(.body) { padding-left: 14px; padding-right: 14px }
    .ov.small { padding: calc(env(safe-area-inset-top) + 12px) 12px 12px }
    .box.small { margin-top: 12vh }
  }
</style>
