<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dash } from './dash.svelte.js'
  import Modal from './Modal.svelte'

  // Instellingen → Widgets (plugin): welke kaartjes de rij bovenaan toont, het agenda-adres (ICS) en de naam van je NAS.
  let { onclose } = $props()
  let cfg = $state(null)
  let off = $state(false)
  let aan = $state([])
  let ics = $state('')
  let nas = $state('')
  let dagen = $state(7)
  let busy = $state(false)
  let error = $state('')
  let msg = $state('')

  function fill(r) {
    cfg = r
    aan = [...r.aan]
    ics = r.ics || ''
    nas = r.nas || ''
    dagen = r.dagen || 7
  }

  onMount(async () => {
    try { fill(await api('/widgetrij/settings')) } catch (e) {
      if (e.status === 404) off = true
      else error = e.message
    }
  })

  function flip(k) {
    aan = aan.includes(k) ? aan.filter((x) => x !== k) : [...aan, k]
  }

  async function save() {
    busy = true; error = ''; msg = ''
    try {
      fill(await api('/widgetrij/settings', { method: 'PUT', body: { aan, ics: ics.trim(), nas: nas.trim(), dagen: Number(dagen) || 7 } }))
      msg = 'Opgeslagen.'
      window.dispatchEvent(new Event('hp:widgets'))
    } catch (e) { error = e.message } finally { busy = false }
  }

  const unsaved = () => !!cfg && (JSON.stringify(aan) !== JSON.stringify(cfg.aan) || ics.trim() !== (cfg.ics || '')
    || nas.trim() !== (cfg.nas || '') || Number(dagen) !== cfg.dagen)
</script>

<Modal title="widgets" {onclose} guard={unsaved}>
  {#if off}
    <p>De plugin Widgets staat uit.</p>
    <button class="btn alt" onclick={() => dash.open('huisstijl')}>Plugins aanzetten…</button>
  {:else if cfg}
    <h3 class="h">Kaartjes</h3>
    <ul class="ks">
      {#each cfg.kinds as k (k.key)}
        <li><label class="chk"><input type="checkbox" checked={aan.includes(k.key)} onchange={() => flip(k.key)} aria-label="Widget {k.title}" /> {k.title}</label></li>
      {/each}
    </ul>
    <label class="lbl" for="wg-ics">agenda (ICS-adres)</label>
    <input id="wg-ics" type="url" placeholder="http://192.168.105.172:5269/ics" bind:value={ics} />
    <label class="lbl" for="wg-dagen">dagen vooruit</label>
    <input id="wg-dagen" type="number" min="1" max="60" bind:value={dagen} />
    <label class="lbl" for="wg-nas">NAS: deel van de naam van de opslag in Proxmox</label>
    <input id="wg-nas" maxlength="40" placeholder="nas" bind:value={nas} />
    <p class="hint small">Het weer komt van de plaats in Weergave; alarmen, back-ups en de NAS van je Zabbix-, Proxmox- en
      PBS-tegels; de taken van de ClusterForge-tegel; Cloud van je API's in de categorie Cloud (API-beheer).</p>
    <div class="row"><button class="btn" disabled={busy} onclick={save}>Opslaan</button></div>
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
  {#if msg}<p class="ok">{msg}</p>{/if}
</Modal>

<style>
  .ks { list-style: none; padding: 0; margin: 0 0 10px; display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 4px }
  input[type=number] { max-width: 90px }
  .row { margin-top: 12px }
</style>
