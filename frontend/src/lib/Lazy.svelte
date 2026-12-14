<script module>
  // Eén belofte per venster: zo bouwt een nieuwe waarde van een andere prop het venster niet opnieuw op. Met {...props}
  // leest load dezelfde spreiding als de rest, en een nieuwe belofte zou het venster telkens opnieuw laden.
  const loaded = new WeakMap()
  function once(load) {
    if (!loaded.has(load)) loaded.set(load, load())
    return loaded.get(load)
  }
</script>

<script>
  // Laadt een venster pas als je het opent: de eerste lading van het dashboard blijft klein.
  let { load, ...rest } = $props()
  let promise = $derived(once(load))
  // Het stuk van een oudere versie bestaat niet meer (net bijgewerkt): UpdateToast vraagt om te herladen.
  $effect(() => {
    promise.catch(() => window.dispatchEvent(new CustomEvent('hp-nieuwe-versie', { detail: 'venster' })))
  })
</script>

{#await promise then m}
  <m.default {...rest} />
{:catch}
{/await}
