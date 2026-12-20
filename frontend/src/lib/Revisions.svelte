<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

  let { onclose, ondone } = $props()
  let items = $state([])
  let error = $state('')

  const fmt = (ts) => new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' })

  async function load() {
    items = await api('/revisions')
  }

  async function restore(r) {
    // Ronde 23 nr. 2: wat het terugzetten t.o.v. nu verandert, in de vraag zelf.
    let lines = []
    try { lines = (await api(`/revisions/${r.id}/diff?tegen=nu`)).changes } catch { /* dan zonder lijst */ }
    const text = t('rev.vraag', { naam: r.summary, tijd: fmt(r.created_at) }) + ' ' +
      (lines.length ? t('rev.verandert') : t('rev.niets'))
    if (!(await ask(text, { ok: 'Terugzetten', danger: true, lines }))) return
    try {
      // Zet de oude versie checks stil (gepauzeerd, verwijderd, meldingen uit), dan vraagt dat een recente 2FA.
      await withReauth(() => api(`/revisions/${r.id}/restore`, { method: 'POST' }))
      ondone()
      await load()
    } catch (e) {
      error = e.message
    }
  }

  // Ronde 22 nr. 1: wat een versie veranderde t.o.v. de vorige, pas geladen als je erom vraagt.
  let open = $state({})
  async function toggle(r) {
    if (open[r.id]) { open = { ...open, [r.id]: null }; return }
    try {
      const d = await api(`/revisions/${r.id}/diff`)
      open = { ...open, [r.id]: d.changes.length ? d.changes : [t('rev.geen_verschil')] }
    } catch (e) { error = e.message }
  }

  onMount(load)
</script>

<Modal title="git log --layout" {onclose}>
  <p class="hint">{t('rev.uitleg')}</p>
  <p class="err">{error}</p>
  <div class="list">
    {#each items as r, i (r.id)}
      <div class="item">
        <span class="ts">{fmt(r.created_at)}</span>
        <span class="sum">{r.summary}</span>
        <button class="mini" onclick={() => toggle(r)} aria-expanded={!!open[r.id]}
                title={t('rev.wat_t')}>{open[r.id] ? t('alg.minder') : t('rev.wat')}</button>
        {#if i > 0}<button class="mini" onclick={() => restore(r)}>{t('rev.terugzetten')}</button>{:else}<span class="now">{t('rev.huidig')}</span>{/if}
      </div>
      {#if open[r.id]}
        <ul class="diff" aria-label={t('rev.wijzigingen', { naam: r.summary })}>
          {#each open[r.id] as line, j (j)}<li>{line}</li>{/each}
        </ul>
      {/if}
    {:else}
      <p class="hint">{t('rev.geen')}</p>
    {/each}
  </div>
</Modal>

<style>
  .list { max-height: 56vh; overflow: auto }
  .item {
    display: flex; gap: 10px; align-items: center; padding: 8px 12px; margin-bottom: 6px; border-radius: 8px;
    background: var(--fill); border: 1px solid rgba(255, 255, 255, .06); border-left: 3px solid #666; font-size: 12.5px
  }
  .ts { color: var(--muted); flex: none }
  .sum { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
  .now { color: var(--ok); font-size: 11.5px }
  .diff { margin: -2px 0 8px 14px; padding: 0 0 0 12px; font-size: 12px; color: var(--muted); border-left: 1px solid var(--line) }
  .diff li { margin: 2px 0; list-style: '· ' }
</style>
