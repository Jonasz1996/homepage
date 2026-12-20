<script>
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import CopyCmd from './CopyCmd.svelte'
  import { dateLocale, t } from './i18n.js'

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
  const when = (ts) => (ts ? new Date(ts).toLocaleString(dateLocale()) : '—')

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

  async function renew(tok) {
    if (!(await ask(t('tokens.vernieuwen_vraag', { naam: tok.name, begin: tok.prefix }), { ok: t('alg.vernieuwen') }))) return
    try {
      fresh = await withReauth(() => api(`/tokens/${tok.id}/vernieuwen`, { method: 'POST' }))
      await load()
    } catch (e) { error = e.message }
  }

  async function revoke(tok) {
    const van = tok.owner ? ` ${t('tokens.van', { wie: tok.owner })}` : ''
    if (!(await ask(t('tokens.intrekken_vraag', { naam: tok.name + van, begin: tok.prefix }), { ok: t('tokens.intrekken'), danger: true }))) return
    try { await api(`/tokens/${tok.id}`, { method: 'DELETE' }); if (fresh?.id === tok.id) fresh = null; await load() } catch (e) { error = e.message }
  }
</script>

<p class="hint">{@html t('tokens.uitleg')}</p>
{#if error}<p class="err">{error}</p>{/if}
<!-- data-nodirty: een token maken is meteen bewaard; sluiten hoeft niets te vragen. -->
<form class="row" data-nodirty onsubmit={create}>
  <input aria-label={t('tokens.naam_lbl')} placeholder={t('tokens.naam_ph')} maxlength="64" bind:value={name} required />
  <input class="days" type="number" min="1" max="3650" aria-label={t('tokens.dagen_lbl')} placeholder={t('tokens.dagen_ph')} bind:value={dagen} />
  <button class="btn" disabled={!name.trim()}>{t('tokens.maken')}</button>
  {#if pages.length}
    <fieldset class="pag">
      <legend>{t('tokens.paginas_lbl')}</legend>
      {#each pages as p (p.id)}
        <label><input type="checkbox" value={p.id} bind:group={kies} /> {p.name}</label>
      {/each}
    </fieldset>
  {/if}
</form>
{#if fresh}
  <p class="ok">{t('tokens.eenmalig', { naam: fresh.name })}</p>
  <CopyCmd cmd={fresh.token} />
  <!-- Ronde 28 nr. 6: meteen proberen, met het adres waarop je nu zit. -->
  <p class="hint">{t('tokens.proberen')}</p>
  <CopyCmd cmd={curl(fresh.token)} />
{/if}
<!-- data-nodirty: alleen een filter, niets om te bewaren. -->
<label class="alle" data-nodirty><input type="checkbox" bind:checked={alle} onchange={load} /> {t('tokens.alle')}</label>
{#if tokens.length}
  <table class="tbl">
    <thead><tr>{#if alle}<th>{t('tokens.h_van')}</th>{/if}<th>{t('routes.naam')}</th><th>{t('tokens.h_begin')}</th><th>{t('tokens.h_gemaakt')}</th><th>{t('tokens.h_verloopt')}</th><th>{t('tokens.h_paginas')}</th><th>{t('tokens.h_gebruikt')}</th><th></th></tr></thead>
    <tbody>
      {#each tokens as tok (tok.id)}
        <tr>
          {#if alle}<td>{tok.owner}</td>{/if}<td>{tok.name}</td><td><code>{tok.prefix}…</code></td><td>{when(tok.created_at)}</td><td>{tok.expires_at ? when(tok.expires_at) : t('tokens.nooit')}</td>
          <td>{tok.paginas ? tok.paginas.map(pageName).join(', ') : t('tokens.alle_p')}</td>
          <td>{when(tok.last_used_at)}{tok.last_ip ? ` · ${tok.last_ip}` : ''}</td>
          <td class="acts">{#if !tok.owner}<button class="mini" onclick={() => renew(tok)}>{t('tokens.vernieuwen_k')}</button>{/if}
            <button class="mini x" onclick={() => revoke(tok)}>{t('tokens.intrekken_k')}</button></td>
        </tr>
      {/each}
    </tbody>
  </table>
{:else}
  <p class="hint">{t('tokens.geen')}</p>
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
