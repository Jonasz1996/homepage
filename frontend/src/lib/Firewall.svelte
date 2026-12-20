<script>
  import { onMount } from 'svelte'
  import { api } from './api.js'
  import { dateLocale, t, tHtml } from './i18n.js'

  // net → firewall: welk slot er voor het dashboard staat (Cloudflare Access of Authentik), en welke IP's en poorten
  // het dashboard echt gebruikt, voor een strakke regel tussen de VLAN's in OPNsense.
  let data = $state(null)
  let where = $state(null)
  let error = $state('')
  let copied = $state(false)

  onMount(async () => {
    try { [data, where] = await Promise.all([api('/network/ports'), api('/outside')]) } catch (e) { error = e.message }
  })

  const ACCESS = { 'cloudflare-access': 'Cloudflare Access', authentik: 'Authentik (forward-auth in NPM)' }
  const when = (ts) => new Date(ts).toLocaleString(dateLocale(), { dateStyle: 'short', timeStyle: 'short' })
  const SCOPE = { 'ander netwerk': t('fw.s_router'), 'zelfde netwerk': t('fw.s_zelfde'), internet: 'internet', zelf: t('fw.s_zelf'), onbekend: '?' }
  let last = $derived(where?.seen?.last)
  // Overal zonder login (⚿ → van buitenaf → Aanmelden): dan is er van buitenaf geen loginscherm.
  let bare = $derived(where?.aanmelden?.mode === 'overal')
  let rule = $derived(data ? [
    `Alias homepage (Host(s)):        ${data.own_ip || t('fw.ip_dashboard')}`,
    `Alias homepage_doelen (Host(s)): ${data.opnsense.hosts.join(' ') || '-'}`,
    `Alias homepage_tcp (Port(s)):    ${data.opnsense.tcp.join(' ') || '-'}`,
    ...(data.opnsense.udp.length ? [`Alias homepage_udp (Port(s)):    ${data.opnsense.udp.join(' ')}`] : []),
    '',
    t('fw.regel_op', { net: data.own_net || t('fw.net_dashboard') }),
    `  Pass  TCP  ${t('fw.r_tcp')}`,
    ...(data.opnsense.udp.length ? [`  Pass  UDP  ${t('fw.r_udp')}`] : []),
    ...(data.opnsense.ping ? [`  Pass  ICMP ${t('fw.r_icmp')}`] : []),
    ...(data.internet ? [`  Pass  TCP  ${t('fw.r_inet')}`] : []),
    `  Block any  ${t('fw.r_block')}`,
  ].join('\n') : '')
  async function copy() {
    try { await navigator.clipboard.writeText(rule); copied = true } catch { copied = false }
  }
</script>

{#if error}<p class="err">{error}</p>{/if}

<section class="box" class:good={last?.access} class:bad={last && !last.access}>
  <b>{t('fw.slot')}</b>
  {#if !last}
    <p>{t('fw.geen_bezoek')}</p>
  {:else if last.access}
    <p>✓ {t('fw.stond', { slot: ACCESS[last.access], tijd: when(last.ts), ip: last.ip + (last.country ? ` · ${last.country}` : '') })}</p>
  {:else}
    <p>{t('fw.zonder', { tijd: when(last.ts), ip: last.ip + (last.country ? ` · ${last.country}` : '') })} {bare ? t('fw.zonder_bare') : t('fw.zonder_login')}</p>
  {/if}
  {#if !last?.access}
    <p class="hint">{@html tHtml('fw.zet_slot', { x: bare ? t('fw.niet_bij') : t('fw.niet_zien') })}</p>
  {/if}
</section>

{#if data}
  <h3>{t('fw.gebruikt')}</h3>
  <p class="hint">{@html tHtml('fw.uitleg', { ip: data.own_ip ? ` (${data.own_ip})` : '' })}</p>
  <div class="scroll">
    <table class="tbl">
      <thead><tr><th>{t('fw.doel')}</th><th>{t('devices.poorten')}</th><th>{t('fw.door')}</th></tr></thead>
      <tbody>
        {#each data.rows as r (r.ip)}
          <tr class:dim={r.scope !== 'ander netwerk'}>
            <td class="nw"><b>{r.ip}</b> <span class="sc s-{r.scope.replace(' ', '-')}">{SCOPE[r.scope]}</span>
              {#if r.names.length}<br /><small>{r.names.join(', ')}{r.names_total > r.names.length ? ` +${r.names_total - r.names.length}` : ''}</small>{/if}</td>
            <td class="nw">{r.ports.join(' ')}</td>
            <td><small>{r.used_by.join(', ')}{r.used_total > r.used_by.length ? ` +${r.used_total - r.used_by.length}` : ''}</small></td>
          </tr>
        {:else}
          <tr><td colspan="3" class="m">{t('fw.niets')}</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if data.unresolved.length}
    <p class="hint">{t('fw.niet_dns', { x: data.unresolved.map((u) => `${u.name} (${u.used_by.join(', ')})`).join('; ') })}</p>
  {/if}

  <h3>{t('fw.binnen')}</h3>
  <ul class="in">
    {#each data.inbound as i}<li><b>{i.port}</b> {t('fw.van', { x: i.from })}: {i.why}</li>{/each}
  </ul>

  <h3>{t('fw.voorstel')} <button class="mini" onclick={copy}>{copied ? `✓ ${t('logsetup.gekopieerd')}` : t('fw.kopieer')}</button></h3>
  <pre>{rule}</pre>
  <p class="hint">{t('fw.voorstel_uitleg')}</p>
{/if}

<style>
  .box { padding: 10px 12px; border-radius: 10px; border: 1px solid var(--line); background: var(--fill); margin-bottom: 12px }
  .box.good { border-color: rgba(143, 214, 164, .45) }
  .box.bad { border-color: rgba(230, 181, 107, .55) }
  .box b, h3 { color: var(--text-h); font-weight: 500; font-size: 13px }
  .box p { margin: 4px 0 0; font-size: 12.5px }
  h3 { margin: 16px 0 4px; display: flex; gap: 10px; align-items: center }
  .scroll { overflow-x: auto }
  .tbl { width: 100%; border-collapse: collapse; font-size: 12.5px }
  .tbl th { text-align: left; color: var(--muted); font-weight: 400; font-size: 11.5px; padding: 5px 6px; border-bottom: 1px solid var(--line) }
  .tbl td { padding: 5px 6px; border-bottom: 1px solid rgba(255, 255, 255, .05); vertical-align: top }
  .tbl b { color: var(--text-h); font-weight: 500 }
  .tbl small { color: var(--muted); font-size: 11.5px }
  .tbl tr.dim td { opacity: .65 }
  .nw { white-space: nowrap }
  .m { color: var(--muted) }
  .sc { font-size: 10.5px; padding: 0 5px; border-radius: 5px; border: 1px solid var(--line-2); color: var(--muted) }
  .sc.s-ander-netwerk { color: var(--mid); border-color: rgba(230, 181, 107, .5) }
  .in { margin: 4px 0; padding-left: 18px; font-size: 12.5px }
  pre { background: rgba(0, 0, 0, .35); border: 1px solid var(--line); border-radius: 8px; padding: 10px; font-size: 11.5px;
        overflow-x: auto; color: #d6e6ff; margin: 4px 0 }
</style>
