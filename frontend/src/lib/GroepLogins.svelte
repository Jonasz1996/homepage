<script>
  import { api } from './api.js'
  import { ask } from './dialog.svelte.js'

  // ⚿ → authentik: wie al via een groep binnenkwam (ronde 5 nr. 3). De eerste keer per groep en naam gaf een melding;
  // vergeten = de volgende login geeft er weer een.
  let rows = $state(null)
  let error = $state('')

  // Hoe lang een sessie via een groep geldt (ronde 6 nr. 2): leeg = zoals elke sessie.
  let duur = $state(null)
  let duurMsg = $state('')
  async function load() {
    try { rows = await api('/auth/groep-logins'); error = '' } catch (e) { error = e.message }
    try { duur = await api('/auth/groep-sessie') } catch { /* oudere backend */ }
  }
  async function saveDuur(e) {
    duurMsg = ''
    const v = e.currentTarget.value
    try {
      const r = await api('/auth/groep-sessie', { method: 'PUT', body: { dagen: v ? Number(v) : null } })
      duur = { ...duur, dagen: r.dagen }
      duurMsg = r.ingekort ? `Opgeslagen; ${r.ingekort} lopende sessies ingekort.` : 'Opgeslagen.'
    } catch (err) { error = err.message }
  }
  load()

  async function forget(r) {
    const all = !r
    if (all && !(await ask('Alle namen vergeten? Bij de volgende login via een groep krijg je weer een melding.', { ok: 'Vergeten' }))) return
    try {
      await api(`/auth/groep-logins${all ? '' : `?key=${encodeURIComponent(r.key)}`}`, { method: 'DELETE' })
      await load()
    } catch (e) { error = e.message }
  }
  const when = (ts) => (ts ? new Date(ts).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' }) : '?')
</script>

{#if duur}
  <div class="duur">
    <label class="lbl" for="gl-duur">Sessie via een groep geldt</label>
    <select id="gl-duur" value={duur.dagen ?? ''} onchange={saveDuur}>
      <option value="">zoals elke sessie ({duur.standaard} dagen, verlengt bij gebruik)</option>
      {#each [1, 7, 30] as d (d)}<option value={d}>{d} {d === 1 ? 'dag' : 'dagen'}, daarna opnieuw via Authentik</option>{/each}
      {#if duur.dagen && ![1, 7, 30].includes(duur.dagen)}<option value={duur.dagen}>{duur.dagen} dagen</option>{/if}
    </select>
    {#if duurMsg}<span class="hint">{duurMsg}</span>{/if}
  </div>
{/if}
{#if rows?.length}
  <section class="gl" aria-label="via een groep binnengekomen">
    <h4>Via een groep binnengekomen</h4>
    <p class="hint">Namen bij Authentik die zonder eigen account binnenkwamen, via een groep. Bij de eerste keer kreeg je
      een melding. <em>vergeten</em>: de volgende keer weer een melding.</p>
    <ul>
      {#each rows as r (r.key)}
        <li>
          <span><b>{r.name}</b> via groep {r.group}{r.user ? ` als ${r.user}` : ''}</span>
          <small>eerste keer {when(r.at)}{r.ip ? ` vanaf ${r.ip}` : ''}{r.via ? ` (${r.via})` : ''}</small>
          <button class="mini" onclick={() => forget(r)}>vergeten</button>
        </li>
      {/each}
    </ul>
    {#if rows.length > 1}<button class="mini x" onclick={() => forget(null)}>alles vergeten</button>{/if}
  </section>
{/if}
{#if error}<p class="err">{error}</p>{/if}

<style>
  .gl { margin-top: 14px }
  .duur { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; margin-top: 14px }
  .lbl { font-size: 12px; color: var(--muted) }
  h4 { margin: 0 0 4px; font-size: 13px }
  .hint { color: var(--muted); font-size: 12px }
  .err { color: var(--err); font-size: 13px }
  ul { list-style: none; padding: 0; margin: 6px 0 }
  li { display: flex; flex-wrap: wrap; gap: 4px 10px; align-items: baseline; padding: 5px 8px; border-radius: 8px; margin-bottom: 3px; background: var(--fill); font-size: 13px }
  li small { color: var(--muted); flex: 1 1 200px }
</style>
