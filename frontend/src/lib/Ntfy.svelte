<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import Modal from './Modal.svelte'

  // Instellingen → ntfy: één samenvatting per dag van alle meldingen, en meteen een bericht voor de diensten die je
  // kritiek noemt. Het meldingencentrum en de web push op je gsm blijven gewoon werken.
  let { onclose } = $props()

  const NIVEAUS = { err: 'alleen storingen', warn: 'storingen en waarschuwingen', info: 'alles, ook info' }

  let cfg = $state(null)
  let token = $state('')
  let wisToken = $state(false)
  let busy = $state(false)
  let error = $state('')
  let ok = $state('')
  let zoek = $state('')
  let alleenKritiek = $state(false)

  onMount(async () => {
    try { cfg = await api('/ntfy') } catch (e) { error = e.message }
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
    const { aan, url, topic, uur, niveau, rustig, beveiliging, link, nacht_van, nacht_tot } = cfg
    const nacht = (v) => (v === '' || v == null ? null : +v)
    const body = { aan, url: url.trim(), topic: topic.trim(), uur: +uur, niveau, rustig, beveiliging, link: link.trim(),
                   nacht_van: nacht(nacht_van), nacht_tot: nacht(nacht_tot) }
    if (token.trim()) body.token = token.trim()
    else if (wisToken) body.token = ''
    cfg = await api('/ntfy', { method: 'PUT', body })
    token = ''; wisToken = false
  }, 'Bewaard.')

  const test = () => run(() => api('/ntfy/test', { method: 'POST' }), 'Testbericht verstuurd: kijk in de ntfy-app.')
  const voorbeeld = () => run(() => api('/ntfy/voorbeeld', { method: 'POST' }),
    'Samenvatting van de voorbije 24 uur verstuurd (als voorbeeld).')

  async function kritiek(d) {
    const was = d.kritiek
    d.kritiek = !was
    try {
      await api('/ntfy/kritiek', { method: 'PUT', body: { service_id: d.id, kritiek: d.kritiek } })
    } catch (e) {
      d.kritiek = was
      error = e.message
    }
  }

  let lijst = $derived((cfg?.diensten || []).filter((d) =>
    (!alleenKritiek || d.kritiek) &&
    (!zoek.trim() || `${d.naam} ${d.groep}`.toLowerCase().includes(zoek.trim().toLowerCase()))))
  let aantal = $derived((cfg?.diensten || []).filter((d) => d.kritiek).length)

  const when = (iso) => iso ? new Date(iso).toLocaleString('nl-BE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
</script>

<Modal title="ntfy" {onclose}>
  <p class="hint">Eén bericht per dag met alles wat er gebeurde, in de ntfy-app op je gsm. Voor de diensten die je
    hieronder kritiek noemt, komt een storing (en het herstel) meteen. Het meldingencentrum en de web push blijven.</p>

  {#if cfg}
    <label class="chk"><input type="checkbox" bind:checked={cfg.aan} /> ntfy gebruiken</label>

    <label class="lbl" for="nt-url">server</label>
    <input id="nt-url" type="url" placeholder="http://192.168.105.172:8093" bind:value={cfg.url} />
    <label class="lbl" for="nt-topic">topic</label>
    <input id="nt-topic" placeholder="jonas-alerts" bind:value={cfg.topic} autocomplete="off" />
    <p class="hint small">Standaard je eigen ntfy-server, zoals de rest van het homelab. De container moet die kunnen
      bereiken (firewall). Op een openbare server zoals ntfy.sh leest iedereen die het topic kent mee.</p>
    <label class="lbl" for="nt-token">token {cfg.token ? '(ingevuld)' : '(optioneel)'}</label>
    <input id="nt-token" type="password" autocomplete="new-password" bind:value={token}
      placeholder={cfg.token ? 'leeg laten = ongewijzigd' : 'tk_… of gebruiker:wachtwoord'} />
    {#if cfg.token}<label class="chk small"><input type="checkbox" bind:checked={wisToken} /> token wissen</label>{/if}

    <div class="two">
      <div>
        <label class="lbl" for="nt-uur">samenvatting om</label>
        <select id="nt-uur" bind:value={cfg.uur}>
          {#each Array.from({ length: 24 }, (_, i) => i) as h}<option value={h}>{h}:00</option>{/each}
        </select>
      </div>
      <div>
        <label class="lbl" for="nt-nv">nachtrust (alleen rood meteen)</label>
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
      <div>
        <label class="lbl" for="nt-niv">in de samenvatting</label>
        <select id="nt-niv" bind:value={cfg.niveau}>
          {#each Object.entries(NIVEAUS) as [k, v]}<option value={k}>{v}</option>{/each}
        </select>
      </div>
    </div>
    <label class="chk"><input type="checkbox" bind:checked={cfg.rustig} /> ook een bericht op een rustige dag
      ("alles draait")</label>
    <label class="chk"><input type="checkbox" bind:checked={cfg.beveiliging} /> beveiliging meteen (iets stilgelegd,
      aanmeldingen)</label>
    <label class="lbl" for="nt-link">link in het bericht (optioneel)</label>
    <input id="nt-link" type="url" placeholder="https://homepage.jbogaert.be" bind:value={cfg.link} />

    <div class="row">
      <button class="btn" disabled={busy} onclick={bewaar}>Bewaren</button>
      <button class="btn alt" disabled={busy || !cfg.topic} onclick={test}>Testbericht</button>
      <button class="btn alt" disabled={busy || !cfg.topic} onclick={voorbeeld}>Samenvatting nu (voorbeeld)</button>
    </div>
    {#if busy}<p class="hint">Bezig…<span class="cur"></span></p>{/if}
    {#if ok}<p class="good">{ok}</p>{/if}
    {#if error}<p class="err">{error}</p>{/if}
    <p class="hint small">
      {#if cfg.aan && cfg.volgende}Volgende samenvatting: {cfg.volgende}.{/if}
      {#if cfg.laatst_ok} Laatst aangekomen: {when(cfg.laatst_ok)}.{/if}
      {#if cfg.laatste_fout}<span class="err"> Laatste fout ({when(cfg.laatste_fout_op)}): {cfg.laatste_fout}</span>{/if}
    </p>

    <h3 class="h">Kritieke diensten <span class="hint">({aantal})</span></h3>
    <p class="hint small">Aangevinkt: een storing en het herstel komen meteen op ntfy, de rest wacht op de samenvatting.</p>
    <div class="row">
      <input placeholder="zoeken…" bind:value={zoek} />
      <label class="chk small"><input type="checkbox" bind:checked={alleenKritiek} /> alleen kritiek</label>
    </div>
    <ul class="lst">
      {#each lijst as d (d.id)}
        <li><label class="chk"><input type="checkbox" checked={d.kritiek} onchange={() => kritiek(d)} />
          {d.naam} <span class="hint">· {d.groep}</span></label></li>
      {:else}
        <li class="hint">Geen tegels gevonden.</li>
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
  .row input { flex: 1 }
  .good { color: var(--ok, #8fd6a4) }
  .lst { list-style: none; margin: 6px 0 0; padding: 0; max-height: 280px; overflow-y: auto;
         border: 1px solid var(--line-2); border-radius: 8px }
  .lst li { padding: 3px 8px }
  .lst li + li { border-top: 1px solid var(--line-2) }
  .nacht { display: flex; gap: 6px; align-items: center; font-size: 12px }
</style>
