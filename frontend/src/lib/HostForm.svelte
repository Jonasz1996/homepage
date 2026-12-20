<script>
  import { untrack } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  let { host = null, keys = [], services = [], folders = [], defaults = null, onclose, onsaved, onkeys } = $props()

  const h = untrack(() => host) || {}
  let name = $state(h.name || '')
  let addr = $state(h.host || '')
  let port = $state(h.port || 22)
  let username = $state(h.username ?? '')
  let key_id = $state(h.key_id ?? null)
  let password = $state('')
  let clearPassword = $state(false)
  let service_id = $state(h.service_id ?? null)
  let updates = $state(h.updates || '')
  let folder = $state(h.folder || '')
  let error = $state('')

  async function save(e) {
    e.preventDefault()
    error = ''
    const body = {
      name, host: addr, port: Number(port) || 22, username, key_id: key_id || null, service_id: service_id || null, updates, folder,
      password: clearPassword ? '' : password || (host ? null : undefined),
    }
    try {
      if (host) await withReauth(() => api(`/ssh/hosts/${host.id}`, { method: 'PATCH', body }))
      else await withReauth(() => api('/ssh/hosts', { method: 'POST', body }))
      onsaved()
      onclose()
    } catch (err) {
      error = err.message
    }
  }

  async function del() {
    if (!(await ask(t('hostform.verwijderen', { naam: host.name }), { ok: t('alg.verwijderen'), danger: true }))) return
    await withReauth(() => api(`/ssh/hosts/${host.id}`, { method: 'DELETE' }))
    onsaved()
    onclose()
  }

  async function forget() {
    if (!(await ask(t('hostform.sleutel_vergeten'), { ok: t('groep.vergeten_k'), danger: true }))) return
    try {
      await withReauth(() => api(`/ssh/hosts/${host.id}/forget-hostkey`, { method: 'POST' }))
      host.host_key_fingerprint = null
      onsaved()
    } catch (err) {
      error = err.message
    }
  }
</script>

<Modal title={host ? `edit ${host.name}` : 'ssh-host --new'} {onclose}>
  <form onsubmit={save}>
    <div class="grid">
      <div>
        <label class="lbl" for="hf-name">{t('alg.naam')}</label>
        <!-- svelte-ignore a11y_autofocus -->
        <input id="hf-name" bind:value={name} maxlength="80" required autofocus placeholder="pve50" />
      </div>
      <div>
        <label class="lbl" for="hf-user">{t('alg.gebruiker')}</label>
        <input id="hf-user" bind:value={username} maxlength="64" placeholder={t('hostform.standaard', { x: defaults?.username || 'root' })} />
      </div>
      <div>
        <label class="lbl" for="hf-host">{t('hostform.host')}</label>
        <input id="hf-host" bind:value={addr} maxlength="255" required placeholder="192.168.40.50" />
      </div>
      <div>
        <label class="lbl" for="hf-port">{t('hostform.poort')}</label>
        <input id="hf-port" bind:value={port} inputmode="numeric" />
      </div>
      <div class="full">
        <label class="lbl" for="hf-key">{t('hostform.sleutel')}</label>
        <div class="row nowrap">
          <select id="hf-key" bind:value={key_id}>
            <option value={null}>{password || host?.has_password ? t('hostform.geen_pw') : t('hostform.geen_std')}</option>
            {#each keys as k (k.id)}<option value={k.id}>{k.name}</option>{/each}
          </select>
          <button type="button" class="mini" onclick={onkeys}>{t('seccheck.sleutels')}…</button>
        </div>
      </div>
      <div class="full">
        <label class="lbl" for="hf-pw">{t('alg.wachtwoord')} {host?.has_password ? t('alg.ingesteld_behouden') : t('hostform.optioneel')}</label>
        <input id="hf-pw" type="password" bind:value={password} autocomplete="new-password" disabled={clearPassword} />
        {#if host?.has_password}
          <label class="chk"><input type="checkbox" bind:checked={clearPassword} /> {t('alg.wachtwoord_wissen')}</label>
        {/if}
      </div>
      <div class="full">
        <label class="lbl" for="hf-folder">{t('hostform.map')}</label>
        <input id="hf-folder" bind:value={folder} maxlength="80" list="hf-folders" placeholder={t('hostform.map_ph')} />
        <datalist id="hf-folders">{#each folders as f}<option value={f}></option>{/each}</datalist>
      </div>
      <div class="full">
        <label class="lbl" for="hf-svc">{t('hostform.service')}</label>
        <select id="hf-svc" bind:value={service_id}>
          <option value={null}>{t('alg.geen')}</option>
          {#each services as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
        </select>
      </div>
      <div class="full">
        <label class="lbl" for="hf-upd">{t('hostform.updates')}</label>
        <select id="hf-upd" bind:value={updates}>
          <option value="">{t('alg.nee')}</option>
          <option value="host">{t('hostform.deze')}</option>
          <option value="cts">{t('hostform.cts')}</option>
        </select>
      </div>
    </div>
    {#if !key_id && !password && !host?.has_password}
      <p class="help">{t('hostform.std_uitleg')}</p>
    {/if}
    {#if host?.host_key_fingerprint}
      <p class="help">{t('hostform.hostsleutel')}: <code>{host.host_key_fingerprint}</code> <button type="button" class="mini x" onclick={forget}>{t('groep.vergeten')}</button></p>
    {/if}
    <p class="err">{error}</p>
    <div class="row">
      <button class="btn">{t('alg.bewaren')}</button>
      <button type="button" class="btn alt" onclick={onclose}>{t('alg.annuleren')}</button>
      {#if host}<button type="button" class="btn alt danger right" onclick={del}>{t('alg.verwijderen')}</button>{/if}
    </div>
  </form>
</Modal>

<style>
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 14px }
  .full { grid-column: 1 / -1 }
  .nowrap { flex-wrap: nowrap }
  .help { font-size: 12px; color: var(--muted) }
  .help code { color: var(--ok); word-break: break-all }
  .right { margin-left: auto }
  @media (max-width: 560px) { .grid { grid-template-columns: 1fr } }
</style>
