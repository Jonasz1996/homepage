<script>
  // Ronde 9 nr. 7: de sneltoetsen van het dashboard, met ? op te roepen (zoals GitHub en Gmail).
  import Modal from './Modal.svelte'

  let { onclose } = $props()

  const KEYS = [
    ['Ctrl+K of /', 'naar het zoekveld (tegels, vensters en acties van alle pagina’s)'],
    ['Enter', 'in het zoekveld: het eerste resultaat openen'],
    ['?vraag', 'in het zoekveld: op het web zoeken, met Enter'],
    ['#tag', 'in het zoekveld: de tegels met die tag (meer tags: allemaal)'],
    ['↓ / ↑', 'in het zoekveld: naar de resultaten en ertussen; ↑ op het eerste terug naar het zoekveld'],
    ['-#tag, is:down', 'in het zoekveld: een tag uitsluiten, of op de stand filteren (typ help voor alle tips)'],
    ['Esc', 'het zoekveld leegmaken (vanuit de resultaten: terug naar het zoekveld), of het bovenste venster sluiten'],
    ['Tab', 'als eerste: "naar de inhoud", om de kopbalk over te slaan'],
    ['Ctrl+Shift+← / →', 'in de terminal: naar de vorige of volgende sessie'],
    ['?', 'dit overzicht'],
  ]
</script>

<Modal title="sneltoetsen" small guard={false} {onclose}>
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
