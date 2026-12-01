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
      document.title = pageTitle(data)
      error = ''
    } catch (e) { error = `Status ophalen lukte niet (${e.message}).` }
  }
  onMount(() => {
    load()
    const t = setInterval(() => { if (!document.hidden) load() }, 60000)
    return () => clearInterval(t)
  })

  // Ronde 25 nr. 5: een storing of onderhoud staat ook in de titel van het tabblad, zodat je het ziet zonder te kijken.
  function pageTitle(d) {
    if (d.overall === 'storing') return `(${d.down} ${d.down === 1 ? 'storing' : 'storingen'}) ${d.title}`
    if (d.overall === 'onderhoud') return `(onderhoud) ${d.title}`
    return d.title
  }
  const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(v >= 0.9995 ? 0 : 2)}%`)
  const OVERALL = { ok: 'Alles werkt', storing: 'Storing', onderhoud: 'Onderhoud bezig' }
  const STATE = { up: 'werkt', down: 'storing', onderhoud: 'onderhoud', onbekend: 'onbekend' }
  const dayClass = (d) => (d == null ? 'none' : d >= 0.999 ? 'g' : d >= 0.95 ? 'o' : 'r')
  const dayLabel = (back) => (back === 0 ? 'vandaag' : new Date(Date.now() - back * 86400000).toLocaleDateString('nl-BE', { day: 'numeric', month: 'short' }))
  // Secties (ronde 5 nr. 6): tegels met dezelfde sectie samen, in de volgorde waarin ze eerst voorkomen.
  const secties = $derived.by(() => {
    const out = []
    for (const s of data?.services || []) {
      let sec = out.find((x) => x.naam === (s.sectie || ''))
      if (!sec) out.push((sec = { naam: s.sectie || '', items: [] }))
      sec.items.push(s)
    }
    return out
  })
  const at = (t) => new Date(t).toLocaleString('nl-BE', { dateStyle: 'short', timeStyle: 'short' })
  // Gepland onderhoud (ronde 7 nr. 1): "zo 6/12 03:00 – 04:00", met de datum van het einde als het een andere dag is.
  const day = (t) => new Date(t).toLocaleDateString('nl-BE', { weekday: 'short', day: 'numeric', month: 'numeric' })
  const hm = (t) => new Date(t).toLocaleTimeString('nl-BE', { hour: '2-digit', minute: '2-digit' })
  const span = (x) => `${day(x.van)} ${hm(x.van)} – ${day(x.tot) === day(x.van) ? '' : `${day(x.tot)} `}${hm(x.tot)}`
  const dur = (s) => (s < 60 ? `${s} s` : s < 3600 ? `${Math.round(s / 60)} min` : s < 172800 ? `${Math.round(s / 360) / 10} u` : `${Math.round(s / 86400)} dagen`)
</script>

<svelte:head>
  <meta name="color-scheme" content="light dark" />
  {#if !data?.indexeren}<meta name="robots" content="noindex, nofollow" />{/if}
  <link rel="alternate" type="application/atom+xml" title="Storingen" href="/api/openbaar/status.atom" />
</svelte:head>

<main class="sp">
  {#if error}
    <p class="hint">{error}</p>
  {:else if data}
    <Card prompt="~$" title={`status ${data.title.toLowerCase()}`}>
      <div class="pad">
        <h1 class="ov {data.overall}">{OVERALL[data.overall]}{data.down ? ` (${data.down})` : ''}</h1>
        {#if data.intro}<p class="intro">{data.intro}</p>{/if}
        {#if data.bericht}<p class="msg {data.bericht_niveau}">{data.bericht}</p>{/if}
        {#each secties as sec (sec.naam)}
        {#if sec.naam}<h2 class="sec">{sec.naam}</h2>{/if}
        <ul>
          {#each sec.items as s}
            <li class={s.status}>
              <i></i>
              <span class="n">{s.name}</span>
              <span class="st">{STATE[s.status]}{s.onderhoud_tot ? ` tot ${at(s.onderhoud_tot)}` : ''}</span>
              <span class="up" title="uptime 24 uur · 7 dagen · 30 dagen">{pct(s.uptime_24h)} · {pct(s.uptime_7d)}{s.uptime_30d !== undefined ? ` · ${pct(s.uptime_30d)}` : ''}</span>
              {#if s.ms_24h != null}<span class="ms" title="gemiddelde responstijd, 24 uur">{s.ms_24h} ms</span>{/if}
              {#if s.days}
                <span class="days" aria-label="laatste 30 dagen">
                  {#each s.days as d, i}<i class={dayClass(d)} title="{dayLabel(s.days.length - 1 - i)}: {d == null ? 'geen checks' : pct(d)}"></i>{/each}
                </span>
              {/if}
            </li>
          {/each}
        </ul>
        {:else}
        <ul><li class="onbekend"><span class="n">Nog geen services gekozen.</span></li></ul>
        {/each}
        {#if data.gepland?.length}
          <h2>Gepland onderhoud</h2>
          <ul class="inc plan">
            {#each data.gepland as x}
              <li><span class="st">{span(x)}</span><span class="n">{x.names.join(', ')}</span></li>
            {/each}
          </ul>
        {/if}
        {#if data.storingen?.length}
          <h2>Storingen, laatste 7 dagen</h2>
          <ul class="inc">
            {#each data.storingen as x}
              <li class:open={!x.tot}><span class="n">{x.name}</span>
                <span class="st">{at(x.van)} – {x.tot ? at(x.tot) : 'nu'} · {dur(x.duur_s)}{x.tot ? '' : ', loopt nog'}</span>
                {#if x.uitleg}<span class="why">{x.uitleg}</span>{/if}</li>
            {/each}
          </ul>
        {:else if data.storingen}
          <p class="hint">Geen storingen in de laatste 7 dagen.</p>
        {/if}
        <p class="hint">Bijgewerkt {at(data.at)} · uptime over 24 uur · 7 dagen · 30 dagen ·
          <a href="/api/openbaar/status.atom" type="application/atom+xml">volgen (feed)</a></p>
      </div>
    </Card>
  {:else}
    <p class="hint">Laden...</p>
  {/if}
</main>

<style>
  .why { flex: 1 1 100%; color: var(--text); font-size: 12.5px; margin-top: 2px }
  .sec { font-size: 13px; color: var(--muted); margin: 14px 0 -6px; font-weight: 600; text-transform: lowercase }
  .sp { max-width: 720px; margin: 8vh auto; padding: 0 16px }
  .pad { padding: 16px 18px }
  h1 { margin: 0 0 6px; font-size: 22px }
  .ov.ok { color: var(--ok) }
  .ov.storing { color: var(--err) }
  .ov.onderhoud { color: var(--mid) }
  .intro { color: var(--muted); font-size: 13px; margin: 0 0 10px }
  ul { list-style: none; padding: 0; margin: 12px 0 }
  li { flex-wrap: wrap; }
  .days { flex: 1 1 100%; display: flex; gap: 2px; height: 14px }
  .days i { flex: 1; border-radius: 2px; background: var(--fill-h) }
  .days i.g { background: var(--ok) }
  .days i.o { background: var(--mid) }
  .days i.r { background: var(--err) }
  h2 { font-size: 13px; margin: 14px 0 6px; color: var(--muted); font-weight: 600 }
  .inc li { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 13px; padding: 4px 0 }
  .inc li.open .n { color: var(--err) }
  .plan .st { color: var(--mid) }
  .msg { padding: 8px 10px; border-radius: 8px; background: var(--fill); font-size: 13px; border-left: 3px solid var(--muted) }
  .msg.onderhoud { border-left-color: var(--mid) }
  .msg.storing { border-left-color: var(--err) }
  li { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 8px; background: var(--fill); margin-bottom: 4px; font-size: 13.5px }
  li i { width: 9px; height: 9px; border-radius: 50%; background: var(--dim); flex: none }
  li.up i { background: var(--ok) }
  li.down i { background: var(--err) }
  li.onderhoud i { background: var(--mid) }
  .n { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-h) }
  .st { color: var(--muted); font-size: 12px }
  li.down .st { color: var(--err) }
  .up { color: var(--dim); font-size: 12px; font-variant-numeric: tabular-nums }
  .ms { color: var(--dim); font-size: 12px; font-variant-numeric: tabular-nums }
  .hint { color: var(--muted); font-size: 12px }
  @media (max-width: 560px) { .up, .ms { display: none } }
  /* Ronde 7 nr. 4: een bezoeker met een licht systeemthema krijgt een lichte pagina. Alleen hier: de statuspagina is
     een eigen pagina (main.js), het dashboard zelf blijft donker. Kleuren met minstens 4,5:1 tegen de kaart. */
  @media (prefers-color-scheme: light) {
    :global(:root) {
      --bg: #eef0f3; --text: #24292f; --text-h: #0d1117; --muted: #57606a; --dim: #5f6873;
      --ok: #1a7f37; --err: #c4232d; --mid: #8a5a00;
      --card: rgba(255, 255, 255, .92); --line: rgba(0, 0, 0, .1); --line-2: rgba(0, 0, 0, .16);
      --fill: rgba(0, 0, 0, .04); --fill-h: rgba(0, 0, 0, .08);
    }
    :global(body::after), :global(#bg) { display: none }
    :global(.card) { box-shadow: 0 10px 30px rgba(0, 0, 0, .08) }
    :global(.bar) { background: rgba(0, 0, 0, .03) }
    :global(.card.glow::before) { display: none }
  }
</style>
