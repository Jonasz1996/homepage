<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t, tHtml } from './i18n.js'

  // Instellingen → Meldingen (ntfy), plugin ntfy, volgens het centrale meldingsysteem (8/12): alleen de eigen meldingen
  // van de homepage (beveiliging, API-sleutels, tokens), elk als probleem met een vaste ID en een "Opgelost". Diensten
  // die plat liggen meldt ClusterForge. Het dagoverzicht is optioneel. Zet ClusterForge NTFY_URL/NTFY_TOKEN/NTFY_TOPIC,
  // dan staan server, topic en token vast (cfg.bron === 'clusterforge').
  let { onclose } = $props()

  const PRIOS = { 2: t('ntfy.p2'), 3: t('ntfy.p3'), 4: t('ntfy.p4') }
  const NIVEAUS = { err: t('ntfy.n_err'), warn: t('ntfy.n_warn'), info: t('ntfy.n_info') }

  let cfg = $state(null)
  let token = $state('')
  let wisToken = $state(false)
  let busy = $state(false)
  let error = $state('')
  let ok = $state('')

  // Sluiten vraagt alleen iets als er echt iets niet bewaard is.
  const FIELDS = ['aan', 'url', 'topic', 'uur', 'niveau', 'rustig', 'beveiliging', 'link', 'nacht_van', 'nacht_tot', 'min_prio',
    'dagoverzicht']
  const snap = (c) => JSON.stringify(FIELDS.map((k) => (c?.[k] == null ? null : String(c[k]))))
  let saved = ''
  const unsaved = () => !!cfg && (snap(cfg) !== saved || !!token.trim() || wisToken)

  onMount(async () => {
    try { cfg = await api('/ntfy'); saved = snap(cfg) } catch (e) { error = e.message }
  })

  async function run(fn, done = '') {
    busy = true; error = ''; ok = ''
    try {
      await fn()
      ok = done
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  const bewaar = () => run(async () => {
    const { aan, url, topic, uur, niveau, rustig, beveiliging, link, nacht_van, nacht_tot, min_prio, dagoverzicht } = cfg
    const nacht = (v) => (v === '' || v == null ? null : +v)
    const body = { aan, url: url.trim(), topic: topic.trim(), uur: +uur, niveau, rustig, beveiliging, link: link.trim(),
                   nacht_van: nacht(nacht_van), nacht_tot: nacht(nacht_tot), min_prio: +min_prio, dagoverzicht }
    if (token.trim()) body.token = token.trim()
    else if (wisToken) body.token = ''
    // Iets dat meldingen minder ver laat reiken (uitzetten, ander topic, hogere drempel) vraagt een verse 2FA.
    cfg = await withReauth(() => api('/ntfy', { method: 'PUT', body }))
    saved = snap(cfg)
    token = ''; wisToken = false
  }, t('alg.bewaard'))

  const test = () => run(() => api('/ntfy/test', { method: 'POST' }), t('ntfy.test_ok'))
  const voorbeeld = () => run(() => api('/ntfy/voorbeeld', { method: 'POST' }),
    t('ntfy.vb_ok'))

  const when = (iso) => iso ? new Date(iso).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
</script>

<Modal title="ntfy" {onclose} guard={unsaved}>
  <p class="hint">{@html t('ntfy.uitleg')}</p>

  {#if cfg}
    <label class="chk"><input type="checkbox" bind:checked={cfg.aan} /> {t('ntfy.gebruiken')}</label>

    {#if cfg.bron === 'clusterforge'}
      <p class="good small">{@html tHtml('ntfy.via_cf', { url: cfg.url, topic: cfg.topic })}</p>
    {:else}
      <label class="lbl" for="nt-url">server</label>
      <input id="nt-url" type="url" placeholder="http://192.168.40.11" bind:value={cfg.url} />
      <label class="lbl" for="nt-topic">topic</label>
      <input id="nt-topic" placeholder="homepage" bind:value={cfg.topic} autocomplete="off" />
      {#if cfg.oude_server}<p class="err small">{t('ntfy.oud')}</p>{/if}
      <p class="hint small">{t('ntfy.standaard')}</p>
      <label class="lbl" for="nt-token">token {cfg.token ? t('ntfy.ingevuld') : t('hostform.optioneel')}</label>
      <input id="nt-token" type="password" autocomplete="new-password" bind:value={token}
        placeholder={cfg.token ? t('alg.leeg_ongewijzigd') : t('ntfy.token_ph')} />
      {#if cfg.token}<label class="chk small"><input type="checkbox" bind:checked={wisToken} /> {t('ntfy.token_wissen')}</label>{/if}
    {/if}

    <div class="two">
      <div>
        <label class="lbl" for="nt-prio">{t('ntfy.prio')}</label>
        <select id="nt-prio" bind:value={cfg.min_prio}>
          {#each Object.entries(PRIOS) as [k, v]}<option value={+k}>{v}</option>{/each}
        </select>
      </div>
      <div>
        <label class="lbl" for="nt-nv">{t('ntfy.nacht')}</label>
        <span class="nacht">
          <select id="nt-nv" bind:value={cfg.nacht_van} aria-label={t('ntfy.nacht_van')}>
            <option value={null}>{t('alg.geen')}</option>
            {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
          </select>
          {t('ntfy.tot')}
          <select bind:value={cfg.nacht_tot} aria-label={t('ntfy.nacht_tot')}>
            <option value={null}>{t('alg.geen')}</option>
            {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
          </select>
        </span>
      </div>
    </div>
    <p class="hint small">{t('ntfy.prio_uitleg')}</p>
    <label class="chk"><input type="checkbox" bind:checked={cfg.beveiliging} /> {t('ntfy.beveiliging')}</label>
    <label class="chk"><input type="checkbox" bind:checked={cfg.dagoverzicht} /> {t('ntfy.dagoverzicht')}</label>
    {#if cfg.dagoverzicht}
      <div class="two">
        <div>
          <label class="lbl" for="nt-uur">{t('ntfy.om')}</label>
          <select id="nt-uur" bind:value={cfg.uur}>
            {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
          </select>
        </div>
        <div>
          <label class="lbl" for="nt-niv">{t('ntfy.in_overzicht')}</label>
          <select id="nt-niv" bind:value={cfg.niveau}>
            {#each Object.entries(NIVEAUS) as [k, v]}<option value={k}>{v}</option>{/each}
          </select>
        </div>
      </div>
      <label class="chk"><input type="checkbox" bind:checked={cfg.rustig} /> {t('ntfy.rustig')}</label>
    {/if}
    <label class="lbl" for="nt-link">{t('ntfy.link')}</label>
    <input id="nt-link" type="url" placeholder="https://homepage.example.com" bind:value={cfg.link} />
    <p class="hint small">{t('ntfy.link_uitleg')}</p>

    <div class="row">
      <button class="btn" disabled={busy} onclick={bewaar}>{t('alg.bewaren')}</button>
      <button class="btn alt" disabled={busy || !cfg.topic} onclick={test}>{t('ntfy.test')}</button>
      {#if cfg.dagoverzicht}<button class="btn alt" disabled={busy || !cfg.topic} onclick={voorbeeld}>{t('ntfy.vb')}</button>{/if}
    </div>
    {#if busy}<p class="hint">{t('alg.bezig')}<span class="cur"></span></p>{/if}
    {#if ok}<p class="good">{ok}</p>{/if}
    {#if error}<p class="err">{error}</p>{/if}
    <p class="hint small">
      {#if cfg.aan && cfg.volgende}{t('ntfy.volgend', { x: cfg.volgende })}{/if}
      {#if cfg.laatst_ok} {t('ntfy.aangekomen', { tijd: when(cfg.laatst_ok) })}{/if}
      {#if cfg.laatste_fout}<span class="err"> {t('ntfy.laatste_fout', { tijd: when(cfg.laatste_fout_op), x: cfg.laatste_fout })}</span>{/if}
    </p>

    <h3 class="h">{t('ntfy.open')} <span class="hint">({cfg.open?.length || 0})</span></h3>
    <p class="hint small">{t('ntfy.open_uitleg')}</p>
    <ul class="lst">
      {#each cfg.open || [] as p (p.id)}
        <li><code>{p.id}</code> <span class="hint">· {t('devices.sinds', { datum: when(p.sinds) })}{p.keer > 1 ? ` · ${p.keer}×` : ''}</span></li>
      {:else}
        <li class="hint">{t('zbx.geen')}</li>
      {/each}
    </ul>
  {:else if !error}
    <p class="hint">{t('alg.laden')}<span class="cur"></span></p>
  {:else}
    <p class="err">{error}</p>
  {/if}
</Modal>

<style>
  .h { margin: 16px 0 4px; font-size: 14px; color: var(--text-h) }
  .small { font-size: 12px; margin-top: 4px }
  .two { display: flex; gap: 10px; flex-wrap: wrap }
  .two > div { flex: 1; min-width: 140px }
  .two select { width: 100% }
  .good { color: var(--ok, #8fd6a4) }
  .lst { list-style: none; margin: 6px 0 0; padding: 0; max-height: 280px; overflow-y: auto;
         border: 1px solid var(--line-2); border-radius: 8px }
  .lst li { padding: 3px 8px }
  .lst li + li { border-top: 1px solid var(--line-2) }
  .nacht { display: flex; gap: 6px; align-items: center; font-size: 12px }
</style>
