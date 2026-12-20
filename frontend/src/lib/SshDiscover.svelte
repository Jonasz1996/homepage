<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  // Nodes, containers en VM's uit alle Proxmox-tegels: aanvinken en in één keer toevoegen.
  let { onclose, onimported } = $props()

  let data = $state(null)
  let error = $state('')
  let picked = $state({})
  let busy = $state(false)
  let result = $state('')

  onMount(async () => {
    try {
      data = await api('/ssh/discover', { method: 'POST' })
      for (const i of data.items) if (i.host && !i.known) picked[i.source] = true
    } catch (e) { error = e.message }
  })

  let folders = $derived.by(() => {
    const out = {}
    for (const i of data?.items || []) (out[i.folder] ||= []).push(i)
    return Object.entries(out)
  })
  let count = $derived(Object.values(picked).filter(Boolean).length)
  const KIND = { node: 'node', lxc: 'CT', qemu: 'VM' }

  function all(on) {
    for (const i of data.items) if (i.host && !i.known) picked[i.source] = on
  }

  async function run() {
    busy = true
    try {
      const items = data.items.filter((i) => picked[i.source] || i.known)
        .filter((i) => i.host)
        .map(({ source, name, host, folder, kind }) => ({ source, name, host, folder, kind }))
      const r = await withReauth(() => api('/ssh/import', { method: 'POST', body: items }))
      result = `✓ ${t('discover.toegevoegd', { n: r.added })}${r.updated ? `, ${t('discover.bijgewerkt', { n: r.updated })}` : ''}`
      onimported?.()
      setTimeout(onclose, 900)
    } catch (e) { error = e.message } finally { busy = false }
  }
</script>

<Modal title="pvesh get /cluster/resources" {onclose} wide>
  {#if error}<p class="err">{error}</p>{/if}
  {#if !data}
    <p class="hint">{t('discover.bevragen')}</p>
  {:else}
    {#each data.errors as e}<p class="e">{e.service}: {e.error}</p>{/each}
    {#if data.errors.some((e) => e.kind !== 'node')}
      <p class="hint small">{@html t('discover.aanpassen')}</p>
    {/if}
    {#if data.skipped?.length}
      <p class="hint small">{t('discover.overgeslagen', { namen: data.skipped.join(', ') })}</p>
    {/if}
    {#if !data.items.length}
      <p class="hint">{#if data.asked && !data.answered}{t('discover.geen_antwoord')}
        {:else if data.asked}{t('discover.niets', { x: data.errors.length ? t('discover.zie_boven') : '' })}
        {:else}{@html t('discover.geen_proxmox')}{/if}</p>
    {/if}
    <div class="top">
      <button class="mini" onclick={() => all(true)}>{t('cve.alles')}</button>
      <button class="mini" onclick={() => all(false)}>{t('discover.niets_k')}</button>
      <span class="hint">{t('discover.standaard')}</span>
    </div>
    <div class="list">
      {#each folders as [folder, items] (folder)}
        <span class="lbl">{folder}</span>
        {#each items as i (i.source)}
          <label class="it" class:off={!i.host} class:known={i.known}>
            <input type="checkbox" disabled={!i.host || i.known} checked={i.known || !!picked[i.source]}
                   onchange={(e) => (picked[i.source] = e.currentTarget.checked)} />
            <span class="k">{KIND[i.kind]}{i.vmid ? ` ${i.vmid}` : ''}</span>
            <b>{i.name}</b>
            <span class="ip">{i.host || '—'}</span>
            <small>{i.known ? t('discover.al_in_lijst') : i.why || (i.status !== 'running' && i.status !== 'online' ? i.status : '')}</small>
          </label>
        {/each}
      {/each}
    </div>
    <div class="row foot">
      <button class="btn" disabled={busy || (!count && !data.items.some((i) => i.known))} onclick={run}>
        {busy ? t('alg.bezig') : t('cfimport.toevoegen', { n: count })}
      </button>
      <button class="btn alt" onclick={onclose}>{t('alg.annuleren')}</button>
      <span class="g">{result}</span>
    </div>
    <p class="hint small">{@html t('discover.agent')}</p>
  {/if}
</Modal>

<style>
  .top { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px }
  .list { max-height: 55vh; overflow: auto; padding-right: 4px }
  .it { display: grid; grid-template-columns: 18px 64px minmax(120px, 1fr) 130px minmax(0, 1.3fr); gap: 8px; align-items: center;
        padding: 5px 6px; border-radius: 7px; font-size: 12.5px; cursor: pointer }
  .it:hover { background: var(--fill) }
  .it.off, .it.known { opacity: .55; cursor: default }
  .it b { font-weight: 500; color: var(--text-h); overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .k { color: var(--muted); font-size: 11.5px }
  .ip { color: var(--ok) }
  .it small { color: var(--dim); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .foot { margin-top: 12px }
  .g { color: var(--ok); font-size: 12.5px }
  .e { color: var(--err); font-size: 12.5px }
  .small { font-size: 11.5px; margin-top: 10px }
  @media (max-width: 600px) { .it { grid-template-columns: 18px 44px 1fr 110px } .it small { display: none } }
</style>
