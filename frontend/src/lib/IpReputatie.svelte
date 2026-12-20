<script>
  import { untrack } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  // Plugin IP-reputatie (Jonas, 2026-12-08): CrowdSec CTI, AbuseIPDB en GreyNoise over één IP-adres, met het quotum.
  // Open met dash.open('ipreputatie', { ip }) vanuit andere vensters, of typ een IP in Ctrl+K.
  // Backend: backend/app/routers/ipreputatie.py.
  let { ip = '', onclose } = $props()

  let term = $state(untrack(() => ip) || '')
  let d = $state(null)
  let busy = $state(false)
  let error = $state('')
  let cfg = $state(null)
  let open = $state(false)
  let keys = $state({ crowdsec_key: '', abuseipdb_key: '', greynoise_key: '' })
  let msg = $state('')

  async function check() {
    const t = term.trim()
    if (!t) return
    busy = true; error = ''
    try { d = await api(`/ipreputatie?ip=${encodeURIComponent(t)}`) } catch (e) { error = e.message; d = null } finally { busy = false }
  }
  $effect(() => { const v = ip; untrack(() => { if (v) { term = v; check() } }) })

  async function toggleCfg() {
    open = !open
    if (open && !cfg) { try { cfg = await api('/ipreputatie/settings') } catch (e) { error = e.message } }
  }
  const flip = (b) => { cfg.bronnen = cfg.bronnen.includes(b) ? cfg.bronnen.filter((x) => x !== b) : [...cfg.bronnen, b] }
  async function save() {
    msg = ''; error = ''
    const body = { bronnen: cfg.bronnen, crowdsec_quotum: +cfg.crowdsec_quotum, abuseipdb_quotum: +cfg.abuseipdb_quotum }
    for (const [k, v] of Object.entries(keys)) if (v.trim()) body[k] = v.trim()
    try { cfg = await api('/ipreputatie/settings', { method: 'PUT', body }); keys = { crowdsec_key: '', abuseipdb_key: '', greynoise_key: '' }; msg = t('alg.bewaard') } catch (e) { error = e.message }
  }
  async function forget(k) {
    try { cfg = await api('/ipreputatie/settings', { method: 'PUT', body: { bronnen: cfg.bronnen, crowdsec_quotum: +cfg.crowdsec_quotum, abuseipdb_quotum: +cfg.abuseipdb_quotum, [k]: '' } }) } catch (e) { error = e.message }
  }
  const LABEL = { crowdsec_key: t('ipr.k_crowdsec'), abuseipdb_key: t('ipr.k_abuse'), greynoise_key: t('ipr.k_grey') }
  const OORDEEL = { kwaadaardig: 'err', verdacht: 'warn', goed: 'ok', onbekend: 'none' }
  const OORDEEL_T = { kwaadaardig: t('ipr.o_kwaad'), verdacht: t('ipr.o_verdacht'), goed: t('ipr.o_goed'), onbekend: t('runsteps.w_onbekend') }
  const quotum = (q) => q ? (q.quotum ? t('ipr.per', { n: `${q.gebruikt}/${q.quotum}`, per: q.per }) : t('ipr.vandaag', { n: q.gebruikt })) + (q.over != null ? `, ${t('ipr.nog', { n: q.over })}` : '') : ''
  const unsaved = () => Object.values(keys).some((v) => v.trim())
</script>

<Modal title={t('ipr.titel')} {onclose} wide guard={unsaved}>
  <form class="bar" onsubmit={(e) => { e.preventDefault(); check() }}>
    <input bind:value={term} placeholder={t('ipr.ph')} aria-label={t('ipr.ip')} autocomplete="off" />
    <button class="btn" disabled={busy || !term.trim()}>{busy ? t('alg.bezig') : t('ipr.nagaan')}</button>
    <button type="button" class="mini" onclick={toggleCfg} aria-expanded={open} title={t('ipr.bronnen')}>⚙</button>
  </form>

  {#if open && cfg}
    <div class="cfg" role="group" aria-label={t('ipr.bronnen')}>
      {#each cfg.keuzes as k (k.key)}
        <label class="chk"><input type="checkbox" checked={cfg.bronnen.includes(k.key)} onchange={() => flip(k.key)} aria-label={t('ipr.bron', { naam: k.naam })} /> {k.naam}
          <span class="hint small">{quotum(cfg.quotum[k.key])}</span></label>
      {/each}
      {#each Object.keys(LABEL) as k (k)}
        <label class="lbl" for="ipr-{k}">{LABEL[k]} {cfg[k] ? `(${cfg[k]})` : ''}</label>
        <div class="row">
          <input id="ipr-{k}" type="password" bind:value={keys[k]} placeholder={cfg[k] ? t('alg.leeg_ongewijzigd') : t('dreiging.plakken')} autocomplete="new-password" />
          {#if cfg[k]}<button class="mini" onclick={() => forget(k)}>{t('dreiging.wissen')}</button>{/if}
        </div>
      {/each}
      <label class="lbl" for="ipr-csq">{t('ipr.q_crowdsec')}</label>
      <input id="ipr-csq" type="number" min="0" bind:value={cfg.crowdsec_quotum} />
      <label class="lbl" for="ipr-abq">{t('ipr.q_abuse')}</label>
      <input id="ipr-abq" type="number" min="0" bind:value={cfg.abuseipdb_quotum} />
      <p class="hint small">{t('ipr.uitleg')}</p>
      <button class="btn alt" onclick={save}>{t('alg.bewaren')}</button>
    </div>
  {/if}
  {#if msg}<p class="good">{msg}</p>{/if}
  {#if error}<p class="err">{error}</p>{/if}

  {#if d}
    <p class="verdict lv-{OORDEEL[d.oordeel]}"><b>{d.ip}</b>: {OORDEEL_T[d.oordeel] || d.oordeel}</p>
    <div class="cards">
      {#each d.bronnen as b (b.bron)}
        <div class="card lv-{b.data ? OORDEEL[b.data.oordeel] : 'none'}">
          <p class="t"><b>{b.naam}</b>{#if b.verouderd}<span class="tag">{t('alg.verouderd')}</span>{/if}</p>
          {#if b.data}
            <p>{b.data.score}</p>
            {#each b.data.details as x, i (i)}<p class="hint small">{x}</p>{/each}
            <a class="small" href={b.data.link} target="_blank" rel="noopener noreferrer">{t('ipr.meer', { naam: b.naam })}</a>
          {/if}
          {#if b.fout}<p class="err small">{b.fout}</p>{/if}
        </div>
      {/each}
    </div>
    <p class="hint small">{t('ipr.quotum')}: {#each Object.entries(d.quotum) as [k, q], i (k)}{i ? ' · ' : ''}{cfg?.keuzes?.find((x) => x.key === k)?.naam || k} {quotum(q)}{/each}</p>
  {/if}
</Modal>

<style>
  .bar { display: flex; gap: 8px; align-items: center }
  .bar input { flex: 1; min-width: 0 }
  .cfg { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; margin: 10px 0; padding: 10px; border: 1px solid var(--line); border-radius: 9px }
  .cfg .lbl, .cfg .row, .cfg p, .cfg input[type=number] { flex-basis: 100% }
  .verdict { margin: 12px 0 6px; font-size: 15px }
  .verdict.lv-err { color: var(--err) } .verdict.lv-warn { color: var(--mid) } .verdict.lv-ok { color: var(--ok, #8fd6a4) }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 8px }
  .card { border: 1px solid var(--line); border-left: 3px solid var(--line-2); border-radius: 9px; padding: 8px 10px }
  .card.lv-err { border-left-color: var(--err) } .card.lv-warn { border-left-color: var(--mid) } .card.lv-ok { border-left-color: var(--ok, #3c9) }
  .card p { margin: 2px 0 }
  .t { display: flex; gap: 6px; align-items: center }
  .tag { font-size: 11px; padding: 0 6px; border: 1px solid var(--mid); color: var(--mid); border-radius: 5px }
  .small { font-size: 12px }
  .good { color: var(--ok, #8fd6a4) }
</style>
