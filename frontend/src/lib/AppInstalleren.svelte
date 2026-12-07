<script>
  import Modal from './Modal.svelte'
  import { install, ios, pwa } from './pwa.svelte.js'

  // Instellingen → App installeren (plugin): het dashboard als app, met een eigen icoon en zonder adresbalk.
  let { onclose } = $props()
  let msg = $state('')
  const secure = typeof window !== 'undefined' && window.isSecureContext
  const apple = typeof navigator !== 'undefined' && ios()

  async function go() {
    const r = await install()
    msg = r === 'accepted' ? 'Geïnstalleerd. Je vindt de app bij je andere apps.' : r === 'dismissed' ? 'Niet geïnstalleerd.' : ''
  }
</script>

<Modal title="app installeren" {onclose}>
  {#if pwa.installed}
    <p>Je gebruikt het dashboard al als app.</p>
  {:else if !secure}
    <p>Installeren kan alleen via <b>https</b>, dus via je adres achter NPM (bv. <code>https://homepage.jbogaert.be</code>),
      niet via <code>http://</code> en het IP-adres.</p>
  {:else if pwa.prompt}
    <p>Installeer het dashboard als app: een eigen icoon op je beginscherm of in je startmenu, zonder adresbalk, en
      meldingen op je gsm (Instellingen → Meldingen op je gsm).</p>
    <button class="btn" onclick={go}>Installeren</button>
  {:else if apple}
    <p>Op iPhone of iPad: tik in Safari op <b>Deel</b> (het vierkant met het pijltje) en dan op <b>Zet op beginscherm</b>.</p>
  {:else}
    <p>Je browser biedt installeren nu niet aan. In Chrome of Edge: het menu (⋮) → <b>App installeren</b> of
      <b>Toevoegen aan startscherm</b>. Firefox op de pc kan geen apps installeren.</p>
  {/if}
  {#if msg}<p class="ok">{msg}</p>{/if}
  <p class="hint small">De app is hetzelfde dashboard: inloggen, 2FA en Authentik werken zoals in de browser.</p>
</Modal>
