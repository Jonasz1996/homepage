<script>
  import { onMount, onDestroy } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import { dash } from './dash.svelte.js'
  import { markdown } from './markdown.js'
  import CopyCmd from './CopyCmd.svelte'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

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
  let form = $state({ repo: '', docs_url: '', koffie_url: '', sponsor_url: '', voorlopig: false })
  let timer = null
  let logEl = $state(null)
  let volgen = $state(true)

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
  const bewaar = () => run(() => withReauth(() => api('/over/instellingen', { method: 'PUT', body: form })), t('alg.bewaard'))

  // Tijdens de update herstart de API: dan even geen antwoord, gewoon blijven vragen.
  async function poll() {
    try {
      upd = await api('/over/update'); lost = false
    } catch { lost = true }
    if (!upd || upd.bezig || lost) timer = setTimeout(poll, 2000)
    else await load()
  }
  function follow() { clearTimeout(timer); poll() }

  async function bijwerken(r) {
    const yes = await ask(t('over.vraag', { tag: r.tag }), {
      title: t('over.vraag_titel'), ok: t('over.vraag_ok'),
      lines: [t('over.vraag_1'), t('over.vraag_2'), t('over.vraag_3')],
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
  const when = (iso) => iso ? new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''
  const stap = (s) => { const k = `over.stap.${s}`; const v = t(k); return v === k ? s : v }
  const toestand = (s) => { const k = `over.toestand.${s}`; const v = t(k); return v === k ? s : v }
  const st = $derived(upd?.status || d?.zelfupdate?.status)
  const zu = $derived(d?.zelfupdate)
  const cf = $derived(d?.versie?.beheerd_door === 'clusterforge')
  const docker = $derived(d?.versie?.beheerd_door === 'docker')
  // De stappen voor ClusterForge: de nieuwste nieuwe release (anders de nieuwste), en de branch waar ze van komt.
  const cfRel = $derived(d ? (d.releases.find((r) => r.nieuwer) || d.laatste) : null)
  const cfTag = $derived(cfRel?.tag || '')
  const cfBranch = $derived(cfRel?.branch && !/^[0-9a-f]{40}$/.test(cfRel.branch) ? cfRel.branch : '')
  // Live log: mee naar onder scrollen zolang "volgen" aan staat.
  $effect(() => {
    if (upd?.log?.length && logEl && volgen) logEl.scrollTop = logEl.scrollHeight
  })
  const dirty = $derived(!!d && JSON.stringify(form) !== JSON.stringify(d.instellingen))
</script>

<Modal title={t('over.titel')} wide {onclose} guard={() => dirty}>
  {#if d}
    <section class="blok">
      <h3 class="h">{t('over.versie')}</h3>
      <p class="ver"><b>{d.versie.versie}</b>
        {#if d.versie.commit}<span class="hint small mono">
          {#if d.repo?.web?.includes('github.com')}<a href={`${d.repo.web}/commit/${d.versie.commit}`} target="_blank" rel="noopener noreferrer">{d.versie.commit.slice(0, 7)}</a>{:else}{d.versie.commit.slice(0, 7)}{/if}
        </span>{/if}
        {#if d.versie.kanaal}<span class="tag">{d.versie.kanaal}</span>{/if}
      </p>
      <p class="ver small">{t('over.huidig')}: <b>{d.versie.versie}</b>
        {#if d.laatste}· {t('over.nieuwste_versie')}: <b>{d.laatste.tag}</b>
          {#if d.update_beschikbaar}<span class="tag warn">{t('over.update_klaar')}</span>{:else}<span class="tag">{t('over.up_to_date')}</span>{/if}
        {/if}
      </p>
      <p class="hint small">
        {#if d.versie.gebouwd}{t('over.gebouwd', { datum: when(d.versie.gebouwd) })}{/if}
        {#if d.versie.geinstalleerd}{t('over.geinstalleerd', { datum: when(d.versie.geinstalleerd) })}{/if}
      </p>
    </section>

    <section class="blok">
      <h3 class="h">{t('over.updates')}
        <button class="mini" disabled={busy} onclick={controleren}>{busy ? t('alg.bezig') : t('over.controleren')}</button>
      </h3>
      {#if d.repo}
        <p class="hint small">{t('over.releases_van')} <a href={d.repo.web} target="_blank" rel="noopener noreferrer">{d.repo.naam}</a>
          {#if d.gecontroleerd}· {t('over.gecontroleerd', { datum: when(d.gecontroleerd) })}{/if}</p>
      {/if}
      {#if d.fout}<p class="err small">{t('over.controleren_mislukt', { fout: d.fout })}</p>{/if}

      {#if cf}
        <div class="cf" role="alert">
          <b>{t('over.cf_titel')}</b>
          <p class="small warnc">{t('over.cf_waarschuwing')}</p>
          <p class="small">{t('over.cf_uitleg', { wat: t(cfTag ? 'over.cf_wat_release' : 'over.cf_wat_versie') })}</p>
          <ol class="small stappen">
            <li>{#each t('over.cf_stap1').split('{cf}') as part, i}{#if i}{#if d.instellingen.cf_url}<a href={d.instellingen.cf_url} target="_blank" rel="noopener noreferrer">ClusterForge</a>{:else}ClusterForge{/if}{/if}{part}{/each}
              {#if !d.instellingen.cf_url}<span class="hint">{t('over.cf_stap1_adres')}</span>{/if}</li>
            <li>{@html t('over.cf_stap2')}</li>
            <li>{@html t('over.cf_stap3')}
              {#if cfTag}<CopyCmd cmd={cfTag} />{/if}
              {#if cfBranch}<span class="hint">{t('over.cf_branch', { branch: cfBranch })}</span>{/if}
            </li>
            <li>{@html t('over.cf_stap4')}</li>
            <li>{t('over.cf_stap5', { tag: cfTag || t('over.cf_de_nieuwe') })}
              <CopyCmd cmd="systemctl restart cf-homepage-api cf-homepage-worker" /></li>
          </ol>
        </div>
      {/if}

      {#if docker}
        <div class="cf dk">
          <b>{t('over.docker_titel')}</b>
          <p class="small">{t('over.docker_uitleg')}</p>
          <CopyCmd cmd="docker compose pull && docker compose up -d" />
          <p class="hint small">{t('over.docker_vast', { tag: d.laatste?.tag || 'v1.2.3' })}</p>
        </div>
      {/if}

      {#if st && (upd || st.toestand === 'bezig' || (st.eind && Date.now() - new Date(st.eind) < 86400000))}
        <div class="upd" class:fout={st.toestand === 'mislukt'} class:terug={st.toestand === 'teruggezet'} class:klaar={st.toestand === 'klaar'}>
          <b>{t('over.zelfupdate', { tag: st.tag })}</b>
          {#if st.toestand === 'bezig'}<span class="tag">{stap(st.stap)}…</span>{:else}<span class="tag">{toestand(st.toestand)}</span>{/if}
          {#if lost}<span class="hint small">{t('over.herstart')}</span>{/if}
          {#if st.bericht}<p class="small">{st.bericht}</p>{/if}
          {#if upd?.log?.length && (upd.bezig || st.toestand === 'bezig')}
            <div class="loghead"><span class="small">{t('over.log_live')}</span>
              <label class="chk small"><input type="checkbox" bind:checked={volgen} /> {t('over.log_auto')}</label></div>
            <pre class="log" bind:this={logEl}>{upd.log.join('\n')}</pre>
          {:else if upd?.log?.length}
            <details><summary class="hint small">{t('over.log')}</summary><pre class="log">{upd.log.join('\n')}</pre></details>
          {:else if !upd}
            <button class="mini" onclick={follow}>{t('over.log_tonen')}</button>
          {/if}
        </div>
      {/if}

      {#if !d.releases.length && !d.fout}
        <p class="hint">{t('over.geen_releases')}</p>
      {:else if !d.update_beschikbaar && d.laatste}
        <p class="good">{t('over.nieuwste', { tag: d.laatste.tag })}</p>
      {/if}

      {#each d.releases as r (r.tag)}
        <div class="rel" class:nieuw={r.nieuwer}>
          <div class="rh">
            <b>{r.naam}</b>
            {#if r.naam !== r.tag}<span class="mono small">{r.tag}</span>{/if}
            {#if r.voorlopig}<span class="tag warn">{t('over.voorlopig')}</span>{/if}
            {#if r.nieuwer}<span class="tag">{t('over.nieuw')}</span>{/if}
            <span class="hint small">{when(r.datum)}</span>
            <span class="sp"></span>
            {#if r.url}<a class="small" href={r.url} target="_blank" rel="noopener noreferrer">{t('over.op_github')}</a>{/if}
            {#if r.notes}<button class="mini" onclick={() => (open[r.tag] = !isOpen(r))}>{isOpen(r) ? t('over.notes_verbergen') : t('over.notes')}</button>{/if}
            {#if r.nieuwer !== false && cf}
              <button class="btn" disabled title={t('over.cf_knop.title')}>{t('over.cf_knop')}</button>
            {:else if r.nieuwer !== false && zu?.kan && !dash.viewer}
              <button class="btn" disabled={busy || zu.bezig || upd?.bezig} onclick={() => bijwerken(r)}>{t('over.bijwerken_naar', { tag: r.tag })}</button>
            {/if}
          </div>
          {#if isOpen(r)}
            <div class="md">{@html markdown(r.notes)}</div>
          {/if}
        </div>
      {/each}

      {#if d.update_beschikbaar && !zu?.kan && zu?.reden !== 'clusterforge' && zu?.reden !== 'docker'}
        <p class="hint small">{t('over.kan_niet', { reden: zu?.reden === 'geen_rechten' ? t('over.geen_rechten') : '' })}</p>
        <CopyCmd cmd="KANAAL=stabiel bash /opt/homepage/deploy/bootstrap.sh" />
      {/if}
    </section>

    <section class="blok links">
      {#if d.docs_url}<a href={d.docs_url} target="_blank" rel="noopener noreferrer">{t('over.documentatie')}</a>{/if}
      {#if d.repo}<a href={`${d.repo.web}/releases`} target="_blank" rel="noopener noreferrer">{t('over.alle_releases')}</a>{/if}
      {#if !dash.viewer}<button class="mini" onclick={() => { onclose?.(); dash.open('crashlog') }}>{t('over.crashlog')}</button>{/if}
    </section>
    {#if d.koffie_url || d.sponsor_url}
      <section class="steun">
        <p class="koffie">{t('over.koffie')}</p>
        <div class="row">
          {#if d.sponsor_url}<a class="btn alt" href={d.sponsor_url} target="_blank" rel="noopener noreferrer">💖 Sponsor on GitHub</a>{/if}
          {#if d.koffie_url}<a class="btn alt" href={d.koffie_url} target="_blank" rel="noopener noreferrer">☕ Buy me a coffee</a>{/if}
        </div>
      </section>
    {/if}

    {#if !dash.viewer}
      <details class="blok">
        <summary class="h">{t('over.instellingen')}</summary>
        <label class="lbl" for="ou-repo">{t('over.repo', { leeg: t(d.origin ? 'over.repo_origin' : 'over.repo_geen') })}</label>
        <input id="ou-repo" bind:value={form.repo} placeholder={d.repo_bron !== 'venster' && d.repo ? d.repo.naam : 'owner/repo'} autocomplete="off" />
        {#if d.repo && d.origin && d.repo.web.includes('github.com') && !d.origin.includes(d.repo.naam)}
          <p class="hint small">{t('over.origin_let_op', { origin: d.origin })}</p>
          <CopyCmd cmd={`git -C /opt/homepage remote set-url origin ${d.repo.web}`} />
        {/if}
        <label class="lbl" for="ou-docs">{t('over.docs')}</label>
        <input id="ou-docs" bind:value={form.docs_url} placeholder="https://" autocomplete="off" />
        <label class="lbl" for="ou-koffie">{t('over.koffie_url')}</label>
        <input id="ou-koffie" bind:value={form.koffie_url} placeholder="https://buymeacoffee.com/…" autocomplete="off" />
        <label class="lbl" for="ou-sponsor">{t('over.sponsor_url')}</label>
        <input id="ou-sponsor" bind:value={form.sponsor_url} placeholder="https://github.com/sponsors/…" autocomplete="off" />
        <label class="lbl" for="ou-cf">{t('over.cf_url')}</label>
        <input id="ou-cf" bind:value={form.cf_url} placeholder="http://" autocomplete="off" />
        <label class="chk"><input type="checkbox" bind:checked={form.voorlopig} /> {t('over.voorlopig_tonen')}</label>
        <div class="row"><button class="btn" disabled={busy || !dirty} onclick={bewaar}>{t('alg.bewaren')}</button></div>
      </details>
    {/if}
    {#if ok}<p class="good">{ok}</p>{/if}
  {:else if !error}
    <p class="hint">{t('alg.laden')}</p>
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
  .loghead { display: flex; gap: 12px; align-items: center; margin-top: 6px }
  .loghead .chk { margin: 0 }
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
  .koffie { opacity: .75; font-size: 12px; margin: 0 0 8px }
  .steun { margin: 0 0 12px }
  .steun .btn { text-decoration: none }
  .cf { border-color: var(--warn, #d29922) }
  .cf.dk { border-color: var(--line-2) }
  .stappen { margin: 6px 0 0; padding-left: 20px }
  .stappen li { margin: 3px 0 }
  .row { margin-top: 8px }
  input { width: 100% }
</style>
