<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dash } from './dash.svelte.js'
  import { t } from './i18n.js'

  // Plugin Widgets (Jonas, 2026-12-07): een rij kaartjes bovenaan met lopende ClusterForge-taken, open Zabbix-alarmen,
  // back-ups, de schijf van de NAS, het weer en de agenda. De backend is backend/app/routers/widgets.py; staat de
  // plugin uit, dan antwoordt die 404 en blijft de rij weg.
  // Wat nog niet ingesteld is (leeg), toont de rij niet: Instellingen → Widgets zegt wat er ontbreekt.
  let all = $state([])
  let items = $derived(all.filter((w) => !w.leeg))
  let open = $state('')

  async function load() {
    if (dash.viewer) return
    try { all = (await api('/widgetrij')).items || [] } catch { all = [] }
  }

  onMount(() => {
    load()
    const t = setInterval(load, 60_000)
    const again = () => load()
    window.addEventListener('hp:widgets', again)
    return () => { clearInterval(t); window.removeEventListener('hp:widgets', again) }
  })

  const icon = { clusterforge: '⎈', zabbix: '⚑', backups: '⛁', nas: '◫', weer: '☀', agenda: '◷', cloud: '☁', beveiliging: '⛨' }
</script>

{#if items.length}
  <div class="wr" role="region" aria-label="Widgets">
    {#each items as w (w.key)}
      <div class="w lv-{w.level || 'none'}" class:open={open === w.key}>
        <button class="head" onclick={() => (open = open === w.key ? '' : w.key)} aria-expanded={open === w.key}
          disabled={!w.rows?.length && !w.note && !w.error}>
          <span class="ic" aria-hidden="true">{icon[w.key] || '•'}</span><b>{w.title}</b>
          {#if w.weer}<span class="txt">{w.weer.temp != null ? `${Math.round(w.weer.temp)}°` : ''} {w.weer.tekst || ''} {w.text}</span>
          {:else}<span class="txt">{w.text}</span>{/if}
        </button>
        {#if open === w.key}
          <ul>
            {#each w.rows || [] as r, i (i)}<li class="lv-{r.level || 'none'}">{#if r.w}<button class="lnk" onclick={() => dash.open(r.w)}>{r.t}</button>{:else}<span>{r.t}</span>{/if}{#if r.s}<small>{r.s}</small>{/if}</li>{/each}
          </ul>
          {#if w.error || w.note}<p class="note">{w.error || w.note}</p>{/if}
        {/if}
      </div>
    {/each}
    {#if !dash.viewer}<button class="mini gear" onclick={() => dash.open('widgets')} title={t('widgets.kiezen')} aria-label={t('widgets.kiezen')}>⚙</button>{/if}
  </div>
{/if}

<style>
  .wr { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 24px 14px; align-items: flex-start }
  .w { flex: 1 1 200px; max-width: 340px; min-width: 0; border: 1px solid var(--line); border-left: 3px solid var(--line-2);
       border-radius: 9px; background: var(--fill); font-size: 12.5px }
  .w.lv-ok { border-left-color: var(--ok, #3c9) } .w.lv-warn { border-left-color: var(--mid) } .w.lv-err { border-left-color: var(--err) }
  .head { all: unset; box-sizing: border-box; cursor: pointer; display: flex; gap: 7px; align-items: baseline; width: 100%; padding: 6px 10px; min-width: 0 }
  .head:disabled { cursor: default }
  .head:not(:disabled):hover, .head:focus-visible { background: var(--fill-h) }
  .ic { color: var(--muted) }
  b { color: var(--text-h); font-weight: 500; white-space: nowrap }
  .txt { color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0 }
  ul { list-style: none; margin: 0; padding: 0 10px 6px; display: flex; flex-direction: column; gap: 3px }
  li { display: flex; flex-direction: column; border-left: 2px solid var(--line-2); padding-left: 7px }
  li.lv-err { border-left-color: var(--err) } li.lv-warn { border-left-color: var(--mid) }
  li small, .note { color: var(--muted); font-size: 11.5px }
  .note { margin: 0; padding: 0 10px 6px }
  .gear { align-self: center }
  .lnk { all: unset; cursor: pointer; text-align: left } .lnk:hover, .lnk:focus-visible { text-decoration: underline }
  @media (max-width: 560px) { .wr { padding-left: 16px; padding-right: 16px } .w { max-width: none } }
</style>
