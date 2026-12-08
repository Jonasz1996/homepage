<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Instellingen → Meldingen (ntfy), plugin ntfy, volgens het centrale meldingsysteem (8/12): alleen de eigen meldingen
  // van de homepage (beveiliging, API-sleutels, tokens), elk als probleem met een vaste ID en een "Opgelost". Diensten
  // die plat liggen meldt ClusterForge. Het dagoverzicht is optioneel. Zet ClusterForge NTFY_URL/NTFY_TOKEN/NTFY_TOPIC,
  // dan staan server, topic en token vast (cfg.bron === 'clusterforge').
  let { onclose } = $props()

  const PRIOS = { 2: 'vanaf 2 (ook info)', 3: 'vanaf 3 (waarschuwingen)', 4: 'alleen 4 (degraded, dringend)' }
  const NIVEAUS = { err: 'alleen storingen', warn: 'storingen en waarschuwingen', info: 'alles, ook info' }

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
    cfg = await api('/ntfy', { method: 'PUT', body })
    saved = snap(cfg)
    token = ''; wisToken = false
  }, 'Bewaard.')

  const test = () => run(() => api('/ntfy/test', { method: 'POST' }), 'Testmelding verstuurd: kijk in de ntfy-app.')
  const voorbeeld = () => run(() => api('/ntfy/voorbeeld', { method: 'POST' }),
    'Dagoverzicht van de voorbije 24 uur verstuurd (als voorbeeld).')

  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
</script>

<Modal title="ntfy" {onclose} guard={unsaved}>
  <p class="hint">Alleen wat de homepage zelf ziet, in de ntfy-app op je gsm: een nieuwe open poort of CVE, je IP op
    een dreigingslijst, een certificaat van een onbekende uitgever, een API-sleutel die geweigerd wordt of een quotum
    dat bijna op is, een token dat verloopt. Elk probleem heeft een vaste ID en krijgt een "Opgelost". Diensten die plat
    liggen, schijven, back-ups en updates meldt <b>ClusterForge</b> (niets dubbel). Het meldingencentrum en de web push
    blijven.</p>

  {#if cfg}
    <label class="chk"><input type="checkbox" bind:checked={cfg.aan} /> ntfy gebruiken</label>

    {#if cfg.bron === 'clusterforge'}
      <p class="good small">Ingesteld via ClusterForge: {cfg.url}, topic <b>{cfg.topic}</b>, token aanwezig (verborgen).
        Wijzigen doe je in ClusterForge.</p>
    {:else}
      <label class="lbl" for="nt-url">server</label>
      <input id="nt-url" type="url" placeholder="http://192.168.109.10" bind:value={cfg.url} />
      <label class="lbl" for="nt-topic">topic</label>
      <input id="nt-topic" placeholder="homepage" bind:value={cfg.topic} autocomplete="off" />
      {#if cfg.oude_server}<p class="err small">Dit is de oude ntfy-server, die wordt uitgefaseerd. Gebruik
        http://192.168.109.10 met topic homepage (of laat ClusterForge het instellen).</p>{/if}
      <p class="hint small">Standaard de centrale ntfy van het homelab (ClusterForge, cluster Mailrelay). Normaal zet
        ClusterForge server, topic en token zelf; vul ze hier alleen in voor een homepage buiten ClusterForge.</p>
      <label class="lbl" for="nt-token">token {cfg.token ? '(ingevuld)' : '(optioneel)'}</label>
      <input id="nt-token" type="password" autocomplete="new-password" bind:value={token}
        placeholder={cfg.token ? 'leeg laten = ongewijzigd' : 'tk_… of gebruiker:wachtwoord'} />
      {#if cfg.token}<label class="chk small"><input type="checkbox" bind:checked={wisToken} /> token wissen</label>{/if}
    {/if}

    <div class="two">
      <div>
        <label class="lbl" for="nt-prio">naar ntfy (prioriteit)</label>
        <select id="nt-prio" bind:value={cfg.min_prio}>
          {#each Object.entries(PRIOS) as [k, v]}<option value={+k}>{v}</option>{/each}
        </select>
      </div>
      <div>
        <label class="lbl" for="nt-nv">nachtrust (alleen 4 meteen)</label>
        <span class="nacht">
          <select id="nt-nv" bind:value={cfg.nacht_van} aria-label="nachtrust vanaf">
            <option value={null}>geen</option>
            {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
          </select>
          tot
          <select bind:value={cfg.nacht_tot} aria-label="nachtrust tot">
            <option value={null}>geen</option>
            {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
          </select>
        </span>
      </div>
    </div>
    <p class="hint small">Prioriteiten zoals in heel het homelab: 4 = rood (IP op een lijst, sleutel geweigerd,
      onbekende uitgever), 3 = waarschuwing (nieuwe poort of CVE, quotum bijna op), 2 = info en Opgelost, 1 = ruis.
      5 (dienst plat) gebruikt de homepage niet: dat is ClusterForge.</p>
    <label class="chk"><input type="checkbox" bind:checked={cfg.beveiliging} /> ook aanmeldingen en iets dat
      stilgelegd werd</label>
    <label class="chk"><input type="checkbox" bind:checked={cfg.dagoverzicht} /> dagoverzicht van de eigen meldingen
      (prioriteit 2)</label>
    {#if cfg.dagoverzicht}
      <div class="two">
        <div>
          <label class="lbl" for="nt-uur">dagoverzicht om</label>
          <select id="nt-uur" bind:value={cfg.uur}>
            {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
          </select>
        </div>
        <div>
          <label class="lbl" for="nt-niv">in het overzicht</label>
          <select id="nt-niv" bind:value={cfg.niveau}>
            {#each Object.entries(NIVEAUS) as [k, v]}<option value={k}>{v}</option>{/each}
          </select>
        </div>
      </div>
      <label class="chk"><input type="checkbox" bind:checked={cfg.rustig} /> ook op een rustige dag</label>
    {/if}
    <label class="lbl" for="nt-link">link in het bericht (optioneel)</label>
    <input id="nt-link" type="url" placeholder="https://homepage.jbogaert.be" bind:value={cfg.link} />
    <p class="hint small">Leeg: het adres waarop je het dashboard nu opent. Komt hetzelfde probleem terug terwijl het
      open is, dan wordt dat gebundeld (één herinnering per dag, met hoe vaak); erger komt wel meteen.</p>

    <div class="row">
      <button class="btn" disabled={busy} onclick={bewaar}>Bewaren</button>
      <button class="btn alt" disabled={busy || !cfg.topic} onclick={test}>Testmelding sturen</button>
      {#if cfg.dagoverzicht}<button class="btn alt" disabled={busy || !cfg.topic} onclick={voorbeeld}>Dagoverzicht nu (voorbeeld)</button>{/if}
    </div>
    {#if busy}<p class="hint">Bezig…<span class="cur"></span></p>{/if}
    {#if ok}<p class="good">{ok}</p>{/if}
    {#if error}<p class="err">{error}</p>{/if}
    <p class="hint small">
      {#if cfg.aan && cfg.volgende}Volgend dagoverzicht: {cfg.volgende}.{/if}
      {#if cfg.laatst_ok} Laatst aangekomen: {when(cfg.laatst_ok)}.{/if}
      {#if cfg.laatste_fout}<span class="err"> Laatste fout ({when(cfg.laatste_fout_op)}): {cfg.laatste_fout}</span>{/if}
    </p>

    <h3 class="h">Open problemen <span class="hint">({cfg.open?.length || 0})</span></h3>
    <p class="hint small">Via ntfy gemeld en nog zonder Opgelost.</p>
    <ul class="lst">
      {#each cfg.open || [] as p (p.id)}
        <li><code>{p.id}</code> <span class="hint">· sinds {when(p.sinds)}{p.keer > 1 ? ` · ${p.keer}×` : ''}</span></li>
      {:else}
        <li class="hint">Geen open problemen.</li>
      {/each}
    </ul>
  {:else if !error}
    <p class="hint">Laden…<span class="cur"></span></p>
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
