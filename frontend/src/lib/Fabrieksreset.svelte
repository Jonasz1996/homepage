<script>
  import { onMount } from 'svelte'
  import { api, ApiError, requestReauth, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { forgetWall } from './wall.js'
  import { forgetThema } from './thema.js'
  import { dateLocale, t, tHtml } from './i18n.js'

  // Instellingen → Fabrieksreset: alles wissen en terug naar de eerste start. Eerst een back-up aanbieden, dan de
  // zin WIS ALLES laten typen, dan nog eens vragen. Alleen thuis (de server weigert het van buitenaf hoe dan ook).
  let { onclose } = $props()

  let info = $state(null)
  let error = $state('')
  let busy = $state('')
  let backedUp = $state(false)
  let skip = $state(false)
  let zin = $state('')

  onMount(async () => {
    try { info = await api('/fabrieksreset') } catch (e) { error = e.message }
  })

  const n = (x) => Number(x || 0).toLocaleString(dateLocale())
  const when = (iso) => new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
  const mb = (b) => (b / 1048576).toLocaleString(dateLocale(), { maximumFractionDigits: 1 }) + ' MB'

  // Binair, dus niet via api(): zelf ophalen en als bestand bewaren. Vraagt de server een verse 2FA: één keer vragen.
  async function getBackup() {
    const once = async () => {
      const r = await fetch('/api/fabrieksreset/backup', { headers: { 'X-Requested-With': 'homepage' }, credentials: 'same-origin' })
      if (!r.ok) {
        let msg = t('api.mislukt', { status: r.status })
        try { msg = (await r.json()).detail || msg } catch { /* geen JSON */ }
        throw new ApiError(msg, r.status)
      }
      const name = /filename="?([^";]+)/.exec(r.headers.get('content-disposition') || '')?.[1] || 'homepage-voor-reset.dump'
      return { blob: await r.blob(), name }
    }
    busy = 'backup'; error = ''
    try {
      let res
      try { res = await once() } catch (e) {
        if (!(e instanceof ApiError && e.status === 403 && e.message === 'reauth_required')) throw e
        await requestReauth()
        res = await once()
      }
      const a = document.createElement('a')
      a.href = URL.createObjectURL(res.blob)
      a.download = res.name
      document.body.append(a); a.click(); a.remove()
      setTimeout(() => URL.revokeObjectURL(a.href), 10000)
      backedUp = true
    } catch (e) {
      error = e.message
    } finally {
      busy = ''
    }
  }

  // Via api(): een gewone downloadlink werkt zonder login niet op http://IP (zie PageView).
  async function exportYaml() {
    try {
      const text = await api('/export')
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/yaml' }))
      a.download = 'homepage-export.yaml'
      document.body.append(a); a.click(); a.remove()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
      backedUp = true
    } catch (e) { error = e.message }
  }

  async function wipe() {
    if (zin.trim().toUpperCase() !== info.zin) return
    const ok = await ask(t('reset.vraag'), { ok: t('reset.wissen'), danger: true })
    if (!ok) return
    busy = 'reset'; error = ''
    try {
      const r = await withReauth(() => api('/fabrieksreset', { method: 'POST', body: { zin: zin.trim() } }))
      try { if (r.setup_code) sessionStorage.setItem('hp-setup-code', r.setup_code) } catch { /* privévenster */ }
      forgetWall()
      forgetThema()
      location.replace('/')
    } catch (e) {
      error = e.message
      busy = ''
    }
  }
</script>

<Modal title={t('reset.titel')} {onclose}>
  <p class="hint">{t('reset.uitleg')}</p>

  {#if error}<p class="err">{error}</p>{/if}

  {#if info && !info.thuis}
    <p class="warn">{t('reset.buiten')}</p>
  {:else if info}
    <h3 class="h">{t('reset.weg')}</h3>
    <ul class="list">
      <li>{t('reset.w1', { p: n(info.telling.paginas), n: n(info.telling.tegels) })}</li>
      <li>{t('reset.w2', { a: n(info.telling.apis), s: n(info.telling.ssh_hosts) })}</li>
      <li>{t('reset.w3', { c: n(info.telling.checks), l: n(info.telling.logregels), m: n(info.telling.meldingen) })}</li>
      <li>{t('reset.w4')}</li>
      <li>{t('reset.w5')}</li>
    </ul>
    <p class="hint small">{@html tHtml('reset.blijft', { dir: info.backup_dir })}</p>

    <h3 class="h">{t('reset.stap1')}</h3>
    {#if info.laatste_backup}
      <p class="hint small">{t('reset.laatste', { naam: info.laatste_backup.name, tijd: when(info.laatste_backup.at), grootte: mb(info.laatste_backup.size) })}</p>
    {:else}
      <p class="hint small">{t('reset.geen_backup')}</p>
    {/if}
    <div class="row">
      {#if info.backup_download}
        <button class="btn" disabled={!!busy} onclick={getBackup}>
          {busy === 'backup' ? t('reset.maken') : t('reset.download')}
        </button>
      {/if}
      <button class="btn alt" disabled={!!busy} onclick={exportYaml}>{t('reset.yaml')}</button>
    </div>
    <p class="hint small">{@html t('reset.backup_uitleg')}</p>
    {#if backedUp}<p class="ok small">{t('reset.gedownload')}</p>{/if}
    <label class="chk"><input type="checkbox" bind:checked={skip} /> {t('reset.skip')}</label>

    <h3 class="h">{t('reset.stap2')}</h3>
    <label class="lbl" for="fr-zin">{t('reset.typ', { zin: info.zin })}</label>
    <form class="row" onsubmit={(e) => { e.preventDefault(); wipe() }}>
      <input id="fr-zin" bind:value={zin} autocomplete="off" spellcheck="false" placeholder={info.zin} disabled={!(backedUp || skip)} />
      <button class="btn danger" disabled={!!busy || !(backedUp || skip) || zin.trim().toUpperCase() !== info.zin}>
        {busy === 'reset' ? t('reset.wissen_bezig') : t('reset.wissen')}
      </button>
    </form>
  {:else if !error}
    <p class="hint">{t('alg.laden')}<span class="cur"></span></p>
  {/if}
</Modal>

<style>
  .h { margin: 18px 0 4px; font-size: 14px; color: var(--text-h) }
  .list { margin: 6px 0; padding-left: 18px; font-size: 13px; line-height: 1.7; color: var(--text) }
  .small { font-size: 12px; margin-top: 6px }
  .warn { color: var(--mid); font-size: 13px; line-height: 1.6 }
  form.row input { flex: 1 }
  .btn.danger { background: #8a3b3b; color: #fff }
  .btn.danger:hover:not(:disabled) { background: #a84a4a }
</style>
