<script>
  import { onMount } from 'svelte'
  import { api, withReauth } from './api.js'
  import { ask, askText } from './dialog.svelte.js'
  import Modal from './Modal.svelte'
  import { dateLocale, t } from './i18n.js'

  // Webhooks: Proxmox, PBS, Uptime Kuma, Home Assistant en andere tools sturen hun meldingen naar het meldingencentrum.
  let { onclose, services = [] } = $props()

  const KINDS = { proxmox: 'Proxmox VE', pbs: 'Proxmox Backup Server', uptimekuma: 'Uptime Kuma',
                  homeassistant: 'Home Assistant', generic: t('hooks.generic') }
  const BODY = '{"title": "{{ title }}", "message": "{{ escape message }}", "severity": "{{ severity }}"}'
  const HELP = {
    proxmox: [
      t('hooks.pve1'),
      t('hooks.method'),
      BODY,
      t('hooks.pve3'),
    ],
    pbs: [
      t('hooks.pbs1'),
      t('hooks.method'),
      BODY,
      t('hooks.pbs3'),
    ],
    uptimekuma: [
      'Settings → Notifications → Setup Notification → type Webhook.',
      t('hooks.kuma2'),
    ],
    homeassistant: [
      'In configuration.yaml:',
      'rest_command:\n  homepage:\n    url: "URL"\n    method: POST\n    content_type: "application/json"\n    payload: \'{"title": "{{ title }}", "message": "{{ message }}", "severity": "{{ severity | default(\'\'info\'\') }}"}\'',
      t('hooks.ha2'),
    ],
    generic: [
      t('hooks.gen1'),
      'curl -X POST URL -H "Content-Type: application/json" -d \'{"title": "Backup failed", "message": "...", "severity": "error"}\'',
    ],
  }

  let items = $state([])
  let error = $state('')
  let form = $state(null)
  let open = $state(null)
  let copied = $state(null)

  async function load() {
    try { items = await api('/webhooks'); error = '' } catch (e) { error = e.message }
  }
  onMount(load)

  const url = (w) => `${location.origin}/api/hooks/${w.token}`
  async function save() {
    try {
      const body = { name: form.name.trim(), kind: form.kind, service_id: form.service_id ? Number(form.service_id) : null,
                     enabled: form.enabled }
      // Een webhook die aan staat uitzetten, een nieuw adres geven of verwijderen legt meldingen stil: dat vraagt je 2FA.
      const w = await withReauth(() => api('/webhooks' + (form.id ? `/${form.id}` : ''), { method: form.id ? 'PATCH' : 'POST', body }))
      form = null
      await load()
      open = w.id
    } catch (e) { error = e.message }
  }
  async function rotate(w) {
    if (!(await ask(t('hooks.nieuw_vraag', { naam: w.name, waar: KINDS[w.kind] }), { ok: t('alg.vernieuwen'), danger: true }))) return
    try { await withReauth(() => api(`/webhooks/${w.id}/rotate`, { method: 'POST' })); await load() } catch (e) { error = e.message }
  }
  async function remove(w) {
    if (!(await ask(t('hooks.verwijderen', { naam: w.name }), { ok: t('alg.verwijderen'), danger: true }))) return
    try { await withReauth(() => api(`/webhooks/${w.id}`, { method: 'DELETE' })); await load() } catch (e) { error = e.message }
  }
  async function test(w) {
    try {
      const r = await fetch(`/api/hooks/${w.token}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: t('hooks.test_titel'), message: t('hooks.test_tekst'), severity: 'info' }) })
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      await load()
    } catch (e) { error = e.message }
  }
  async function copy(text, key) {
    try { await navigator.clipboard.writeText(text); copied = key; setTimeout(() => (copied = null), 1500) }
    catch {
      // Zoals prompt(): de tekst staat meteen geselecteerd zodra het venster het veld focust, klaar om te kopiëren.
      const pick = (e) => {
        if (!(e.target instanceof HTMLInputElement) || e.target.value !== text) return
        e.target.select()
        document.removeEventListener('focusin', pick)
      }
      document.addEventListener('focusin', pick)
      await askText(t('hooks.kopieer'), { value: text, ok: t('ns.s_klaar') })
      document.removeEventListener('focusin', pick)
    }
  }
  const ago = (ts) => (ts ? new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' }) : t('hooks.nooit'))
</script>

<Modal title="curl -X POST /api/hooks" {onclose} wide>
  <p class="hint">{t('hooks.uitleg')}</p>
  {#if error}<p class="err">{error}</p>{/if}
  {#each items as w (w.id)}
    <div class="src" class:off={!w.enabled}>
      <div class="hh">
        <button class="link" onclick={() => (open = open === w.id ? null : w.id)}><b>{w.name}</b></button>
        <small>{KINDS[w.kind]} · {t('hooks.ontvangen', { n: w.count })} · {t('hooks.laatst', { tijd: ago(w.last_at) })}</small>
        <span class="sp"></span>
        <button class="mini" onclick={() => test(w)}>test</button>
        <button class="mini" onclick={() => (form = { ...w, service_id: w.service_id || '' })} aria-label={t('fix.edit')}>✎</button>
        <button class="mini x" onclick={() => remove(w)} aria-label={t('alg.verwijderen')}>✕</button>
      </div>
      {#if open === w.id}
        <div class="url"><code>{url(w)}</code>
          <button class="mini" onclick={() => copy(url(w), w.id)}>{copied === w.id ? `✓ ${t('logsetup.gekopieerd')}` : t('hooks.kopieren')}</button>
          <button class="mini" onclick={() => rotate(w)}>{t('push.nieuw_adres')}</button>
        </div>
        {#each HELP[w.kind] as h, i}
          {#if h.includes('{') || h.includes('\n')}
            <div class="code"><pre>{h.replace('URL', url(w))}</pre><button class="mini" onclick={() => copy(h.replace('URL', url(w)), `${w.id}-${i}`)}>{copied === `${w.id}-${i}` ? '✓' : t('hooks.kopieren')}</button></div>
          {:else}<p class="small">{h}</p>{/if}
        {/each}
      {/if}
    </div>
  {:else}
    {#if !form}<p class="hint">{t('hooks.geen')}</p>{/if}
  {/each}

  {#if form}
    <div class="form">
      <input bind:value={form.name} placeholder={t('hooks.naam_ph')} maxlength="80" />
      <select bind:value={form.kind} aria-label={t('hooks.soort')}>{#each Object.entries(KINDS) as [k, l]}<option value={k}>{l}</option>{/each}</select>
      <select bind:value={form.service_id} aria-label="Service">
        <option value="">{t('hooks.geen_service')}</option>
        {#each services as s}<option value={s.id}>{s.name}</option>{/each}
      </select>
      <label class="chk"><input type="checkbox" bind:checked={form.enabled} /> {t('cfb.aan')}</label>
      <div class="line">
        <button class="mini" disabled={!form.name.trim()} onclick={save}>{t('alg.bewaren_k')}</button>
        <button class="mini" onclick={() => (form = null)}>{t('alg.annuleren_k')}</button>
      </div>
    </div>
  {:else}
    <button class="mini" onclick={() => (form = { id: null, name: '', kind: 'proxmox', service_id: '', enabled: true })}>+ webhook</button>
  {/if}
</Modal>

<style>
  .src { border-top: 1px solid var(--line); padding: 8px 0 }
  .src.off { opacity: .55 }
  .hh { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
  .hh b { color: var(--text-h); font-weight: 500 }
  .hh small { color: var(--muted); font-size: 11.5px }
  .sp { flex: 1 }
  .link { all: unset; cursor: pointer }
  .url { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 6px 0 }
  code { font-size: 11.5px; background: rgba(0, 0, 0, .35); padding: 4px 8px; border-radius: 6px; word-break: break-all; flex: 1; min-width: 200px }
  .code { display: flex; gap: 6px; align-items: flex-start }
  pre { flex: 1; margin: 4px 0; font-size: 11.5px; background: rgba(0, 0, 0, .35); padding: 6px 8px; border-radius: 6px; white-space: pre-wrap; word-break: break-all }
  .small { font-size: 12px; margin: 4px 0; color: var(--text) }
  .form { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; padding: 8px; border: 1px solid var(--line); border-radius: 10px }
  .line { display: flex; gap: 6px }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 12.5px }
  .chk input { width: auto }
</style>
