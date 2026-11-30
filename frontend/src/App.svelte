<script>
  import { onMount } from 'svelte'
  import { api } from './lib/api.js'
  import Auth from './lib/Auth.svelte'
  import Dashboard from './lib/Dashboard.svelte'
  import Dialogs from './lib/Dialogs.svelte'
  import { hideWall } from './lib/wall.js'

  let state = $state(null)
  // ?aanmelden=1: thuis zonder login toch echt aanmelden (bv. om je Authentik-account te koppelen, Security.svelte).
  let aanmelden = $state(new URLSearchParams(location.search).has('aanmelden'))
  let error = $state('')

  async function refresh() {
    try {
      state = await api('/auth/state')
      error = ''
      document.title = state.site_name || 'homepage'
      // Niet (meer) binnen: de eigen achtergrond vraagt een sessie, dus de gewone (Dashboard laadt ze weer).
      if (!state.mfa_ok) hideWall()
      if (aanmelden && state.sessie) {
        aanmelden = false
        history.replaceState(null, '', location.pathname)
      }
    } catch (e) {
      error = e.message
    }
  }

  onMount(() => {
    refresh()
    const onUnauth = () => refresh()
    window.addEventListener('hp:unauth', onUnauth)
    return () => window.removeEventListener('hp:unauth', onUnauth)
  })
</script>

{#if error}
  <p class="boot err">API niet bereikbaar: {error}</p>
{:else if !state}
  <p class="boot hint">Laden...<span class="cur"></span></p>
{:else if state.mfa_ok && !(aanmelden && !state.sessie)}
  <Dashboard user={state.user} zonder={state.zonder_login} sessie={state.sessie} onlogout={refresh} />
{:else}
  <Auth auth={state} ondone={refresh} />
{/if}
<Dialogs />

<style>
  .boot { text-align: center; margin-top: 30vh }
</style>
