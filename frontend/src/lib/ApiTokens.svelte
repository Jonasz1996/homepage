<script>
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import CopyCmd from './CopyCmd.svelte'

  // ⚿ → API-tokens (ronde 27 nr. 2, backend/app/apitokens.py): voor een extensie of script, zonder Authentik en
  // zonder browser. Alleen lezen: een token ziet wat een kijker ziet.
  let tokens = $state([])
  let name = $state('')
  let dagen = $state('')
  let fresh = $state(null)
  let error = $state('')
  // Ronde 28 nr. 5: een beheerder ziet ook de tokens van andere accounts (bv. een kijker voor een extensie).
  let alle = $state(false)
  // Ronde 29 nr. 2: een token beperken tot pagina's (leeg = alles wat het account ziet).
  let pages = $state([])
  let kies = $state([])
  api('/layout').then((r) => (pages = r.pages || [])).catch(() => {})
  const pageName = (id) => pages.find((p) => p.id === id)?.name ?? `#${id}`
  const curl = (tok) => `curl -s -H "Authorization: Bearer ${tok}" ${location.origin}/api/overzicht?delen=status`
  const when = (t) => (t ? new Date(t).toLocaleString('nl-BE') : '—')

  async function load() {
    try { tokens = await api(alle ? '/tokens?alle=1' : '/tokens'); error = '' } catch (e) { error = e.message }
  }
  load()

  async function create(e) {
    e.preventDefault()
    error = ''
    try {
      fresh = await withReauth(() => api('/tokens', { method: 'POST', body: { name: name.trim(), ...(+dagen ? { dagen: +dagen } : {}), ...(kies.length ? { paginas: kies } : {}) } }))
      name = ''
      dagen = ''
      kies = []
      await load()
    } catch (err) { error = err.message }
  }

  // Ronde 29 nr. 3: nieuw geheim, zelfde naam en looptijd; het oude werkt meteen niet meer.
  async function renew(t) {
    if (!(await ask(`Het token ${t.name} (${t.prefix}…) vernieuwen? Het oude werkt dan meteen niet meer; zet het nieuwe in je extensie of script.`, { ok: 'Vernieuwen' }))) return
    try {
      fresh = await withReauth(() => api(`/tokens/${t.id}/vernieuwen`, { method: 'POST' }))
      await load()
    } catch (e) { error = e.message }
  }

  async function revoke(t) {
    const van = t.owner ? ` van ${t.owner}` : ''
    if (!(await ask(`Het token ${t.name}${van} (${t.prefix}…) intrekken? Wat het gebruikt, werkt dan niet meer.`, { ok: 'Intrekken', danger: true }))) return
    try { await api(`/tokens/${t.id}`, { method: 'DELETE' }); if (fresh?.id === t.id) fresh = null; await load() } catch (e) { error = e.message }
  }
</script>

<p class="hint">Voor een browserextensie of een script dat de stand van je tegels leest: zonder Authentik en zonder
  2FA-app. Een token kan alleen <b>lezen</b> wat een kijker ziet (de tegels en hun status), ook dat van een beheerder.
  Stuur het mee als <code>Authorization: Bearer hp_…</code>.</p>
{#if error}<p class="err">{error}</p>{/if}
<!-- data-nodirty: een token maken is meteen bewaard; sluiten hoeft niets te vragen. -->
<form class="row" data-nodirty onsubmit={create}>
  <input aria-label="Naam van het token" placeholder="naam, bv. firefox-extensie" maxlength="64" bind:value={name} required />
  <input class="days" type="number" min="1" max="3650" aria-label="Geldig voor zoveel dagen" placeholder="dagen (leeg = altijd)" bind:value={dagen} />
  <button class="btn" disabled={!name.trim()}>Token maken</button>
  {#if pages.length > 1}
    <fieldset class="pag">
      <legend>Alleen deze pagina's (niets aangevinkt = alles)</legend>
      {#each pages as p (p.id)}
        <label><input type="checkbox" value={p.id} bind:group={kies} /> {p.name}</label>
      {/each}
    </fieldset>
  {/if}
</form>
{#if fresh}
  <p class="ok">Het token {fresh.name}: je ziet het maar één keer.</p>
  <CopyCmd cmd={fresh.token} />
  <!-- Ronde 28 nr. 6: meteen proberen, met het adres waarop je nu zit. -->
  <p class="hint">Proberen: de stand van je tegels als JSON.</p>
  <CopyCmd cmd={curl(fresh.token)} />
{/if}
<!-- data-nodirty: alleen een filter, niets om te bewaren. -->
<label class="alle" data-nodirty><input type="checkbox" bind:checked={alle} onchange={load} /> ook de tokens van andere accounts</label>
{#if tokens.length}
  <table class="tbl">
    <thead><tr>{#if alle}<th>van</th>{/if}<th>naam</th><th>begin</th><th>gemaakt</th><th>verloopt</th><th>pagina's</th><th>laatst gebruikt</th><th></th></tr></thead>
    <tbody>
      {#each tokens as t (t.id)}
        <tr>
          {#if alle}<td>{t.owner}</td>{/if}<td>{t.name}</td><td><code>{t.prefix}…</code></td><td>{when(t.created_at)}</td><td>{t.expires_at ? when(t.expires_at) : 'nooit'}</td>
          <td>{t.paginas ? t.paginas.map(pageName).join(', ') : 'alle'}</td>
          <td>{when(t.last_used_at)}{t.last_ip ? ` · ${t.last_ip}` : ''}</td>
          <td class="acts">{#if !t.owner}<button class="mini" onclick={() => renew(t)}>vernieuwen</button>{/if}
            <button class="mini x" onclick={() => revoke(t)}>intrekken</button></td>
        </tr>
      {/each}
    </tbody>
  </table>
{:else}
  <p class="hint">Nog geen tokens.</p>
{/if}

<style>
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 8px 0 }
  .row input { flex: 1 1 180px }
  .row .days { flex: 0 1 170px }
  .pag { flex: 1 1 100%; display: flex; flex-wrap: wrap; gap: 4px 12px; border: 1px solid var(--line); border-radius: 8px;
         padding: 6px 10px; font-size: 12.5px; color: var(--muted) }
  .pag label { display: flex; gap: 5px; align-items: center }
  table { width: 100%; margin-top: 8px }
  .acts { white-space: nowrap }
  .alle { display: flex; gap: 6px; align-items: center; font-size: 12.5px; color: var(--muted); margin: 4px 0 }
</style>
