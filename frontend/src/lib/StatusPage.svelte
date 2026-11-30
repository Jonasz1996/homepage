<script>
  import { onMount } from 'svelte'
  import Card from './Card.svelte'

  // De openbare statuspagina op /status (BACKLOG ronde 1 nr. 2): zonder login, alleen wat je in ⚙ → Statuspagina koos.
  let data = $state(null)
  let error = $state('')

  async function load() {
    try {
      const r = await fetch('/api/openbaar/status', { headers: { 'X-Requested-With': 'homepage' } })
      if (r.status === 404) { error = 'Er is hier geen statuspagina.'; data = null; return }
      if (!r.ok) throw new Error(`fout ${r.status}`)
      data = await r.json()
      document.title = data.title
      error = ''
    } catch (e) { error = `Status ophalen lukte niet (${e.message}).` }
  }
  onMount(() => {
    load()
    const t = setInterval(() => { if (!document.hidden) load() }, 60000)
    return () => clearInterval(t)
  })

  const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(v >= 0.9995 ? 0 : 2)}%`)
  const OVERALL = { ok: 'Alles werkt', storing: 'Storing', onderhoud: 'Onderhoud bezig' }
  const STATE = { up: 'werkt', down: 'storing', onderhoud: 'onderhoud', onbekend: 'onbekend' }
  const at = (t) => new Date(t).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' })
</script>

<main class="sp">
  {#if error}
    <p class="hint">{error}</p>
  {:else if data}
    <Card prompt="~$" title={`status ${data.title.toLowerCase()}`}>
      <div class="pad">
        <h1 class="ov {data.overall}">{OVERALL[data.overall]}{data.down ? ` (${data.down})` : ''}</h1>
        {#if data.intro}<p class="intro">{data.intro}</p>{/if}
        <ul>
          {#each data.services as s}
            <li class={s.status}>
              <i></i>
              <span class="n">{s.name}</span>
              <span class="st">{STATE[s.status]}{s.onderhoud_tot ? ` tot ${at(s.onderhoud_tot)}` : ''}</span>
              <span class="up" title="uptime 24 uur · 7 dagen">{pct(s.uptime_24h)} · {pct(s.uptime_7d)}</span>
            </li>
          {:else}
            <li class="onbekend"><span class="n">Nog geen services gekozen.</span></li>
          {/each}
        </ul>
        <p class="hint">Bijgewerkt {at(data.at)} · uptime over 24 uur · 7 dagen</p>
      </div>
    </Card>
  {:else}
    <p class="hint">Laden...</p>
  {/if}
</main>

<style>
  .sp { max-width: 720px; margin: 8vh auto; padding: 0 16px }
  .pad { padding: 16px 18px }
  h1 { margin: 0 0 6px; font-size: 22px }
  .ov.ok { color: var(--ok) }
  .ov.storing { color: var(--err) }
  .ov.onderhoud { color: var(--mid) }
  .intro { color: var(--muted); font-size: 13px; margin: 0 0 10px }
  ul { list-style: none; padding: 0; margin: 12px 0 }
  li { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 8px; background: var(--fill); margin-bottom: 4px; font-size: 13.5px }
  li i { width: 9px; height: 9px; border-radius: 50%; background: var(--dim); flex: none }
  li.up i { background: var(--ok) }
  li.down i { background: var(--err) }
  li.onderhoud i { background: var(--mid) }
  .n { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-h) }
  .st { color: var(--muted); font-size: 12px }
  li.down .st { color: var(--err) }
  .up { color: var(--dim); font-size: 12px; font-variant-numeric: tabular-nums }
  .hint { color: var(--muted); font-size: 12px }
  @media (max-width: 560px) { .up { display: none } }
</style>
