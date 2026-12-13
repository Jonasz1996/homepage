<script>
  import { onMount, onDestroy } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dash } from './dash.svelte.js'
  import { markdown } from './markdown.js'
  import CopyCmd from './CopyCmd.svelte'
  import Modal from './Modal.svelte'

  // Plugin Over & updates (Jonas, 2026-12-13): versie, nieuwe releases met hun notes, bijwerken met één knop (niet op
  // ClusterForge), documentatie en een bescheiden Buy me a coffee-link. Backend: backend/app/routers/overupdates.py.
  let { onclose } = $props()

  let d = $state(null)
  let error = $state('')
  let ok = $state('')
  let busy = $state(false)
  let open = $state({})
  let upd = $state(null)
  let lost = $state(false)
  let form = $state({ repo: '', docs_url: '', koffie_url: '', voorlopig: false })
  let timer = null

  const fill = (x) => { d = x; form = { ...x.instellingen } }
  const load = async () => { try { fill(await api('/over')) } catch (e) { error = e.message } }
  onMount(async () => {
    await load()
    if (d?.zelfupdate?.bezig) follow()
  })
  onDestroy(() => clearTimeout(timer))

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try { fill(await fn()); ok = done } catch (e) { error = e.message } finally { busy = false }
  }
  const controleren = () => run(() => api('/over/controleren', { method: 'POST' }))
  const bewaar = () => run(() => withReauth(() => api('/over/instellingen', { method: 'PUT', body: form })), 'Bewaard.')

  // Tijdens de update herstart de API: dan even geen antwoord, gewoon blijven vragen.
  async function poll() {
    try {
      upd = await api('/over/update'); lost = false
    } catch { lost = true }
    if (!upd || upd.bezig || lost) timer = setTimeout(poll, 3000)
    else await load()
  }
  function follow() { clearTimeout(timer); poll() }

  async function bijwerken(r) {
    const yes = await ask(`Bijwerken naar ${r.tag}?`, {
      title: 'zelfupdate', ok: 'Bijwerken',
      lines: ['Eerst een kopie van /etc/homepage en van de database.', 'Dan de update: het dashboard is een minuut of twee weg.',
        'Wordt de homepage daarna niet gezond, dan gaat alles automatisch terug naar de vorige versie.'],
    })
    if (!yes) return
    busy = true; error = ''; ok = ''
    try {
      await withReauth(() => api('/over/update', { method: 'POST', body: { tag: r.tag } }))
      upd = { bezig: true, status: { toestand: 'bezig', stap: 'start', tag: r.tag }, log: [] }
      setTimeout(follow, 2000)
    } catch (e) { error = e.message } finally { busy = false }
  }

  // De nieuwste nieuwe release staat open, de rest dicht.
  const isOpen = (r) => open[r.tag] ?? (r === d.releases[0] && !!r.nieuwer)
  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''
  const STAP = { start: 'starten', backup: 'kopie maken', ophalen: 'ophalen', installeren: 'installeren', healthcheck: 'healthcheck', terugzetten: 'terugzetten', klaar: 'klaar' }
  const st = $derived(upd?.status || d?.zelfupdate?.status)
  const zu = $derived(d?.zelfupdate)
  const cf = $derived(d?.versie?.beheerd_door === 'clusterforge')
  // De stappen voor ClusterForge: de nieuwste nieuwe release (anders de nieuwste), en de branch waar ze van komt.
  const cfRel = $derived(d ? (d.releases.find((r) => r.nieuwer) || d.laatste) : null)
  const cfTag = $derived(cfRel?.tag || '')
  const cfBranch = $derived(cfRel?.branch && !/^[0-9a-f]{40}$/.test(cfRel.branch) ? cfRel.branch : '')
  const dirty = $derived(!!d && JSON.stringify(form) !== JSON.stringify(d.instellingen))
</script>

<Modal title="over & updates" wide {onclose} guard={() => dirty}>
  {#if d}
    <section class="blok">
      <h3 class="h">Versie</h3>
      <p class="ver"><b>{d.versie.versie}</b>
        {#if d.versie.commit}<span class="hint small mono">
          {#if d.repo?.web?.includes('github.com')}<a href={`${d.repo.web}/commit/${d.versie.commit}`} target="_blank" rel="noopener noreferrer">{d.versie.commit.slice(0, 7)}</a>{:else}{d.versie.commit.slice(0, 7)}{/if}
        </span>{/if}
        {#if d.versie.kanaal}<span class="tag">{d.versie.kanaal}</span>{/if}
      </p>
      <p class="hint small">
        {#if d.versie.gebouwd}Gebouwd {when(d.versie.gebouwd)}.{/if}
        {#if d.versie.geinstalleerd}Geïnstalleerd {when(d.versie.geinstalleerd)}.{/if}
      </p>
    </section>

    <section class="blok">
      <h3 class="h">Updates
        <button class="mini" disabled={busy} onclick={controleren}>{busy ? 'Bezig…' : 'Nu controleren'}</button>
      </h3>
      {#if d.repo}
        <p class="hint small">Releases van <a href={d.repo.web} target="_blank" rel="noopener noreferrer">{d.repo.naam}</a>
          {#if d.gecontroleerd}· gecontroleerd {when(d.gecontroleerd)}{/if}</p>
      {/if}
      {#if d.fout}<p class="err small">Controleren mislukt: {d.fout}</p>{/if}

      {#if cf}
        <div class="cf" role="alert">
          <b>⚠ Niet via hier updaten: deze installatie wordt beheerd door ClusterForge.</b>
          <p class="small">ClusterForge bouwt en migreert alle nodes van de homepage-cluster samen. Een update van op één
            node zou de code onder de draaiende cluster vervangen. Zo werk je bij naar {cfTag ? 'de nieuwste release' : 'een nieuwe versie'}:</p>
          <ol class="small stappen">
            <li>Open {#if d.instellingen.cf_url}<a href={d.instellingen.cf_url} target="_blank" rel="noopener noreferrer">ClusterForge</a>{:else}ClusterForge{/if}
              en kies je homepage-cluster{#if !d.instellingen.cf_url} <span class="hint">(adres instelbaar hieronder)</span>{/if}.</li>
            <li>Kaart <b>Specificatie</b> → knop <b>Wijzigen…</b></li>
            <li>Veld <b>Versie van de homepage</b>: vul de release-tag in{#if cfTag}:{/if}
              {#if cfTag}<CopyCmd cmd={cfTag} />{/if}
              {#if cfBranch}<span class="hint">Of de branch <code>{cfBranch}</code> voor de nieuwste ontwikkelversie (niet aanbevolen), of een commit-SHA.</span>{/if}
            </li>
            <li>Knop <b>Toepassen</b>. ClusterForge bouwt elke node na elkaar en zet de database één keer bij; de homepage blijft
              ondertussen bereikbaar via de andere nodes.</li>
            <li>Daarna staat hier {cfTag || 'de nieuwe versie'}. Meldt Aandacht nog "herstart nodig", dan op elke node:
              <CopyCmd cmd="systemctl restart cf-homepage-api cf-homepage-worker" /></li>
          </ol>
        </div>
      {/if}

      {#if st && (upd || st.toestand === 'bezig' || (st.eind && Date.now() - new Date(st.eind) < 86400000))}
        <div class="upd" class:fout={st.toestand === 'mislukt'} class:terug={st.toestand === 'teruggezet'} class:klaar={st.toestand === 'klaar'}>
          <b>Zelfupdate {st.tag}</b>
          {#if st.toestand === 'bezig'}<span class="tag">{STAP[st.stap] || st.stap}…</span>{:else}<span class="tag">{st.toestand}</span>{/if}
          {#if lost}<span class="hint small">de homepage herstart, even geduld…</span>{/if}
          {#if st.bericht}<p class="small">{st.bericht}</p>{/if}
          {#if upd?.log?.length}
            <details><summary class="hint small">log</summary><pre class="log">{upd.log.join('\n')}</pre></details>
          {:else if !upd}
            <button class="mini" onclick={follow}>log tonen</button>
          {/if}
        </div>
      {/if}

      {#if !d.releases.length && !d.fout}
        <p class="hint">Nog geen releases gevonden.</p>
      {:else if !d.update_beschikbaar && d.laatste}
        <p class="good">Je hebt de nieuwste versie ({d.laatste.tag}).</p>
      {/if}

      {#each d.releases as r (r.tag)}
        <div class="rel" class:nieuw={r.nieuwer}>
          <div class="rh">
            <b>{r.naam}</b>
            {#if r.naam !== r.tag}<span class="mono small">{r.tag}</span>{/if}
            {#if r.voorlopig}<span class="tag warn">voorlopig</span>{/if}
            {#if r.nieuwer}<span class="tag">nieuw</span>{/if}
            <span class="hint small">{when(r.datum)}</span>
            <span class="sp"></span>
            {#if r.url}<a class="small" href={r.url} target="_blank" rel="noopener noreferrer">op GitHub</a>{/if}
            {#if r.notes}<button class="mini" onclick={() => (open[r.tag] = !isOpen(r))}>{isOpen(r) ? 'notes verbergen' : 'release-notes'}</button>{/if}
            {#if r.nieuwer !== false && cf}
              <button class="btn" disabled title="Beheerd door ClusterForge: bijwerken gaat daar">Bijwerken: via ClusterForge</button>
            {:else if r.nieuwer !== false && zu?.kan && !dash.viewer}
              <button class="btn" disabled={busy || zu.bezig || upd?.bezig} onclick={() => bijwerken(r)}>Bijwerken naar {r.tag}</button>
            {/if}
          </div>
          {#if isOpen(r)}
            <div class="md">{@html markdown(r.notes)}</div>
          {/if}
        </div>
      {/each}

      {#if d.update_beschikbaar && !zu?.kan && zu?.reden !== 'clusterforge'}
        <p class="hint small">Bijwerken met één knop kan hier nog niet{zu?.reden === 'geen_rechten' ? ' (de API mag de aanvraag niet neerleggen)' : ''}.
          Werk één keer bij als root op de container; daarna staat de knop hier:</p>
        <CopyCmd cmd="KANAAL=stabiel bash /opt/homepage/deploy/bootstrap.sh" />
      {/if}
    </section>

    <section class="blok links">
      {#if d.docs_url}<a href={d.docs_url} target="_blank" rel="noopener noreferrer">Documentatie</a>{/if}
      {#if d.repo}<a href={`${d.repo.web}/releases`} target="_blank" rel="noopener noreferrer">Alle releases</a>{/if}
    </section>
    {#if d.koffie_url}
      <p class="koffie">Wil je patches, nieuwe functies en nieuwe projecten blijven krijgen? Trakteer me dan op een koffie:
        <a href={d.koffie_url} target="_blank" rel="noopener noreferrer">☕ Buy me a coffee</a></p>
    {/if}

    {#if !dash.viewer}
      <details class="blok">
        <summary class="h">Instellingen</summary>
        <label class="lbl" for="ou-repo">Repository voor releases (owner/repo of https://github.com/owner/repo; leeg = {d.origin ? 'de origin van de code' : 'niet ingesteld'})</label>
        <input id="ou-repo" bind:value={form.repo} placeholder={d.repo_bron !== 'venster' && d.repo ? d.repo.naam : 'owner/repo'} autocomplete="off" />
        {#if d.repo && d.origin && d.repo.web.includes('github.com') && !d.origin.includes(d.repo.naam)}
          <p class="hint small">Let op: de knop Bijwerken haalt de code altijd van de origin van /opt/homepage ({d.origin}).
            Naar deze repository overschakelen, als root op de container:</p>
          <CopyCmd cmd={`git -C /opt/homepage remote set-url origin ${d.repo.web}`} />
        {/if}
        <label class="lbl" for="ou-docs">Documentatie (https; leeg = de README van de repository)</label>
        <input id="ou-docs" bind:value={form.docs_url} placeholder="https://" autocomplete="off" />
        <label class="lbl" for="ou-koffie">Buy me a coffee (https; leeg = geen link)</label>
        <input id="ou-koffie" bind:value={form.koffie_url} placeholder="https://" autocomplete="off" />
        <label class="lbl" for="ou-cf">Adres van ClusterForge (voor de link in de stappen; leeg = geen link)</label>
        <input id="ou-cf" bind:value={form.cf_url} placeholder="http://" autocomplete="off" />
        <label class="chk"><input type="checkbox" bind:checked={form.voorlopig} /> ook voorlopige versies (rc, beta) tonen</label>
        <div class="row"><button class="btn" disabled={busy || !dirty} onclick={bewaar}>Bewaren</button></div>
      </details>
    {/if}
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">Laden…</p>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
</Modal>

<style>
  .blok { margin: 0 0 14px }
  .h { margin: 0 0 6px; font-size: 14px; color: var(--text-h); display: flex; gap: 8px; align-items: center }
  summary.h { cursor: pointer; display: list-item }
  .ver { margin: 0; display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
  .mono { font-family: var(--mono, monospace) }
  .small { font-size: 12px }
  .cf, .upd { padding: 8px 12px; border-radius: 10px; border: 1px solid var(--line-2); background: var(--fill); margin: 6px 0 10px }
  .cf p, .upd p { margin: 4px 0 0 }
  .upd.fout { border-color: var(--bad, #e5534b) }
  .upd.terug { border-color: var(--warn, #d29922) }
  .upd.klaar { border-color: var(--good, #3fb950) }
  .log { max-height: 220px; overflow: auto; font-size: 11px; white-space: pre-wrap; margin: 6px 0 0 }
  .rel { padding: 8px 0; border-top: 1px solid var(--line) }
  .rel.nieuw .rh b { color: var(--text-h) }
  .rh { display: flex; flex-wrap: wrap; gap: 8px; align-items: center }
  .sp { flex: 1 }
  .md { margin-top: 6px; padding: 8px 12px; border-radius: 10px; background: var(--fill); font-size: 13px; overflow-wrap: anywhere }
  .md :global(h1), .md :global(h2), .md :global(h3) { font-size: 13.5px; margin: 8px 0 4px; color: var(--text-h) }
  .md :global(ul) { margin: 4px 0; padding-left: 20px }
  .md :global(p) { margin: 4px 0 }
  .links { display: flex; gap: 16px; flex-wrap: wrap; align-items: center; font-size: 13px }
  .koffie { opacity: .75; font-size: 12px; margin: 0 0 12px }
  .cf { border-color: var(--warn, #d29922) }
  .stappen { margin: 6px 0 0; padding-left: 20px }
  .stappen li { margin: 3px 0 }
  .row { margin-top: 8px }
  input { width: 100% }
</style>
