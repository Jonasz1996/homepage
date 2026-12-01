<script>
  import { api, withReauth } from './api.js'
  import CopyCmd from './CopyCmd.svelte'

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
      msg = r.snippet ? 'Opgeslagen. Zet het stukje hieronder in NPM; het geheim zie je maar één keer.' : 'Opgeslagen.'
      await load()
    } catch (err) { error = err.message }
  }
</script>

<h4>forward-auth via NPM</h4>
<p class="hint">Staat Authentik als forward-auth voor het dashboard in NPM (proxy host → Advanced, het blok uit de
  handleiding van Authentik voor nginx), dan kan het dashboard je daarmee meteen aanmelden, ook thuis. Het gelooft de
  naam van Authentik alleen samen met een geheim dat NPM meestuurt: wie NPM overslaat (bv. op het IP) moet gewoon
  inloggen. Wil je thuis ook altijd aanmelden: zet hierboven bij <i>van buitenaf</i> aanmelden op <i>altijd met 2FA</i>.</p>
{#if error}<p class="err">{error}</p>{/if}
{#if cfg}
  <form onsubmit={save}>
    <label class="chk"><input type="checkbox" bind:checked={cfg.enabled} /> aanmelden via forward-auth toestaan</label>
    <label class="lbl" for="fw-h">Header met de gebruikersnaam</label>
    <input id="fw-h" bind:value={cfg.user_header} />
    <label class="lbl" for="fw-u">Naam bij Authentik = account hier (één per regel). Alleen wie hier of in een groep staat,
      komt binnen: nooit vanzelf op dezelfde naam.</label>
    <textarea id="fw-u" rows="2" bind:value={users} placeholder="akadmin=jonas"></textarea>
    <label class="lbl" for="fw-g">Groep bij Authentik = account hier, voor een naam zonder eigen account (één per regel, de eerste
      die past wint). Een alleen-lezen account maakt er een kijker van, zonder 2FA; een beheerder heeft 2FA nodig.</label>
    <textarea id="fw-g" rows="2" bind:value={groups} placeholder="homepage-kijkers=huisgenoot"></textarea>
    {#if geweigerd}
      <p class="hint">{geweigerd.name} kwam via Authentik binnen ({new Date(geweigerd.at).toLocaleString('nl-BE')}), maar is aan
        geen account gekoppeld. Ben jij dat?
        <button type="button" class="mini" onclick={koppel}>koppel {geweigerd.name} aan {cfg.me}</button></p>
    {/if}
    {#if cfg.last}<p class="hint">Laatst aangemeld: {cfg.last.name} als {cfg.last.user}{cfg.last.group ? ` (groep ${cfg.last.group})` : ''}, {new Date(cfg.last.at).toLocaleString('nl-BE')}</p>{/if}
    {#if msg}<p class="ok">{msg}</p>{/if}
    <div class="row foot">
      <button class="btn">Opslaan</button>
      {#if cfg.has_secret}<button type="button" class="mini" onclick={(e) => save(e, true)}>nieuw geheim</button>{/if}
    </div>
  </form>
  {#if snippet}
    <p class="hint">In NPM, bij de proxy host van het dashboard → Advanced, onder het blok van Authentik (binnen
      <code>location /</code>). De laatste regel geeft je groepen door (voor de koppeling hierboven):</p>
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
