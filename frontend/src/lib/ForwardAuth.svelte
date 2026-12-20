<script>
  import { api, withReauth } from './api.js'
  import CopyCmd from './CopyCmd.svelte'
  import { dateLocale, t } from './i18n.js'

  // ⚿ → authentik → forward-auth via NPM (backend/app/routers/forwardauth.py): NPM vraagt Authentik of je aangemeld
  // bent en geeft je naam door; met het geheim hieronder gelooft het dashboard dat en meldt je meteen aan.
  let cfg = $state(null)
  let users = $state('')
  let groups = $state('')
  let msg = $state('')
  let error = $state('')
  let snippet = $state('')

  const toText = (m) => Object.entries(m || {}).map(([a, b]) => `${a}=${b}`).join('\n')
  function toMap(text) {
    const out = {}
    for (const line of text.split('\n')) {
      const [a, b] = line.split('=').map((x) => (x || '').trim())
      if (a && b) out[a] = b
    }
    return out
  }

  async function load() {
    try { cfg = await api('/auth/forward/settings'); users = toText(cfg.users); groups = toText(cfg.groups); error = '' } catch (e) { error = e.message }
  }
  load()

  // SSO-principe (2026-12-01): een naam van Authentik komt alleen op een account dat jij er expliciet aan koppelt.
  const geweigerd = $derived(cfg?.geweigerd && !(cfg.geweigerd.name.toLowerCase() in (cfg.users || {})) ? cfg.geweigerd : null)
  function koppel(e) {
    users = [users.trim(), `${geweigerd.name}=${cfg.me}`].filter(Boolean).join('\n')
    save(e)
  }

  async function save(e, newSecret = false) {
    e?.preventDefault()
    msg = ''
    try {
      const r = await withReauth(() => api('/auth/forward/settings', { method: 'PUT',
        body: { enabled: cfg.enabled, user_header: cfg.user_header, users: toMap(users), groups: toMap(groups), new_secret: newSecret } }))
      if (r.snippet) snippet = r.snippet
      msg = r.snippet ? t('fwauth.opgeslagen_snippet') : t('alg.bewaard')
      await load()
    } catch (err) { error = err.message }
  }
</script>

<h4>{t('fwauth.titel')}</h4>
<p class="hint">{@html t('fwauth.uitleg')}</p>
{#if error}<p class="err">{error}</p>{/if}
{#if cfg}
  <form onsubmit={save}>
    <label class="chk"><input type="checkbox" bind:checked={cfg.enabled} /> {t('fwauth.toestaan')}</label>
    <label class="lbl" for="fw-h">{t('fwauth.header')}</label>
    <input id="fw-h" bind:value={cfg.user_header} />
    <label class="lbl" for="fw-u">{t('fwauth.users')}</label>
    <textarea id="fw-u" rows="2" bind:value={users} placeholder="akadmin=jonas"></textarea>
    <label class="lbl" for="fw-g">{t('fwauth.groups')}</label>
    <textarea id="fw-g" rows="2" bind:value={groups} placeholder="homepage-kijkers=huisgenoot"></textarea>
    {#if geweigerd}
      <p class="hint">{t('fwauth.geweigerd', { naam: geweigerd.name, tijd: new Date(geweigerd.at).toLocaleString(dateLocale()) })}
        <button type="button" class="mini" onclick={koppel}>{t('fwauth.koppel', { naam: geweigerd.name, ik: cfg.me })}</button></p>
    {/if}
    {#if cfg.last}<p class="hint">{t('fwauth.laatst', { naam: cfg.last.name, wie: cfg.last.user })}{cfg.last.group ? ` (${t('fwauth.groep', { x: cfg.last.group })})` : ''}, {new Date(cfg.last.at).toLocaleString(dateLocale())}</p>{/if}
    {#if msg}<p class="ok">{msg}</p>{/if}
    <div class="row foot">
      <button class="btn">{t('alg.bewaren')}</button>
      {#if cfg.has_secret}<button type="button" class="mini" onclick={(e) => save(e, true)}>{t('fwauth.nieuw_geheim')}</button>{/if}
    </div>
  </form>
  {#if snippet}
    <p class="hint">{@html t('fwauth.snippet')}</p>
    <CopyCmd cmd={snippet} />
  {/if}
{/if}

<style>
  h4 { margin: 18px 0 6px; font-size: 13px }
  textarea { width: 100%; box-sizing: border-box; font-family: var(--mono, monospace); font-size: 12px }
  .hint { color: var(--muted); font-size: 12px }
  .err { color: var(--err); font-size: 13px }
  .ok { color: var(--ok, #7fd99a); font-size: 13px }
  .lbl { display: block; font-size: 12px; color: var(--muted); margin-top: 8px }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 13px }
  .row { display: flex; gap: 8px; align-items: center; margin-top: 10px }
</style>
