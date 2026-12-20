<script>
  import { onMount } from 'svelte'
  import { api } from './lib/api.js'
  import Auth from './lib/Auth.svelte'
  import Dashboard from './lib/Dashboard.svelte'
  import Dialogs from './lib/Dialogs.svelte'
  import { hideWall } from './lib/wall.js'
  import { t } from './lib/i18n.js'

  let state = $state(null)
  // ?aanmelden=1: thuis zonder login toch echt aanmelden (bv. om je Authentik-account te koppelen, Security.svelte).
  let aanmelden = $state(new URLSearchParams(location.search).has('aanmelden'))
  let error = $state('')
  // Opstarten mislukt (geen bereik, update bezig, login van Access/Authentik verlopen): vanzelf opnieuw proberen.
  let retryIn = $state(0)
  let retries = 0
  let retryTimer = null
  const RETRY_S = [5, 10, 20, 30]

  function scheduleRetry() {
    clearInterval(retryTimer)
    retryIn = RETRY_S[Math.min(retries, RETRY_S.length - 1)]
    retries++
    retryTimer = setInterval(() => {
      if (document.hidden) return
      retryIn -= 1
      if (retryIn <= 0) {
        clearInterval(retryTimer)
        refresh()
      }
    }, 1000)
  }

  function retryNow() {
    clearInterval(retryTimer)
    retryIn = 0
    refresh()
  }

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
      retries = 0
    } catch (e) {
      error = e.message
      if (!state) scheduleRetry()
    }
  }

  onMount(() => {
    refresh()
    const onUnauth = () => refresh()
    window.addEventListener('hp:unauth', onUnauth)
    return () => { window.removeEventListener('hp:unauth', onUnauth); clearInterval(retryTimer) }
  })
</script>

{#if error && !state}
  <div class="boot">
    <p class="err">{t('app.api_weg', { fout: error })}</p>
    <p class="hint">{retryIn > 0 ? t('app.opnieuw_over', { s: retryIn }) : t('alg.bezig')}
      <button class="mini" onclick={retryNow}>{t('app.nu_opnieuw')}</button></p>
    <p class="hint small">{t('app.uitleg1')} <a href="/">{t('app.herladen')}</a> {t('app.uitleg2')}</p>
  </div>
{:else if !state}
  <p class="boot hint">{t('alg.laden')}<span class="cur"></span></p>
{:else if state.mfa_ok && !(aanmelden && !state.sessie)}
  <Dashboard user={state.user} zonder={state.zonder_login} sessie={state.sessie} onlogout={refresh} />
{:else}
  <Auth auth={state} ondone={refresh} />
{/if}
<Dialogs />

<style>
  .boot { text-align: center; margin: 30vh auto 0; max-width: 520px; padding: 0 16px }
  .boot .small { font-size: 12.5px; line-height: 1.5 }
</style>
