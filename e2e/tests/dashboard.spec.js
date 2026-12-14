import { test, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { freshCode } from './totp.js'

// Eén doorlopend verhaal op een lege database: account aanmaken met 2FA, uitloggen en weer inloggen,
// een pagina, groep en tegel maken en aanpassen, en elk venster in de titelbalk openen en sluiten.
test.describe.configure({ mode: 'serial' })

const TOKEN = process.env.HOMEPAGE_SETUP_TOKEN || 'e2e-setup-token'
const USER = 'jonas'
const PASS = 'een-lang-wachtwoord-voor-e2e'
let page, secret, usedStep
const errors = []

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
  page.on('pageerror', (e) => errors.push(String(e)))
  // Mislukte verzoeken (401 voor het inloggen, iconen van buiten) zijn geen fout in de interface.
  // Het noodplan staat in een iframe zonder scripts: de tracer van Playwright (trace: retain-on-failure) probeert daar
  // toch een script in te zetten en Chrome meldt dat het geblokkeerd is. Dat komt van het testgereedschap, niet van het
  // dashboard; de noodplantest kijkt zelf na dat het iframe geen scripts bevat.
  const tool = /Blocked script execution in 'about:srcdoc'/
  page.on('console', (m) => m.type() === 'error' && !/Failed to load resource/.test(m.text()) && !tool.test(m.text()) &&
    errors.push(m.text()))
  // confirm() en prompt() werken niet in een WebView (de Android-app): het dashboard gebruikt eigen vensters. Een
  // ingebouwde dialoog van de browser is dus een fout.
  page.on('dialog', (d) => { errors.push(`ingebouwde dialoog: ${d.message()}`); d.dismiss() })
})

// Een venster uit een menu in de titelbalk openen (Infrastructuur, Beheer, Instellingen).
async function menu(name, item) {
  await page.getByRole('button', { name: new RegExp(`^${name}`) }).click()
  await page.getByRole('menuitem', { name: new RegExp(`^${item}`) }).click()
}
// Een vraag van het dashboard zelf (in plaats van confirm()) beantwoorden.
async function bevestig(knop) {
  await page.getByRole('dialog', { name: 'bevestigen' }).getByRole('button', { name: knop }).click()
}

// De vraag om de 2FA-code (ReauthDialog) beantwoorden als ze komt: de vorige bevestiging kan al ouder zijn dan het
// kwartier van een recente 2FA. Wacht tot de vraag of `until` zichtbaar is, zodat ze een late vraag niet mist.
async function confirm2fa(until) {
  const box = page.locator('#ra-code')
  await expect(box.or(until)).toBeVisible({ timeout: 60000 })
  if (!(await box.isVisible())) return
  const { code, at } = await freshCode(secret, usedStep)
  usedStep = at
  await box.fill(code)
  await page.getByRole('button', { name: 'Bevestigen' }).click()
}

test.afterAll(async () => { await page?.close() })

test.afterEach(() => {
  expect(errors.splice(0), 'fouten in de browserconsole').toEqual([])
})

test('eerste account met 2FA', async () => {
  await page.goto('/')
  await page.fill('#t', TOKEN)
  await page.fill('#u', USER)
  await page.fill('#p', PASS)
  await page.fill('#p2', PASS)
  await page.getByRole('button', { name: 'Account aanmaken' }).click()
  secret = (await page.locator('#s').textContent()).trim()
  const { code, at } = await freshCode(secret)
  usedStep = at
  await page.fill('#c', code)
  await page.getByRole('button', { name: 'Activeren' }).click()
  await expect(page.getByRole('heading', { name: 'Nog leeg' })).toBeVisible()
})

test('uitloggen en inloggen met wachtwoord en 2FA-code', async () => {
  await menu('Instellingen', 'Uitloggen')
  await expect(page.locator('#u')).toBeVisible()
  await page.fill('#u', USER)
  // Kan niet inloggen?: een eigen scherm, een code voor de beheerder, voor elke login dezelfde bevestiging.
  await page.getByRole('link', { name: 'Wachtwoord vergeten of kan niet inloggen?' }).click()
  await expect(page.locator('#hl')).toHaveValue(USER)
  await page.fill('#hl', 'bestaat-niet@voorbeeld.be')
  await page.getByRole('button', { name: 'Code aanvragen' }).click()
  await expect(page.locator('#hc')).toHaveText(/^HR(-[A-Z2-9]{4}){4}$/)
  const herstelCode = await page.locator('#hc').textContent()
  await expect(page.locator('.cmd code')).toContainText(`herstel ${herstelCode}`)
  await expect(page.getByText('Je aanvraag is genoteerd')).toBeVisible()
  await page.getByRole('button', { name: 'Naar inloggen' }).click()
  await expect(page.locator('#u')).toBeVisible()
  await page.fill('#u', USER)
  await page.fill('#p', 'fout-wachtwoord-123')
  await page.getByRole('button', { name: 'Inloggen', exact: true }).click()
  await expect(page.locator('#c')).toHaveCount(0)
  await page.fill('#p', PASS)
  await page.getByRole('button', { name: 'Inloggen', exact: true }).click()
  await expect(page.locator('#c')).toBeVisible()
  const { code, at } = await freshCode(secret, usedStep)
  usedStep = at
  await page.fill('#c', code)
  await page.getByRole('button', { name: 'Bevestigen' }).click()
  await expect(page.getByRole('heading', { name: 'Nog leeg' })).toBeVisible()
})

test('bewerkmodus: pagina, groep en tegel', async () => {
  await page.getByRole('button', { name: 'Lege pagina' }).click()
  await page.fill('#nf-name', 'Thuis')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.getByRole('button', { name: 'Thuis' })).toBeVisible()

  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: '+ groep' }).click()
  await page.fill('#nf-name', 'Infra')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.getByText('ls infra/')).toBeVisible()

  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'Router')
  await page.fill('#sf-url', 'http://127.0.0.1:9/')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  const tile = page.locator('.tile', { hasText: 'Router' })
  await expect(tile).toBeVisible()

  await tile.click()
  await page.fill('#sf-name', 'OPNsense')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.locator('.tile', { hasText: 'OPNsense' })).toBeVisible()

  await page.getByRole('button', { name: '✓ klaar' }).click()
  await expect(page.getByRole('button', { name: '+ groep' })).toHaveCount(0)
  await page.reload()
  await expect(page.locator('.tile', { hasText: 'OPNsense' })).toBeVisible()

  await menu('Beheer', 'Dashboard bewerken')
  await page.locator('.tile', { hasText: 'OPNsense' }).click()
  await page.getByRole('button', { name: 'Verwijderen' }).click()
  await bevestig('Verwijderen')
  await expect(page.locator('.tile', { hasText: 'OPNsense' })).toHaveCount(0)
  await page.getByRole('button', { name: '✓ klaar' }).click()
})

// Elk venster uit de menu's in de titelbalk opent en kan weer dicht.
const MENUS = {
  Infrastructuur: ['Gezondheid', 'Capaciteit', 'Netwerk', 'Cronjobs', 'Logs', 'Tijdlijn', 'Noodplan'],
  Beheer: ['Nieuwe service', 'Terminal', 'Updates', 'Gepland onderhoud', 'Configuratiewijzigingen', 'Runbooks', 'Hersteltest', 'Over & updates'],
  Instellingen: ['Beveiliging', 'API-beheer', 'Webhooks', 'Meldingen op je gsm', 'Instellingen-checklist', 'Weergave', 'App installeren', 'Fabrieksreset',
    'Wat is er nieuw'],
}
const closeButtons = () => page.locator('button[aria-label="Sluiten"], button[aria-label$=" sluiten"]:not([aria-label="Sessie sluiten"])')
  .filter({ visible: true })

for (const [name, items] of Object.entries(MENUS)) {
  for (const item of items) {
    test(`${name}: ${item}`, async () => {
      await menu(name, item)
      const close = closeButtons()
      await expect(close.first()).toBeVisible()
      await close.last().click()
      await expect(close).toHaveCount(0)
    })
  }
}

test('titelbalk: Aandacht', async () => {
  await page.locator('button.mini[title^="Aandacht"]').click()
  await expect(closeButtons().first()).toBeVisible()
  await closeButtons().last().click()
  await expect(closeButtons()).toHaveCount(0)
})

test('snel na elkaar: Cronjobs en dan Logs, Logs ligt bovenaan', async () => {
  // Webcheck 13/12: het menu-item Logs bleef op het venster Cronjobs staan.
  // Snel na elkaar: het tweede menu-item gaat al voor Cronjobs klaar is met laden (daarna ligt het venster over de
  // titelbalk; dispatchEvent klikt dan toch, zoals een snelle klik vóór het venster er staat).
  await menu('Infrastructuur', 'Cronjobs')
  await page.getByRole('button', { name: /^Infrastructuur/ }).dispatchEvent('click')
  await page.getByRole('menuitem', { name: /^Logs/ }).dispatchEvent('click')
  const logs = page.getByRole('button', { name: 'Logs sluiten' })
  await expect(logs).toBeVisible()
  await expect.poll(() => page.evaluate(() => {
    const el = document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2)
    return el?.closest('.bw')?.querySelector('[aria-label$=" sluiten"]')?.getAttribute('aria-label')
  })).toBe('Logs sluiten')
  await logs.click()
  await page.getByRole('button', { name: 'Cron sluiten' }).click()
  await expect(closeButtons()).toHaveCount(0)
})

test('terugknop sluit het bovenste venster, niet de pagina', async () => {
  const url = page.url()
  await menu('Infrastructuur', 'Gezondheid')
  await expect(page.getByRole('button', { name: 'Gezondheid sluiten' })).toBeVisible()
  await page.locator('.tabs button', { hasText: 'back-ups' }).click()
  await page.goBack()
  await expect(page.getByRole('button', { name: 'Gezondheid sluiten' })).toBeHidden()
  expect(page.url()).toBe(url)
  // Venster boven venster: terug sluit eerst het bovenste (de standaardlogin boven de terminal).
  await menu('Beheer', 'Terminal')
  await page.getByRole('button', { name: '⚙ standaard' }).click()
  const n = await page.locator('[role=dialog]:visible').count()
  expect(n).toBeGreaterThan(1)
  await page.goBack()
  await expect(page.locator('[role=dialog]:visible')).toHaveCount(n - 1)
  await expect(page.getByRole('button', { name: 'Terminal sluiten' })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('button', { name: 'Terminal sluiten' })).toBeHidden()
  // Zelf sluiten met ✕ laat geen extra stap achter: terug gaat daarna echt terug.
  await menu('Instellingen', 'Webhooks')
  await closeButtons().last().click()
  await expect(closeButtons()).toHaveCount(0)
  expect(await page.evaluate(() => history.state?.hpLaag || false)).toBe(false)
  // Een menu sluit ook met terug.
  await page.getByRole('button', { name: /^Beheer/ }).click()
  await expect(page.getByRole('menu')).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('menu')).toHaveCount(0)
  expect(page.url()).toBe(url)
})

test('een groot venster houdt zijn tab als een ander groot venster opent en sluit', async () => {
  await page.getByRole('searchbox', { name: 'Zoeken' }).fill('cluster: quorum')
  await page.getByRole('searchbox', { name: 'Zoeken' }).press('Enter')
  const health = page.getByRole('dialog', { name: 'Gezondheid' })
  await expect(health.getByRole('tab', { name: /^cluster/ })).toHaveAttribute('aria-selected', 'true')
  await health.getByRole('tab', { name: /^temperatuur/ }).click()
  // Gezondheid bedekt de titelbalk: Logs via Ctrl+K.
  await page.keyboard.press('Control+k')
  await page.keyboard.type('syslog van je machines')
  await page.keyboard.press('Enter')
  await page.getByRole('button', { name: 'Logs sluiten' }).click()
  await expect(health.getByRole('tab', { name: /^temperatuur/ })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: 'Gezondheid sluiten' }).click()
  await expect(closeButtons()).toHaveCount(0)
})

test('Escape sluit alleen het venster dat bovenaan ligt', async () => {
  const zoek = async (q) => {
    await page.keyboard.press('Control+k')
    await page.keyboard.type(q)
    await page.keyboard.press('Enter')
  }
  await menu('Beheer', 'Terminal')
  await page.getByRole('button', { name: '⚙ standaard' }).click()
  const standaard = page.getByRole('dialog', { name: 'ssh --defaults' })
  await expect(standaard).toBeVisible()
  // Gezondheid erboven: Escape laat de standaardlogin eronder staan.
  await zoek('cluster: quorum')
  await expect(page.getByRole('button', { name: 'Gezondheid sluiten' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(standaard).toHaveCount(1)
  // De terminal weer naar voren: nu sluit Escape de standaardlogin wel.
  await zoek('ssh naar je machines')
  await page.keyboard.press('Escape')
  await expect(standaard).toHaveCount(0)
  await page.getByRole('button', { name: 'Terminal sluiten' }).click()
  await page.getByRole('button', { name: 'Gezondheid sluiten' }).click()
  await expect(closeButtons()).toHaveCount(0)
})

test('verbinding weg: balk met opnieuw proberen, daarna weer bijgewerkt', async () => {
  // Het dashboard ververst elke 30 seconden: binnen die tijd komt de balk.
  await page.route('**/api/overzicht**', (r) => r.abort())
  await expect(page.getByRole('alert').filter({ hasText: 'Geen verbinding met de homepage' })).toBeVisible({ timeout: 45000 })
  await page.unroute('**/api/overzicht**')
  await page.getByRole('button', { name: 'opnieuw proberen' }).click()
  await expect(page.getByText('Geen verbinding met de homepage')).toHaveCount(0)
  await expect(page.getByText(/bijgewerkt \d\d:\d\d/)).toBeVisible()
})

test('aandacht: wat nu mis is en de instellingen-checklist', async () => {
  await page.locator('button.mini[title^="Aandacht"]').click()
  const win = page.getByRole('dialog')
  await expect(win.getByRole('tab', { name: /^nu/ })).toBeVisible()
  await win.getByRole('tab', { name: /^instellingen/ }).click()
  await expect(win.locator('.row', { hasText: 'SSH-standaardlogin' })).toBeVisible({ timeout: 20000 })
  await win.getByRole('button', { name: 'Sluiten' }).click()
  await expect(win).toHaveCount(0)
})

test('diagnose: één bestand onder !, zonder wachtwoord', async () => {
  await page.locator('button.mini[title^="Aandacht"]').click()
  const win = page.getByRole('dialog')
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 40000 }),
    win.getByRole('button', { name: 'diagnose ↓' }).click()])
  expect(dl.suggestedFilename()).toMatch(/^homepage-diagnose-\d{8}-\d{4}\.json$/)
  const text = readFileSync(await dl.path(), 'utf8')
  const d = JSON.parse(text)
  expect(d.formaat).toBe(1)
  expect(d.versie).toBeTruthy()
  // Ronde 34 nr. 7: geen enkel deel faalde, en de nodes (met deze node) en Aandacht staan erin.
  expect(Object.entries(d).filter(([, v]) => v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).join() === 'fout')).toEqual([])
  expect(d.nodes.nodes.some((n) => n.deze)).toBe(true)
  expect(Array.isArray(d.aandacht.items)).toBe(true)
  expect(d.aandacht.items.filter((i) => i.key.startsWith('bron-fout:'))).toEqual([])
  expect(text).not.toContain(PASS)
  expect(text).not.toContain(secret)
  // Ook wat de browser zelf bijhield: het verkeerde wachtwoord van daarnet was een mislukt verzoek.
  expect(d.browser.regels.some((r) => r.kind === 'api' && r.method === 'POST' && r.path === '/api/auth/login' &&
    r.status === 401)).toBe(true)
  expect(text).not.toContain('fout-wachtwoord-123')
  expect(d.nieuwe_service.echt.on).toBe(false)
  expect(d.noodplan).toBeTruthy()
  await win.getByRole('button', { name: 'Sluiten' }).click()
  await expect(win).toHaveCount(0)
})

test('proef: wat de nachtelijke updates zouden doen', async () => {
  await menu('Beheer', 'Updates')
  const win = page.getByRole('dialog')
  await win.getByRole('tab', { name: /^'s nachts/ }).click()
  await win.getByRole('button', { name: 'proef van vannacht' }).click()
  await expect(win.getByText('er is niets uitgevoerd')).toBeVisible()
  await expect(win.getByText('Er zou niets gebeuren.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('hw: back-ups en cluster zonder Proxmox-tegel', async () => {
  await menu('Infrastructuur', 'Gezondheid')
  await page.locator('.tabs button', { hasText: 'back-ups' }).click()
  await expect(page.getByText('Nog geen gegevens.')).toBeVisible()
  await page.locator('.tabs button', { hasText: 'cluster' }).click()
  await expect(page.getByText('Nog geen gegevens.')).toBeVisible()
  await page.getByRole('button', { name: 'Gezondheid sluiten' }).click()
})

test('één node \'s nachts uit', async () => {
  await menu('Infrastructuur', 'Capaciteit')
  await page.getByRole('button', { name: 'voorstel berekenen' }).click()
  await expect(page.getByText('Nog geen Proxmox-tegel')).toBeVisible()
  await page.keyboard.press('Escape')
})

test('kuma vervangen: push-check, foute header en pauzeren', async () => {
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'Back-up')
  await page.locator('summary', { hasText: 'Monitoring' }).click()
  await page.selectOption('#sf-ct', 'http')
  await page.locator('summary', { hasText: 'verzoek' }).click()
  await page.fill('#sf-h', 'Authorization: Bearer geheim')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.getByText(/lijkt geheim/)).toBeVisible()
  await page.fill('#sf-h', '')
  await page.selectOption('#sf-ct', 'push')
  await expect(page.locator('#sf-da')).toHaveValue('1')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await page.getByRole('button', { name: '✓ klaar' }).click()

  await page.locator('.tile', { hasText: 'Back-up' }).hover()
  await page.getByRole('button', { name: 'Details van Back-up' }).click()
  await page.getByRole('button', { name: 'push-adres maken' }).click()
  await expect(page.locator('.pm code').first()).toContainText('/api/push/')
  await page.getByRole('button', { name: '⏸ pauzeren' }).click()
  await page.getByRole('dialog', { name: 'bevestigen' }).getByRole('button', { name: 'Pauzeren' }).click()
  await expect(page.getByRole('button', { name: '▶ hervatten' }).first()).toBeVisible()
  await expect(page.getByText('De check staat gepauzeerd')).toBeVisible()
  // Bewerken vanuit het detailvenster laat de pauze staan.
  await page.getByRole('dialog').getByRole('button', { name: '✎ bewerken' }).click()
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.locator('#sf-name')).toHaveCount(0)
  // Na opslaan kom je terug in het detailvenster waar je vandaan kwam.
  await expect(page.getByRole('dialog', { name: 'stat back-up' })).toBeVisible()
  await expect(page.getByText('De check staat gepauzeerd')).toBeVisible()
  await page.getByRole('button', { name: '▶ hervatten' }).first().click()
  await expect(page.getByRole('button', { name: '⏸ pauzeren' })).toBeVisible()
  await page.keyboard.press('Escape')
})

test('check nu testen in het formulier, zonder op te slaan', async () => {
  // Ronde 8 nr. 3. De API van de e2e luistert op 127.0.0.1:8000; poort 1 is dicht.
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'Proef')
  await page.locator('summary', { hasText: 'Monitoring' }).click()
  await page.selectOption('#sf-ct', 'tcp')
  await page.fill('#sf-target', '127.0.0.1:8000')
  await page.getByRole('button', { name: 'nu testen' }).click()
  await expect(page.locator('.proef [role=status]')).toHaveText(/^✓ werkt \(\d+ ms\)/)
  await page.fill('#sf-target', '127.0.0.1:1')
  await page.getByRole('button', { name: 'nu testen' }).click()
  await expect(page.locator('.proef [role=status]')).toHaveText(/^✕ /)
  await page.reload()
  await expect(page.locator('.tile', { hasText: 'Proef' })).toHaveCount(0)
})

test('TCP-check met TLS: opslaan en terugzien', async () => {
  // Ronde 8 nr. 9 (ronde 7 nr. 6 en ronde 8 nr. 2): TLS, de naam op het certificaat en STARTTLS komen terug.
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'Mail')
  await page.locator('summary', { hasText: 'Monitoring' }).click()
  await page.selectOption('#sf-ct', 'tcp')
  await page.fill('#sf-target', '192.0.2.25:587')
  await page.getByRole('checkbox', { name: /^TLS \(LDAPS/ }).check()
  await page.fill('#sf-tlsname', 'mail.example.com')
  await page.selectOption('#sf-starttls', 'smtp')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.locator('#sf-name')).toHaveCount(0)
  // Wat bewaard is, via de API.
  const H = { 'X-Requested-With': 'homepage' }
  const svc = (await (await page.request.get('/api/layout', { headers: H })).json()).pages
    .flatMap((p) => p.groups.flatMap((g) => g.services)).find((x) => x.name === 'Mail')
  expect(svc.check).toMatchObject({ type: 'tcp', target: '192.0.2.25:587', tls: true, tls_name: 'mail.example.com',
    starttls: 'smtp' })
  // Opnieuw openen: alles staat er nog.
  await page.getByRole('button', { name: '✓ klaar' }).click()
  await page.locator('.tile', { hasText: 'Mail' }).hover()
  await page.getByRole('button', { name: 'Details van Mail' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '✎ bewerken' }).click()
  if (!(await page.locator('#sf-tlsname').isVisible())) await page.locator('summary', { hasText: 'Monitoring' }).click()
  await expect(page.getByRole('checkbox', { name: /^TLS \(LDAPS/ })).toBeChecked()
  await expect(page.locator('#sf-tlsname')).toHaveValue('mail.example.com')
  await expect(page.locator('#sf-starttls')).toHaveValue('smtp')
  await page.reload()
  await page.request.delete(`/api/services/${svc.id}`, { headers: H })
  await page.reload()
})

test('checks zoals Kuma: Redis, omgekeerd, melden en webhook terugzien', async () => {
  // Ronde 17 (Jonas): een protocol-check, omgekeerd, hoe melden en een eigen webhook. ntfy per tegel kies je sinds 8/12
  // niet meer (dat loopt via ClusterForge): daarom "alleen hier".
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'Cache')
  await page.locator('summary', { hasText: 'Monitoring' }).click()
  await page.selectOption('#sf-ct', 'redis')
  await expect(page.locator('#sf-target')).toHaveAttribute('placeholder', /6379/)
  // De API van de e2e spreekt HTTP, geen Redis.
  await page.fill('#sf-target', '127.0.0.1:8000')
  await page.getByRole('button', { name: 'nu testen' }).click()
  await expect(page.locator('.proef [role=status]')).toHaveText(/^✕ /)
  await page.getByRole('checkbox', { name: /^omgekeerd/ }).check()
  await page.selectOption('#sf-nm', 'centrum')
  await page.fill('#sf-hook', 'https://hooks.example/abc')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.locator('#sf-name')).toHaveCount(0)
  const H = { 'X-Requested-With': 'homepage' }
  const svc = (await (await page.request.get('/api/layout', { headers: H })).json()).pages
    .flatMap((p) => p.groups.flatMap((g) => g.services)).find((x) => x.name === 'Cache')
  expect(svc.check).toMatchObject({ type: 'redis', target: '127.0.0.1:8000', invert: true, notify: 'centrum',
    webhook: 'https://hooks.example/abc' })
  // Het webhook-adres gaat niet mee in een export.
  expect(await (await page.request.get('/api/export', { headers: H })).text()).not.toContain('hooks.example')
  await page.getByRole('button', { name: '✓ klaar' }).click()
  await page.locator('.tile', { hasText: 'Cache' }).hover()
  await page.getByRole('button', { name: 'Details van Cache' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '✎ bewerken' }).click()
  if (!(await page.locator('#sf-hook').isVisible())) await page.locator('summary', { hasText: 'Monitoring' }).click()
  await expect(page.locator('#sf-ct')).toHaveValue('redis')
  await expect(page.getByRole('checkbox', { name: /^omgekeerd/ })).toBeChecked()
  await expect(page.locator('#sf-nm')).toHaveValue('centrum')
  await expect(page.locator('#sf-hook')).toHaveValue('https://hooks.example/abc')
  await page.reload()
  await page.request.delete(`/api/services/${svc.id}`, { headers: H })
  await page.reload()
})

test('DNS-check met TXT: opslaan en terugzien', async () => {
  // Ronde 10 nr. 9 (ronde 9 nr. 3): het soort record en de verwachte waarde komen terug, en de hint past zich aan.
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'SPF')
  await page.locator('summary', { hasText: 'Monitoring' }).click()
  await page.selectOption('#sf-ct', 'dns')
  await page.fill('#sf-target', 'example.com')
  await page.selectOption('#sf-rec', 'TXT')
  await expect(page.locator('#sf-exp')).toHaveAttribute('placeholder', 'v=spf1')
  await page.fill('#sf-exp', 'v=spf1 include:_spf.example')
  await page.fill('#sf-dns', '192.0.2.53')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.locator('#sf-name')).toHaveCount(0)
  const H = { 'X-Requested-With': 'homepage' }
  const svc = (await (await page.request.get('/api/layout', { headers: H })).json()).pages
    .flatMap((p) => p.groups.flatMap((g) => g.services)).find((x) => x.name === 'SPF')
  expect(svc.check).toMatchObject({ type: 'dns', target: 'example.com', record: 'TXT',
    expect: 'v=spf1 include:_spf.example', dns_server: '192.0.2.53' })
  await page.getByRole('button', { name: '✓ klaar' }).click()
  await page.locator('.tile', { hasText: 'SPF' }).hover()
  await page.getByRole('button', { name: 'Details van SPF' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '✎ bewerken' }).click()
  if (!(await page.locator('#sf-rec').isVisible())) await page.locator('summary', { hasText: 'Monitoring' }).click()
  await expect(page.locator('#sf-rec')).toHaveValue('TXT')
  await expect(page.locator('#sf-exp')).toHaveValue('v=spf1 include:_spf.example')
  await page.reload()
  await page.request.delete(`/api/services/${svc.id}`, { headers: H })
  await page.reload()
})

test('geschiedenis als CSV', async () => {
  // Ronde 11 nr. 10: de link in de details geeft een CSV met een kopregel.
  const H = { 'X-Requested-With': 'homepage' }
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const made = await (await page.request.post('/api/services', { headers: H, data: {
    group_id: group, name: 'Rekenblad', url: 'http://192.0.2.81', check: { type: 'tcp', target: '192.0.2.81:80', interval: 300 } } })).json()
  await page.reload()
  await page.locator('.tile', { hasText: 'Rekenblad' }).first().hover()
  await page.getByRole('button', { name: 'Details van Rekenblad' }).click()
  const link = page.getByRole('dialog').getByRole('link', { name: 'CSV' })
  await expect(link).toHaveAttribute('href', `/api/services/${made.id}/history.csv?range=24h`)
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()])
  expect(download.suggestedFilename()).toBe('Rekenblad-24h.csv')
  const fs = await import('node:fs/promises')
  const text = await fs.readFile(await download.path(), 'utf-8')
  expect(text.split('\r\n')[0]).toBe('tijd,status,ms,http,onderhoud,fout')
  await page.keyboard.press('Escape')
  await page.request.delete(`/api/services/${made.id}`, { headers: H })
  await page.reload()
})

test('een tegel dupliceren', async () => {
  // Ronde 10 nr. 2: zelfde check en instellingen, "(kopie)" achter de naam.
  const H = { 'X-Requested-With': 'homepage' }
  const all = async () => (await (await page.request.get('/api/layout', { headers: H })).json()).pages
    .flatMap((p) => p.groups.flatMap((g) => g.services))
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const made = await (await page.request.post('/api/services', { headers: H, data: {
    group_id: group, name: 'Kopieerbaar', url: 'http://192.0.2.80', check: { type: 'tcp', target: '192.0.2.80:80', interval: 300 } } })).json()
  await page.reload()
  await page.locator('.tile', { hasText: 'Kopieerbaar' }).first().hover()
  await page.getByRole('button', { name: 'Details van Kopieerbaar' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '⧉ dupliceren' }).click()
  await expect(page.locator('.tile', { hasText: 'Kopieerbaar (kopie)' })).toBeVisible()
  const copy = (await all()).find((x) => x.name === 'Kopieerbaar (kopie)')
  expect(copy.check).toMatchObject({ type: 'tcp', target: '192.0.2.80:80', interval: 300 })
  await page.request.delete(`/api/services/${copy.id}`, { headers: H })
  await page.request.delete(`/api/services/${made.id}`, { headers: H })
  await page.reload()
})

test('tags: in het formulier zetten en met #tag vinden', async () => {
  // Ronde 21 nr. 9: tags bewaren, terugzien in de details, en #tag in de zoekbalk zonder de zoek-API.
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
  await page.fill('#sf-name', 'Getagd')
  await page.fill('#sf-url', 'http://192.0.2.90/')
  await page.fill('#sf-tags', 'e2emedia, #kelder')
  await page.getByRole('button', { name: 'Opslaan' }).click()
  await expect(page.locator('#sf-name')).toHaveCount(0)
  const H = { 'X-Requested-With': 'homepage' }
  const svc = (await (await page.request.get('/api/layout', { headers: H })).json()).pages
    .flatMap((p) => p.groups.flatMap((g) => g.services)).find((x) => x.name === 'Getagd')
  expect(svc.tags).toEqual(['e2emedia', 'kelder'])
  await page.getByRole('button', { name: '✓ klaar' }).click()
  const calls = []
  const seen = (req) => { if (req.url().includes('/api/search')) calls.push(req.url()) }
  page.on('request', seen)
  const box = page.getByLabel('Zoeken')
  await box.fill('#e2emed')
  const card = page.locator('.results')
  await expect(card.getByText('Getagd')).toBeVisible()
  await expect(card.getByText('Router')).toHaveCount(0)
  await page.waitForTimeout(400)
  expect(calls).toEqual([])
  page.off('request', seen)
  await box.fill('#e2emedia #nietbestaand')
  await expect(card.getByText('Getagd')).toHaveCount(0)
  await box.fill('')
  await page.locator('.tile', { hasText: 'Getagd' }).hover()
  await page.getByRole('button', { name: 'Details van Getagd' }).click()
  await expect(page.getByRole('dialog').getByText('#e2emedia')).toBeVisible()
  await expect(page.getByRole('dialog').getByText('#kelder')).toBeVisible()
  await page.request.delete(`/api/services/${svc.id}`, { headers: H })
  await page.reload()
})

test('tags: # toont ze, aanklikken in de details, en wat een versie veranderde', async () => {
  // Ronde 22 nr. 1-3.
  const H = { 'X-Requested-With': 'homepage' }
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const a = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Alfa', tags: ['e2ealfa'] } })).json()
  const b = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Beta', tags: ['e2ebeta', 'e2ealfa'] } })).json()
  await page.reload()
  const box = page.getByLabel('Zoeken')
  await box.fill('#e2e')
  const tags = page.getByRole('group', { name: 'tags' })
  await expect(tags.getByRole('button', { name: /#e2ealfa/ })).toContainText('2')
  await tags.getByRole('button', { name: /#e2ebeta/ }).click()
  await expect(box).toHaveValue('#e2ebeta ')
  const card = page.locator('.results')
  await expect(card.getByText('E2E Beta')).toBeVisible()
  await expect(card.getByText('E2E Alfa')).toHaveCount(0)
  await box.fill('')
  await page.locator('.tile', { hasText: 'E2E Alfa' }).hover()
  await page.getByRole('button', { name: 'Details van E2E Alfa' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '#e2ealfa' }).click()
  await expect(box).toHaveValue('#e2ealfa ')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(card.getByText('E2E Beta')).toBeVisible()
  await expect(card.getByText('E2E Alfa')).toBeVisible()
  await box.fill('')
  // Versies: wat de laatste wijziging deed.
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'versies' }).first().click()
  const win = page.getByRole('dialog', { name: 'git log --layout' })
  await win.getByRole('button', { name: 'wat?' }).first().click()
  await expect(win.getByRole('list').first()).toContainText('tegel E2E Beta erbij')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '✓ klaar' }).click()
  await page.request.delete(`/api/services/${a.id}`, { headers: H })
  await page.request.delete(`/api/services/${b.id}`, { headers: H })
  await page.reload()
})

test('onderhoud voor een tag, en wat terugzetten verandert', async () => {
  // Ronde 23 nr. 1, 2 en 7.
  const H = { 'X-Requested-With': 'homepage' }
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const a = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Emby', tags: ['E2E media server'] } })).json()
  await page.reload()
  const box = page.getByLabel('Zoeken')
  await box.fill('#e2e_me')
  await page.getByRole('group', { name: 'tags' }).getByRole('button', { name: /#E2E media server/ }).click()
  await expect(box).toHaveValue('#e2e_media_server ')
  const maint = page.getByRole('group', { name: /onderhoud voor #E2E media server/ })
  await maint.getByRole('button', { name: '1 u' }).click()
  await confirm2fa(maint.getByText('✓ 1 tegels in onderhoud'))
  await expect(maint.getByText('✓ 1 tegels in onderhoud')).toBeVisible()
  expect((await (await page.request.get(`/api/services/${a.id}`, { headers: H })).json()).maintenance_until).toBeTruthy()
  await maint.getByRole('button', { name: 'stoppen' }).click()
  await expect(maint.getByText('✓ onderhoud gestopt voor 1 tegels')).toBeVisible()
  await box.fill('')
  // Terugzetten naar de versie van voor de tegel: de vraag zegt dat hij verdwijnt.
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'versies' }).first().click()
  const win = page.getByRole('dialog', { name: 'git log --layout' })
  await win.getByRole('button', { name: 'Terugzetten' }).first().click()
  const vraag = page.getByRole('dialog', { name: 'bevestigen' })
  await expect(vraag.getByRole('list', { name: 'wat er verandert' })).toContainText('tegel E2E Emby weg uit')
  await vraag.getByRole('button', { name: 'Annuleren' }).click()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '✓ klaar' }).click()
  await page.request.delete(`/api/services/${a.id}`, { headers: H })
  await page.reload()
})

test('tags: -#tag sluit uit, hernoemen en weghalen', async () => {
  // Ronde 24 nr. 1 en 5.
  const H = { 'X-Requested-With': 'homepage' }
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const a = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Rood', tags: ['E2E kleur', 'e2eproef'] } })).json()
  const b = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Blauw', tags: ['E2E kleur'] } })).json()
  await page.reload()
  const box = page.getByLabel('Zoeken')
  const card = page.locator('.results')
  await box.fill('#e2e_kleur -#e2eproef')
  await expect(card.getByText('E2E Blauw')).toBeVisible()
  await expect(card.getByText('E2E Rood')).toHaveCount(0)
  // Met een uitsluiting geen knoppen voor de hele tag.
  await expect(page.getByRole('group', { name: /onderhoud voor #/ })).toHaveCount(0)
  await box.fill('#e2e_kleur')
  const row = page.getByRole('group', { name: /onderhoud voor #E2E kleur/ })
  await row.getByRole('button', { name: 'hernoemen…' }).click()
  const vraag = page.getByRole('dialog', { name: 'read -p' })
  await vraag.getByRole('textbox').fill('E2E verf')
  await vraag.getByRole('button', { name: 'Hernoemen' }).click()
  await expect(box).toHaveValue('#e2e_verf')
  await expect(page.getByRole('status').filter({ hasText: 'heet nu #E2E verf bij 2 tegels' })).toBeVisible()
  expect((await (await page.request.get(`/api/services/${a.id}`, { headers: H })).json()).tags).toEqual(['E2E verf', 'e2eproef'])
  await page.getByRole('group', { name: /onderhoud voor #E2E verf/ }).getByRole('button', { name: 'tag weghalen' }).click()
  await page.getByRole('dialog', { name: 'bevestigen' }).getByRole('button', { name: 'Weghalen' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'weg bij 2 tegels' })).toBeVisible()
  expect((await (await page.request.get(`/api/services/${b.id}`, { headers: H })).json()).tags).toEqual([])
  await box.fill('')
  await page.request.delete(`/api/services/${a.id}`, { headers: H })
  await page.request.delete(`/api/services/${b.id}`, { headers: H })
  await page.reload()
})

test('zoeken: is:-filters en help', async () => {
  // Ronde 25 nr. 1 en 8.
  const H = { 'X-Requested-With': 'homepage' }
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const a = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Kaal', tags: ['e2efilter'] } })).json()
  const b = await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name: 'E2E Bewaakt', tags: ['e2efilter'], check: { type: 'http', target: 'http://127.0.0.1:9/' } } })).json()
  await page.reload()
  const box = page.getByLabel('Zoeken')
  const card = page.locator('.results')
  await box.fill('#e2efilter is:z')
  await page.getByRole('group', { name: 'filters' }).getByRole('button', { name: 'is:zondercheck' }).click()
  await expect(box).toHaveValue('#e2efilter is:zondercheck ')
  await expect(card.getByText('E2E Kaal')).toBeVisible()
  await expect(card.getByText('E2E Bewaakt')).toHaveCount(0)
  // Met een filter erbij geen knoppen voor de hele tag.
  await expect(page.getByRole('group', { name: /onderhoud voor #/ })).toHaveCount(0)
  await box.fill('help')
  const tips = page.getByRole('group', { name: 'zoektips' })
  await expect(tips).toContainText('is:onderhoud')
  await tips.getByRole('button', { name: '#media -#test' }).click()
  await expect(box).toHaveValue('#media -#test ')
  await box.fill('')
  await page.request.delete(`/api/services/${a.id}`, { headers: H })
  await page.request.delete(`/api/services/${b.id}`, { headers: H })
  await page.reload()
})

test('toegankelijkheid: pijltjes in Ctrl+K en naar de inhoud', async () => {
  // Ronde 26 nr. 6 en 8.
  const H = { 'X-Requested-With': 'homepage' }
  const group = (await (await page.request.get('/api/layout', { headers: H })).json()).pages[0].groups[0].id
  const ids = []
  for (const name of ['E2E Pijl Een', 'E2E Pijl Twee']) {
    ids.push((await (await page.request.post('/api/services', { headers: H, data: { group_id: group, name, url: 'http://127.0.0.1:9/', tags: ['e2epijl'] } })).json()).id)
  }
  await page.reload()
  const box = page.getByLabel('Zoeken')
  await box.fill('#e2epijl')
  const card = page.locator('.results')
  await expect(card.getByText('E2E Pijl Twee')).toBeVisible()
  await box.press('ArrowDown')
  const first = await page.evaluate(() => document.activeElement?.closest('.results') !== null)
  expect(first).toBe(true)
  const before = await page.evaluate(() => document.activeElement?.outerHTML)
  await page.keyboard.press('ArrowDown')
  expect(await page.evaluate(() => document.activeElement?.outerHTML)).not.toBe(before)
  await page.keyboard.press('ArrowUp')
  await page.keyboard.press('ArrowUp')
  await expect(box).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Escape')
  await expect(box).toBeFocused()
  await expect(box).toHaveValue('#e2epijl')
  await box.fill('')
  // Naar de inhoud: de eerste Tab op de pagina.
  await page.reload()
  const skip = page.getByRole('link', { name: 'Naar de inhoud' })
  await expect(skip).toHaveCount(1)
  // Het eerste focusbare element van de pagina, en pas zichtbaar met focus.
  const firstFocusable = await page.evaluate(() => document.querySelector('a[href], button, input, select, textarea')?.textContent)
  expect(firstFocusable).toBe('Naar de inhoud')
  await skip.focus()
  expect((await skip.boundingBox()).y).toBeGreaterThanOrEqual(0)
  await page.keyboard.press('Enter')
  await expect(page.locator('#inhoud')).toBeFocused()
  for (const id of ids) await page.request.delete(`/api/services/${id}`, { headers: H })
  await page.reload()
})

test('API-token: maken, lezen met het token, intrekken', async ({ browser }) => {
  // Ronde 27 nr. 1, 2 en 9.
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'API-tokens' }).click()
  await sec.getByLabel('Naam van het token').fill('e2e-script')
  await sec.getByRole('button', { name: 'Token maken' }).click()
  const shown = sec.locator('.cmd code').first()
  await confirm2fa(shown)
  const token = (await shown.textContent()).trim()
  expect(token).toMatch(/^hp_/)
  // Ronde 28 nr. 6: een curl-voorbeeld met het token en het adres van dit dashboard.
  const curl = (await sec.locator('.cmd code').nth(1).textContent()).trim()
  expect(curl).toContain(`Bearer ${token}`)
  expect(curl).toContain('/api/overzicht?delen=status')
  await expect(sec.locator('tr', { hasText: 'e2e-script' })).toBeVisible()
  // Ronde 28 nr. 5: ook de tokens van andere accounts, met de eigenaar.
  await sec.getByLabel('ook de tokens van andere accounts').check()
  await expect(sec.locator('th', { hasText: /^van$/ })).toBeVisible()
  await sec.getByLabel('ook de tokens van andere accounts').uncheck()
  await expect(sec.locator('th', { hasText: /^van$/ })).toHaveCount(0)
  const ctx = await browser.newContext()
  try {
    const ok = await ctx.request.get('/api/layout', { headers: { Authorization: `Bearer ${token}` } })
    expect(ok.status()).toBe(200)
    const nee = await ctx.request.get('/api/apis', { headers: { Authorization: `Bearer ${token}` } })
    expect(nee.status()).toBe(403)
    // Ronde 29 nr. 3: vernieuwen geeft een nieuw geheim; het oude werkt meteen niet meer.
    await sec.locator('tr', { hasText: 'e2e-script' }).getByRole('button', { name: 'vernieuwen' }).click()
    await bevestig('Vernieuwen')
    await expect(shown).not.toHaveText(token)
    const nieuw = (await shown.textContent()).trim()
    expect(nieuw).toMatch(/^hp_/)
    expect((await ctx.request.get('/api/layout', { headers: { Authorization: `Bearer ${token}` } })).status()).toBe(401)
    expect((await ctx.request.get('/api/layout', { headers: { Authorization: `Bearer ${nieuw}` } })).status()).toBe(200)
    await sec.locator('tr', { hasText: 'e2e-script' }).getByRole('button', { name: 'intrekken' }).click()
    await bevestig('Intrekken')
    await expect(sec.locator('tr', { hasText: 'e2e-script' })).toHaveCount(0)
    const weg = await ctx.request.get('/api/layout', { headers: { Authorization: `Bearer ${nieuw}` } })
    expect(weg.status()).toBe(401)
    // Ronde 29 nr. 2: een token beperkt tot één pagina toont die pagina in de lijst.
    await sec.getByLabel('Naam van het token').fill('e2e-gsm')
    const keuze = sec.locator('fieldset.pag input[type=checkbox]').first()
    const pagNaam = (await sec.locator('fieldset.pag label').first().textContent()).trim()
    await keuze.check()
    await sec.getByRole('button', { name: 'Token maken' }).click()
    const gsm = sec.locator('tr', { hasText: 'e2e-gsm' })
    await expect(gsm).toContainText(pagNaam)
    await gsm.getByRole('button', { name: 'intrekken' }).click()
    await bevestig('Intrekken')
    await expect(gsm).toHaveCount(0)
  } finally {
    await ctx.close()
  }
  await sec.getByRole('button', { name: 'Sluiten' }).click()
  await expect(sec).toHaveCount(0)
})

test('Authentik plat: het loginscherm toont meteen je eigen login', async ({ browser }) => {
  // Ronde 28 nr. 1 (SSO-principe): geen doorsturen naar een Authentik dat niet antwoordt.
  const ctx = await browser.newContext()
  const p = await ctx.newPage()
  try {
    await p.route('**/api/auth/oidc', (r) => r.fulfill({ json: { enabled: true, label: 'Authentik', buiten: true,
      voorkeur: false, plat: true, forward: false } }))
    await p.goto('/')
    await expect(p.getByText('Authentik reageert niet')).toBeVisible()
    await expect(p.locator('#u')).toBeVisible()
    await expect(p.locator('#p')).toBeVisible()
    expect(p.url()).not.toContain('/api/auth/oidc/start')
  } finally {
    await ctx.close()
  }
})

test('gsm: knoppen achter het menu', async () => {
  await page.setViewportSize({ width: 390, height: 844 })
  const knop = page.getByRole('button', { name: 'Menu' })
  await expect(knop).toBeVisible()
  await expect(page.getByRole('button', { name: /^Infrastructuur/ })).toBeHidden()
  await knop.click()
  await expect(page.getByRole('menuitem', { name: /^Logs/ })).toBeVisible()
  await expect(page.getByRole('menuitem', { name: /^Uitloggen/ })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
  await page.setViewportSize({ width: 1400, height: 900 })
})

// Check van buitenaf, ingesteld (nagebootst): één tegel die thuis werkt en van buitenaf niet.
const VB_NOW = new Date().toISOString()
const VB_FIXTURE = {
  enabled: true, ready: true, name: 'homepage-buitencheck-1a2b3c4d',
  worker_url: 'https://homepage-buitencheck-1a2b3c4d.jonas.workers.dev', how: 'api', token_set: true,
  token_at: VB_NOW, token_next_at: null, suffixes: ['example.com'],
  api: { id: 3, name: 'Cloudflare', workers_token: true, account: true },
  apis: [{ id: 3, name: 'Cloudflare', workers_token: true, account: true }],
  deployed: { at: VB_NOW, by: 'jonas', version: 1 }, script_version: 1,
  worker: { ok_at: VB_NOW, colo: 'BRU', script: 1, error: null, error_at: null, fail: 0 },
  mass: null, groups: [],
  limits: { per_call: 45, rounds: 5, max: 225, calls_per_day: 1440 },
  tiles: [{ id: 12, name: 'Jellyfin', url: 'https://jellyfin.example.com/', inside: 'up', problem: null,
            vanbuiten: { status: 'down', since: VB_NOW, at: VB_NOW, why: 'de Cloudflare Tunnel is niet verbonden (1033)',
                         note: null, colo: 'BRU', ms: 41, code: 530, quiet: null } }],
}

test('check van buitenaf: uitleg, proef zonder token, en op de gsm', async () => {
  await menu('Infrastructuur', 'Netwerk')
  const win = page.getByRole('dialog')
  await win.getByRole('tab', { name: /check van buitenaf/ }).click()
  await expect(win.getByText('Alle checks lopen nu van binnenuit')).toBeVisible()
  await win.getByRole('button', { name: 'proef' }).click()
  await expect(win.getByText('er is niets uitgevoerd')).toBeVisible()
  await expect(win.getByText(/workers_token/).first()).toBeVisible()
  await expect(win.getByText('Er zou niets gebeuren.')).toBeVisible()
  await win.getByText('script bekijken').click()
  await expect(win.locator('pre')).toContainText('homepage-buitencheck')
  await page.route('**/api/buitencheck', (r) => r.fulfill({ json: VB_FIXTURE }))
  await win.getByRole('tab', { name: 'internet' }).click()
  await win.getByRole('tab', { name: /check van buitenaf/ }).click()
  await expect(win.getByText('thuis ✓ · buiten ✕')).toBeVisible()
  await expect(win.getByText('Worker in orde')).toBeVisible()
  await page.setViewportSize({ width: 393, height: 852 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1400, height: 900 })
  await page.unroute('**/api/buitencheck')
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('check van buitenaf: tegel, bolletje, detail en gsm', async () => {
  const layout = await page.evaluate(() => fetch('/api/layout').then((r) => r.json()))
  const id = layout.pages.flatMap((p) => p.groups).flatMap((g) => g.services).find((s) => s.name === 'Back-up').id
  const down = { status: 'down', since: new Date().toISOString(), at: new Date().toISOString(),
                 why: 'de Cloudflare Tunnel is niet verbonden (1033)', colo: 'BRU', code: 530, quiet: null }
  await page.route('**/api/overzicht**', async (r) => {
    const res = await r.fetch()
    const j = await res.json()
    if (j.delen?.status) j.delen.status[id] = { ...(j.delen.status[id] || {}), status: 'up', fail_count: 0, vanbuiten: down }
    await r.fulfill({ response: res, json: j })
  })
  await page.reload()
  const tile = page.locator('.tile', { hasText: 'Back-up' })
  await expect(tile.getByText('thuis ok · buiten down')).toBeVisible()
  await expect(tile.locator('.vb.down')).toBeVisible()
  await menu('Infrastructuur', 'Netwerk')
  await expect(page.getByRole('tab', { name: /check van buitenaf/ }).locator('.dot.err')).toBeVisible()
  await page.keyboard.press('Escape')
  await tile.hover()
  await page.getByRole('button', { name: 'Details van Back-up' }).click()
  await expect(page.getByText(/Van buitenaf: onbereikbaar sinds/)).toBeVisible()
  await page.keyboard.press('Escape')
  await page.setViewportSize({ width: 393, height: 852 })
  await expect(tile.getByText('thuis ok · buiten down')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1400, height: 900 })
  await page.unroute('**/api/overzicht**')
  await page.reload()
})

// Netwerk › publiek: een rij en een antwoord zoals GET /api/exposure ze geeft (voor page.route).
function pubRow(name, state, level, base = state) {
  const slot = state === 'slot'
  return {
    name, state, level, base, why_key: state, path: 'tunnel',
    why: state === 'bewust' ? 'Bewust zo: publieke mediaserver met eigen login'
      : slot ? 'Login ervoor: Authentik.' : 'Van buitenaf bereikbaar zonder login ervoor.',
    paths: [{ path: 'tunnel', state: base, login: slot ? ['Authentik'] : [] }],
    dns: [{ type: 'CNAME', to: 'tunnel thuis', proxied: true, wildcard: null, zone: 'example.com' }],
    tunnel: { name: 'thuis', service: 'https://192.168.40.245:443', target: 'npm', managed: 'cloudflare' },
    npm: { source: 'NPM', kind: 'proxy', enabled: true, target: 'http://192.168.40.20:8096', cert: true, forced: true,
           hsts: false, access_list: null, config_login: slot ? 'Authentik' : null },
    login: slot ? ['Authentik'] : [], https_forced: true, notes: [], undecided: false, sig: 'abc123def456',
    intended: state === 'bewust' ? { reason: 'publieke mediaserver met eigen login', by: USER, at: new Date().toISOString() } : null,
  }
}
function pubBody(rows) {
  const counts = { err: 0, warn: 0, ok: 0, bewust: 0, rest: 0 }
  for (const r of rows) counts[r.state === 'bewust' ? 'bewust' : r.level in counts ? r.level : 'rest']++
  const now = new Date().toISOString()
  return {
    at: now, checked_at: now, stale: false, every: 3600, configured: { cloudflare: true, npm: true }, errors: [],
    sources: { cloudflare: [], npm: [] },
    rights: { zone_read: true, dns_read: true, tunnel_read: true, tunnel_config: true, access_read: true,
              access_zone: true, zone_settings: true, npm_access_lists: true, npm_redirects: true },
    inbound: { public_ip: '81.82.83.84', ip_known: true, ip_why: null, recent: [],
               origin: { open: false, basis: 'cloudflare', text: 'OPNsense laat alleen Cloudflare door naar NPM.' },
               forwards: null, tunnels: [{ name: 'thuis', status: 'healthy', managed: 'cloudflare', names: rows.length, deleted: false }],
               paths: { tunnel: rows.length, proxied: 0, 'dns-only': 0 } },
    counts, rows,
  }
}

test('netwerk: tab publiek zonder Cloudflare', async () => {
  await menu('Infrastructuur', 'Netwerk')
  const win = page.getByRole('dialog')
  await win.getByRole('tab', { name: /^publiek/ }).click()
  await expect(win.getByText('Nog geen Cloudflare-API')).toBeVisible()
  await expect(win.getByRole('button', { name: 'API-beheer openen' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('netwerk: publiek met 120 namen, bewust open, gsm', async () => {
  const rows = Array.from({ length: 120 }, (_, i) => pubRow(`app${i}.example.com`, 'slot', 'ok'))
  rows[0] = pubRow('jellyfin.example.com', 'open', 'err')
  let base = pubBody(rows), puts = 0
  await page.route('**/api/exposure', (r) => r.fulfill({ json: base }))
  await page.route('**/api/exposure/intended', async (r) => {
    // De eerste keer vraagt de server een verse 2FA-code (zoals na 15 minuten), daarna lukt het.
    if (++puts === 1) return r.fulfill({ status: 403, json: { detail: 'reauth_required' } })
    expect(r.request().postDataJSON()).toEqual({ name: 'jellyfin.example.com', reason: 'publieke mediaserver met eigen login' })
    base = pubBody([pubRow('jellyfin.example.com', 'bewust', 'info', 'open'), ...rows.slice(1)])
    return r.fulfill({ json: base })
  })
  await menu('Infrastructuur', 'Netwerk')
  const win = page.getByRole('dialog')
  await win.getByRole('tab', { name: /^publiek/ }).click()
  await expect(win.getByRole('tab', { name: /^publiek/ })).toContainText('1')
  await win.getByRole('button', { name: /^rood/ }).click()
  await expect(win.locator('.row')).toHaveCount(1)
  await win.getByRole('button', { name: /jellyfin/ }).click()
  await win.getByRole('button', { name: 'bewust open…' }).click()
  await page.getByRole('textbox').last().fill('publieke mediaserver met eigen login')
  await page.getByRole('button', { name: 'Bewaren' }).click()
  const { code, at } = await freshCode(secret, usedStep)
  usedStep = at
  await page.fill('#ra-code', code)
  await page.getByRole('button', { name: 'Bevestigen' }).click()
  await expect(win.getByText('Niets in deze lijst.')).toBeVisible()
  await win.getByRole('button', { name: /^bewust/ }).click()
  await expect(win.getByText('jellyfin.example.com')).toBeVisible()
  await expect(win.locator('.row')).toHaveCount(1)
  expect(puts).toBe(2)
  await win.getByRole('button', { name: /^alles/ }).click()
  await expect(win.locator('.row')).toHaveCount(120)
  await page.setViewportSize({ width: 393, height: 852 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1400, height: 900 })
  await page.unroute('**/api/exposure')
  await page.unroute('**/api/exposure/intended')
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('netwerk: publiek, eerste ronde mislukt', async () => {
  await page.route('**/api/exposure', (r) => r.fulfill({ json: { ...pubBody([]), at: null,
    errors: ['Het Cloudflare-token ziet geen zone example.com: geef Zone → Zone → Read en Zone → DNS → Read, met Zone Resources → example.com.'] } }))
  await menu('Infrastructuur', 'Netwerk')
  const win = page.getByRole('dialog')
  await win.getByRole('tab', { name: /^publiek/ }).click()
  await expect(win.getByText(/ziet geen zone example.com/)).toBeVisible()
  await expect(win.getByText(/Nog niet gelukt/)).toBeVisible()
  await expect(win.getByRole('button', { name: 'nu nagaan' })).toBeVisible()
  await page.unroute('**/api/exposure')
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('aandacht: de checklist vraagt wat publiek is', async () => {
  await page.locator('button.mini[title^="Aandacht"]').click()
  const win = page.getByRole('dialog')
  await win.getByRole('tab', { name: /^instellingen/ }).click()
  const row = win.locator('.row', { hasText: 'Wat is publiek (Cloudflare en NPM)' })
  await expect(row).toBeVisible({ timeout: 20000 })
  await expect(row).toContainText('optioneel')
  await win.getByRole('button', { name: 'Sluiten' }).click()
  await expect(win).toHaveCount(0)
})

test('nieuwe service: proef zegt wat ontbreekt', async () => {
  await menu('Beheer', 'Nieuwe service')
  const win = page.getByRole('dialog', { name: 'service new' })
  await page.fill('#ns-name', 'test')
  await page.fill('#ns-ip', '192.168.40.50')
  await page.fill('#ns-port', '8080')
  await page.check('#ns-lan')
  await win.getByRole('button', { name: 'proef', exact: true }).click()
  await expect(win.getByText('er is niets uitgevoerd')).toBeVisible()
  await expect(win.getByText('Geen NPM-API').first()).toBeVisible()
  await expect(win.getByRole('button', { name: 'uitvoeren' })).toHaveCount(0)
  await page.fill('#ns-port', '8081')
  await expect(win.getByText('Gewijzigd na de proef')).toBeVisible()
  // Ingevulde velden: eerst vragen of je ze weggooit.
  await page.keyboard.press('Escape')
  await page.getByRole('dialog', { name: 'bevestigen' }).getByRole('button', { name: 'Weggooien' }).click()
  await expect(win).toHaveCount(0)
})

test('nieuwe service: opruimen zonder iets te vinden', async () => {
  await menu('Beheer', 'Nieuwe service')
  const win = page.getByRole('dialog', { name: 'service new' })
  await win.getByRole('tab', { name: 'opruimen' }).click()
  await page.fill('#nc-fqdn', 'oud')
  await win.getByRole('button', { name: 'proef', exact: true }).click()
  await expect(win.getByText('Er zou niets gebeuren.')).toBeVisible()
  // Echt uitvoeren staat standaard uit: geen knop om echt op te ruimen, wel hoe je het aanzet.
  await expect(page.locator('#ns-echt')).not.toBeChecked()
  await expect(win.getByRole('button', { name: 'opruimen', exact: true })).toHaveCount(0)
  await expect(win.getByText('Echt uitvoeren staat uit: opruimen kan alleen als proef.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('nieuwe service: echt uitvoeren aan met 2FA, uit zonder', async () => {
  await menu('Beheer', 'Nieuwe service')
  const win = page.getByRole('dialog', { name: 'service new' })
  const box = page.locator('#ns-echt')
  await expect(box).toBeEnabled()
  await expect(box).not.toBeChecked()
  await box.click()
  await bevestig('Aanzetten')
  await confirm2fa(win.getByText('Aan: maken, opruimen en ongedaan maken'))
  await expect(box).toBeChecked()
  await win.getByRole('tab', { name: 'opruimen' }).click()
  await page.fill('#nc-fqdn', 'oud')
  await win.getByRole('button', { name: 'proef', exact: true }).click()
  await expect(win.getByText('Er zou niets gebeuren.')).toBeVisible()
  await expect(win.getByRole('button', { name: 'opruimen', exact: true })).toBeDisabled()
  // Uitzetten vraagt niets.
  await box.click()
  await expect(box).not.toBeChecked()
  await expect(win.getByText('Uit: alleen de proef.')).toBeVisible()
  await expect(page.locator('#ra-code')).toHaveCount(0)
  await expect(win.getByRole('button', { name: 'opruimen', exact: true })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  // Aan en uit staan allebei in het auditlog, met een leesbare naam.
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'auditlog' }).click()
  const rows = sec.locator('tr', { hasText: 'nieuwe service: echt uitvoeren aan/uit' })
  await expect(rows.filter({ hasText: 'on=true' })).toHaveCount(1)
  await expect(rows.filter({ hasText: 'on=false' })).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(sec).toHaveCount(0)
})

test('nieuwe service op de gsm', async () => {
  await page.setViewportSize({ width: 393, height: 852 })
  await page.getByRole('button', { name: 'Menu' }).click()
  await page.getByRole('menuitem', { name: /^Nieuwe service/ }).click()
  await expect(page.locator('#ns-ip')).toBeVisible()
  await expect(page.locator('#ns-port')).toBeVisible()
  // Niets in het venster steekt rechts uit (geen horizontaal scrollen).
  const breed = await page.evaluate(() => Math.max(document.documentElement.scrollWidth,
    ...[...document.querySelectorAll('[role=dialog] *')].map((e) => Math.ceil(e.getBoundingClientRect().right))))
  expect(breed).toBeLessThanOrEqual(393)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'service new' })).toHaveCount(0)
  await page.setViewportSize({ width: 1400, height: 900 })
})

test('tegel: opruimen… alleen voor namen in het domein', async () => {
  // Een Cloudflare DNS-API met alleen de zone: het domein komt uit de database, zonder call naar buiten.
  const r = await page.request.post('/api/apis', { headers: { 'X-Requested-With': 'homepage' },
    data: { name: 'Cloudflare DNS', kind: 'cloudflare', url: 'https://api.cloudflare.com/client/v4', config: { zone: 'example.com' } } })
  expect(r.status()).toBe(201)
  await menu('Beheer', 'Dashboard bewerken')
  for (const [name, url] of [['Test', 'https://test.example.com'], ['PVE', 'https://192.168.40.5:8006']]) {
    await page.getByRole('button', { name: 'Service toevoegen aan Infra' }).click()
    await page.fill('#sf-name', name)
    await page.fill('#sf-url', url)
    await page.getByRole('button', { name: 'Opslaan' }).click()
    await expect(page.locator('.tile', { hasText: name })).toBeVisible()
  }
  await page.getByRole('button', { name: '✓ klaar' }).click()

  await page.locator('.tile', { hasText: 'Test' }).hover()
  await page.getByRole('button', { name: 'Details van Test' }).click()
  await page.getByRole('button', { name: 'opruimen…' }).click()
  const win = page.getByRole('dialog', { name: 'service new' })
  await expect(win.getByRole('tab', { name: 'opruimen' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.locator('#nc-tile option:checked')).toHaveText(/^Test /)
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  // Terug in het detailvenster waar je vandaan kwam.
  await expect(page.getByRole('dialog', { name: 'stat test' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'stat test' })).toHaveCount(0)

  await page.locator('.tile', { hasText: 'PVE' }).hover()
  await page.getByRole('button', { name: 'Details van PVE' }).click()
  await expect(page.getByRole('button', { name: '✎ bewerken' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'opruimen…' })).toHaveCount(0)
  await page.keyboard.press('Escape')
})

test('noodplan: bijwerken, tonen, afdrukken en downloaden', async () => {
  await menu('Infrastructuur', 'Noodplan')
  const win = page.getByRole('dialog', { name: 'less noodplan.html' })
  await expect(win.getByText('Nog geen noodplan.')).toBeVisible()
  await win.getByRole('button', { name: 'nu bijwerken' }).click()
  await confirm2fa(win.locator('iframe[title="Noodplan"]'))
  const paper = page.frameLocator('iframe[title="Noodplan"]')
  await expect(paper.getByRole('heading', { level: 1 })).toHaveText(/Noodplan/, { timeout: 60000 })
  await expect(paper.getByText('homepage-terugzetten').first()).toBeVisible()
  await expect(win.getByText('✓ bijgewerkt')).toBeVisible()
  // Zo hoog als het document (het venster scrolt), en geen scripts of on…-attributen in het iframe.
  const frame = win.locator('iframe[title="Noodplan"]')
  await expect.poll(async () => (await frame.boundingBox()).height).toBeGreaterThan(300)
  expect(await frame.evaluate((f) => [...f.contentDocument.querySelectorAll('*')].filter((el) => el.localName === 'script' ||
    [...el.attributes].some((a) => a.name.startsWith('on'))).length)).toBe(0)
  // Afdrukken: print() van het iframe vervangen vanuit de pagina (het iframe zelf voert geen scripts uit).
  await page.evaluate(() => {
    document.querySelector('iframe[title="Noodplan"]').contentWindow.print = () => { window.__geprint = true }
  })
  await win.getByRole('button', { name: 'afdrukken' }).click()
  expect(await page.evaluate(() => window.__geprint)).toBe(true)
  // De 2FA hierboven is seconden oud: de tekstversie vraagt niets meer.
  const [dl] = await Promise.all([page.waitForEvent('download'), win.getByRole('button', { name: '↓ tekst' }).click()])
  expect(dl.suggestedFilename()).toMatch(/^noodplan-\d{4}-\d{2}-\d{2}\.md$/)
  const text = readFileSync(await dl.path(), 'utf8')
  expect(text).toContain('# Noodplan')
  expect(text).not.toContain(PASS)
  expect(text).not.toContain(secret)
  await win.getByRole('button', { name: 'proef' }).click()
  await expect(win.getByText('er is niets uitgevoerd')).toBeVisible()
  // gsm: hetzelfde venster op 393 px, met het document erin en zonder horizontaal scrollen.
  await page.setViewportSize({ width: 393, height: 852 })
  await expect(win.getByRole('button', { name: 'afdrukken' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(393)
  expect((await page.locator('iframe[title="Noodplan"]').boundingBox()).width).toBeLessThanOrEqual(393)
  await page.setViewportSize({ width: 1400, height: 900 })
  await win.getByRole('button', { name: 'Sluiten' }).click()
  await expect(win).toHaveCount(0)
})

// Een PNG van 2x2 px: genoeg om als achtergrond te dienen.
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFklEQVR4nGNkYGD4z8DAwMDEwMDAAAAQBgEBl4m6ygAAAABJRU5ErkJggg==', 'base64')

test('weergave: eigen achtergrond, met en zonder effecten', async () => {
  await menu('Instellingen', 'Weergave')
  const win = page.getByRole('dialog', { name: 'weergave' })
  await win.locator('input[type=file]').setInputFiles({ name: 'bg.png', mimeType: 'image/png', buffer: PNG })
  await expect(win.getByText(/geüpload/)).toBeVisible()
  const html = page.locator('html')
  await expect(html).toHaveClass(/\bwall\b/)
  await expect(html).not.toHaveClass(/wall-plain/)
  expect(await page.evaluate(() => getComputedStyle(document.getElementById('wall')).display)).toBe('block')
  // Effecten erboven uit: geen scanlijnen en geen punten meer, ook na herladen (de server onthoudt het).
  await win.getByLabel(/gloed, scanlijnen/).uncheck()
  await expect(html).toHaveClass(/wall-plain/)
  await expect.poll(() => page.evaluate(() => fetch('/api/achtergrond', { headers: { 'X-Requested-With': 'homepage' } })
    .then((r) => r.json()).then((r) => r.effecten))).toBe(false)
  await page.reload()
  await expect(page.locator('html')).toHaveClass(/wall-plain/)
  expect(await page.evaluate(() => getComputedStyle(document.body, '::after').display)).toBe('none')
  expect(await page.evaluate(() => getComputedStyle(document.getElementById('bg')).display)).toBe('none')
})

test('weergave: thema uit cssthema', async () => {
  // De container haalt het thema op (backend/tests/test_thema.py); hier alleen wat de browser ermee doet.
  const NORD = { '--alg-tekst': '#e4e9ef', '--alg-glas': 'rgba(59, 66, 82, 0.8)', '--alg-accent': '136, 192, 208',
    '--alg-achtergrond-kleur': '#2e3440', '--alg-ok': '#aec699', '--alg-radius-groot': '12px' }
  let cfg = { aan: false, adres: '', tokens: {}, opgehaald: null, fout: null }
  await page.route('**/api/thema', (route) => {
    if (route.request().method() === 'PUT') {
      const b = route.request().postDataJSON()
      cfg = b.aan ? { aan: true, adres: b.adres, tokens: NORD, opgehaald: new Date().toISOString(), fout: null }
        : { ...cfg, aan: false, adres: b.adres }
    }
    return route.fulfill({ json: cfg })
  })
  const css = (v) => page.evaluate((v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim(), v)
  const before = await css('--text')
  await menu('Instellingen', 'Weergave')
  const win = page.getByRole('dialog', { name: 'weergave' })
  await win.getByLabel('adres van het thema').fill('https://css.example.org/host/x.css')
  await win.getByRole('button', { name: 'Nord' }).click()
  await expect(win.getByLabel('adres van het thema')).toHaveValue('https://css.example.org/alg-var-nord.css')
  await win.getByRole('button', { name: 'Aanzetten' }).click()
  await expect(win.getByText(/Aan: 6 tokens/)).toBeVisible()
  expect(await css('--text')).toBe('#e4e9ef')
  expect(await page.evaluate(() => getComputedStyle(document.body).color)).toBe('rgb(228, 233, 239)')
  expect(await page.evaluate(() => getComputedStyle(document.querySelector('.card')).borderRadius)).toBe('12px')
  // Tokens die het thema niet heeft, houden de standaard; de eigen achtergrond blijft zoals ze was.
  expect(await css('--line')).toBe('rgba(255, 255, 255, .08)')
  // Na herladen meteen terug (dit toestel onthoudt het), en uit = de eigen stijl.
  await page.reload()
  expect(await css('--text')).toBe('#e4e9ef')
  await menu('Instellingen', 'Weergave')
  await page.getByRole('dialog', { name: 'weergave' }).getByRole('button', { name: 'Uit (eigen stijl)' }).click()
  await expect.poll(() => css('--text')).toBe(before)
  await page.unroute('**/api/thema')
  await page.getByRole('dialog', { name: 'weergave' }).getByRole('button', { name: 'Sluiten' }).click()
})

test('alleen-lezen account: aanmaken, eerste login, alleen de tegels', async ({ browser }) => {
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'gebruikers' }).click()
  await page.fill('#us-name', 'gast')
  await sec.getByRole('button', { name: 'Alleen-lezen account maken' }).click()
  await confirm2fa(sec.locator('.made code'))
  const tijdelijk = (await sec.locator('.made code').textContent()).trim()
  expect(tijdelijk).toMatch(/^([a-z2-9]{4}-){3}[a-z2-9]{4}$/)
  await expect(sec.getByText('wacht op eerste login')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(sec).toHaveCount(0)

  const ctx = await browser.newContext()
  const gast = await ctx.newPage()
  try {
    await gast.goto('/')
    await gast.fill('#u', 'gast')
    await gast.fill('#p', tijdelijk)
    await gast.getByRole('button', { name: 'Inloggen', exact: true }).click()
    await gast.fill('#np', 'gast-eigen-wachtwoord')
    await gast.fill('#np2', 'gast-eigen-wachtwoord')
    await gast.getByRole('button', { name: 'Opslaan en verder' }).click()
    const gs = (await gast.locator('#s').textContent()).trim()
    await gast.fill('#c', (await freshCode(gs)).code)
    await gast.getByRole('button', { name: 'Activeren' }).click()
    await expect(gast.getByText('alleen lezen')).toBeVisible()
    await expect(gast.locator('.tile').first()).toBeVisible()
    // Geen menu's, Aandacht, zoekbalk of details van een tegel.
    await expect(gast.getByRole('button', { name: /^Infrastructuur/ })).toHaveCount(0)
    await expect(gast.getByRole('button', { name: /Aandacht/ })).toHaveCount(0)
    await expect(gast.getByRole('searchbox', { name: 'Zoeken' })).toHaveCount(0)
    await expect(gast.getByRole('button', { name: /^Details van/ })).toHaveCount(0)
    expect((await gast.request.get('/api/apis')).status()).toBe(403)
    await gast.getByRole('button', { name: 'uitloggen' }).click()
    await expect(gast.locator('#u')).toBeVisible()
  } finally {
    await ctx.close()
  }
  // Ronde 7 nr. 3: de pagina's van een kijker kiezen, en terug naar alle.
  await menu('Instellingen', 'Beveiliging')
  await sec.getByRole('tab', { name: 'gebruikers' }).click()
  const rij = sec.locator('.sess', { hasText: 'gast' })
  await expect(rij).toContainText("pagina's: alle")
  await rij.getByRole('button', { name: "pagina's" }).click()
  const keuze = sec.getByRole('group', { name: "Pagina's voor gast" })
  const eerste = keuze.locator('label').first()
  const naam = (await eerste.textContent()).trim()
  await eerste.locator('input').check()
  await keuze.getByRole('button', { name: 'opslaan' }).click()
  await confirm2fa(rij.getByText(`pagina's: ${naam}`))
  await expect(rij).toContainText(`pagina's: ${naam}`)
  await rij.getByRole('button', { name: "pagina's" }).click()
  await keuze.locator('label').first().locator('input').uncheck()
  await keuze.getByRole('button', { name: 'opslaan' }).click()
  await expect(rij).toContainText("pagina's: alle")
  await page.reload()
})

test('runbook: maken, proef zonder bevestigde hostsleutel', async () => {
  const r = await page.request.post('/api/ssh/hosts', { headers: { 'X-Requested-With': 'homepage' },
    data: { name: 'pve-test', host: '192.168.40.99', port: 22, username: 'root' } })
  expect(r.status()).toBe(201)
  await menu('Beheer', 'Runbooks')
  const win = page.getByRole('dialog', { name: 'runbook' })
  await win.getByRole('button', { name: '+ runbook' }).click()
  await page.fill('#rb-name', 'Alles afsluiten')
  await win.getByLabel('Commando van stap 1').fill('shutdown -h now')
  await win.getByRole('button', { name: 'Bewaren' }).click()
  await confirm2fa(win.getByRole('button', { name: 'proef' }))
  await win.getByRole('button', { name: 'proef' }).click()
  await expect(win.getByText('er is niets uitgevoerd')).toBeVisible()
  await expect(win.getByText(/open eerst één keer een terminal naar pve-test/)).toBeVisible()
  // Dupliceren: een nieuw runbook met dezelfde stappen.
  await win.getByRole('button', { name: 'dupliceren' }).click()
  await expect(page.locator('#rb-name')).toHaveValue('Alles afsluiten (kopie)')
  await expect(win.getByLabel('Commando van stap 1')).toHaveValue('shutdown -h now')
  await win.getByRole('button', { name: 'Bewaren' }).click()
  await win.getByRole('button', { name: '← alle runbooks' }).click()
  await expect(win.getByText('Alles afsluiten (kopie)')).toBeVisible()
  // Bewaard: sluiten vraagt niets.
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('favorieten: ster op een tegel, rij bovenaan, en weer weg', async () => {
  const first = page.locator('.groups .tile').first()
  const name = (await first.locator('.name').textContent()).trim()
  await first.hover()
  await first.getByRole('button', { name: `${name} bij je favorieten` }).click()
  const favs = page.locator('.favs .tile')
  await expect(favs).toHaveCount(1)
  await expect(favs.first()).toContainText(name)
  // Na herladen nog altijd (bewaard op de server).
  await page.reload()
  await expect(page.locator('.favs .tile')).toHaveCount(1)
  await page.locator('.favs .tile').first().hover()
  await page.locator('.favs').getByRole('button', { name: `${name} uit je favorieten` }).click()
  await expect(page.locator('.favs')).toHaveCount(0)
})

test('gsm: compacte lijst en snelkoppelingen uit het app-icoon', async () => {
  const tile = page.locator('.groups .tile').first()
  const tall = (await tile.boundingBox()).height
  await page.getByRole('button', { name: '▦ tegels' }).click()
  await expect(page.locator('.view.list')).toHaveCount(1)
  expect((await page.locator('.groups .tile').first().boundingBox()).height).toBeLessThan(tall)
  // Onthouden na herladen, en weer uit.
  await page.reload()
  await page.getByRole('button', { name: '☰ lijst' }).click()
  await expect(page.locator('.view.list')).toHaveCount(0)
  await page.goto('/?open=zoeken')
  await expect(page.getByRole('searchbox', { name: 'Zoeken' })).toBeFocused()
  await page.goto('/?open=meldingen')
  await expect(page.locator('.npanel')).toBeVisible()
  await page.keyboard.press('Escape')
})

test('openbare statuspagina: tegel kiezen, zonder login zichtbaar op /status', async () => {
  await menu('Instellingen', 'Openbare statuspagina')
  const win = page.getByRole('dialog', { name: 'openbare statuspagina' })
  await win.getByLabel('statuspagina aan').check()
  await win.locator('.list input[type=checkbox]').first().check()
  await win.getByLabel(/^Openbare naam voor/).first().fill('Publieke naam')
  await win.getByRole('button', { name: 'Opslaan' }).click()
  await expect(win.getByText('Opgeslagen: 1 tegels op /status.')).toBeVisible()
  const anon = await page.context().browser().newContext({ baseURL: page.url() })
  const p2 = await anon.newPage()
  await p2.goto('/status')
  await expect(p2.getByText('Publieke naam')).toBeVisible()
  await anon.close()
  await page.reload()
})

test('tegels opruimen: dubbele link aanvinken, bevestigen, weg', async () => {
  const h = { 'X-Requested-With': 'homepage' }
  const layout = await (await page.request.get('/api/layout', { headers: h })).json()
  const gid = layout.pages[0].groups[0].id
  for (const name of ['Dubbel een', 'Dubbel twee']) {
    const r = await page.request.post('/api/services', { headers: h, data: { group_id: gid, name, url: 'http://192.168.40.199:8080' } })
    expect(r.status(), await r.text()).toBe(201)
  }
  await page.reload()
  await menu('Beheer', 'Tegels opruimen')
  const win = page.getByRole('dialog', { name: 'opruimen' })
  const row = win.locator('.list li', { hasText: 'Dubbel twee' })
  await expect(row).toContainText('dubbel')
  // Van het stel blijft de eerste staan (hij staat er alleen als "zelfde link als Dubbel een").
  await expect(win.locator('.list .name', { hasText: /^Dubbel een$/ })).toHaveCount(0)
  await expect(row).toContainText('zelfde link als Dubbel een')
  await row.getByRole('checkbox').check()
  await win.getByRole('button', { name: '1 weghalen…' }).click()
  await page.getByRole('dialog', { name: 'tegels opruimen' }).getByRole('button', { name: '1 weghalen' }).click()
  await confirm2fa(win.getByText('1 tegels weggehaald.'))
  await expect(win.getByText('1 tegels weggehaald.')).toBeVisible()
  await expect(win.locator('.list li', { hasText: 'Dubbel twee' })).toHaveCount(0)
  await page.reload()
  await expect(page.locator('.groups .tile', { hasText: 'Dubbel een' })).toHaveCount(1)
  await expect(page.locator('.groups .tile', { hasText: 'Dubbel twee' })).toHaveCount(0)
})

test('meldingen: dezelfde melding drie keer staat er één keer, ×3, en in één klik gelezen', async () => {
  const h = { 'X-Requested-With': 'homepage' }
  const src = await (await page.request.post('/api/webhooks', { headers: h, data: { name: 'Back-ups', kind: 'generic' } })).json()
  for (const n of [1, 2, 3]) {
    const r = await page.request.post(`/api/hooks/${src.token}`, { data: { title: `Job ${n} mislukt`, level: 'warning' } })
    expect(r.status()).toBe(202)
  }
  await page.reload()
  const bell = page.getByRole('button', { name: 'Meldingen' })
  await bell.click()
  const panel = page.getByRole('dialog', { name: 'Meldingen' })
  const item = panel.locator('.n', { hasText: 'Back-ups: Job 3 mislukt' })
  await expect(item).toContainText('×3')
  await expect(panel.locator('.n', { hasText: 'Job 2 mislukt' })).toHaveCount(0)
  await expect(item).toHaveClass(/unread/)
  // Een webhook zonder tegel opent Webhooks, en de klik zet de hele groep op gelezen.
  await item.click()
  await expect(page.getByRole('dialog').filter({ hasText: 'Back-ups' }).first()).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Meldingen' }).click()
  await expect(page.getByRole('dialog', { name: 'Meldingen' }).locator('.n', { hasText: 'Job 3 mislukt' })).not.toHaveClass(/unread/)
  await page.reload()
})

// Als laatste: alles weg, en de eerste start opnieuw met de setup-code al ingevuld.
test('statuspagina: bericht bovenaan, balk van 30 dagen en storingen', async () => {
  // Ronde 2 nr. 4 en ronde 3 nr. 2 en 3. De statuspagina staat aan met één tegel (de test hierboven).
  await menu('Instellingen', 'Openbare statuspagina')
  const win = page.getByRole('dialog', { name: 'openbare statuspagina' })
  await win.getByLabel(/^Bericht bovenaan/).fill('Zaterdag onderhoud aan de NAS')
  await win.getByLabel(/^soort/).selectOption('onderhoud')
  await win.getByLabel(/^Sectie voor/).first().fill('Thuis')  // ronde 5 nr. 6
  await win.getByRole('button', { name: 'Opslaan' }).click()
  await expect(win.getByText(/^Opgeslagen/)).toBeVisible()
  await win.getByRole('button', { name: 'badge', exact: true }).first().click()
  await expect(win.locator('img[alt="ping"]').first()).toBeVisible()
  const anon = await page.context().browser().newContext({ baseURL: page.url() })
  const p2 = await anon.newPage()
  await p2.goto('/status')
  await expect(p2.locator('.msg.onderhoud')).toHaveText('Zaterdag onderhoud aan de NAS')
  await expect(p2.locator('h2.sec')).toHaveText('Thuis')
  await expect(p2.locator('meta[name="robots"]')).toHaveAttribute('content', 'noindex, nofollow')  // ronde 5 nr. 7
  await expect(p2.locator('li', { hasText: 'Publieke naam' }).locator('.days i')).toHaveCount(30)
  await expect(p2.getByText('Geen storingen in de laatste 7 dagen.')).toBeVisible()
  const ping = await p2.request.get(await win.locator('img[alt="ping"]').first().getAttribute('src'))
  expect(ping.status()).toBe(200)
  expect(await ping.text()).toContain('ping')
  // Ronde 7 nr. 1: gepland onderhoud (hier zonder venster: het antwoord krijgt er één bij).
  await p2.route('**/api/openbaar/status', async (route) => {
    const r = await route.fetch()
    const j = await r.json()
    j.gepland = [{ van: '2026-12-06T02:00:00Z', tot: '2026-12-06T03:00:00Z', names: ['Publieke naam'] }]
    await route.fulfill({ response: r, json: j })
  })
  await p2.reload()
  await expect(p2.getByRole('heading', { name: 'Gepland onderhoud' })).toBeVisible()
  await expect(p2.locator('.plan li')).toHaveText(/zo 6\/12 \d\d:00 – \d\d:00\s*Publieke naam/)
  await anon.close()
  // Ronde 7 nr. 4: met een licht systeemthema een lichte pagina; het dashboard zelf blijft donker.
  const licht = await page.context().browser().newContext({ baseURL: page.url(), colorScheme: 'light' })
  const p3 = await licht.newPage()
  await p3.goto('/status')
  await expect(p3.locator('h1')).toBeVisible()
  expect(await p3.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe('rgb(238, 240, 243)')
  await p3.screenshot({ path: 'test-results/status-licht.png' })
  await licht.close()
  await page.reload()
})

test('authentik: groepen bij inloggen met Authentik', async () => {
  // Ronde 2 nr. 5: een onbekend account geeft een fout, een bekend wordt bewaard en staat er na herladen nog.
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'authentik' }).click()
  const form = sec.locator('form:has(#oi-groups)')
  await form.locator('#oi-groups').fill('homepage-kijkers=niemand')
  await form.getByRole('button', { name: 'Opslaan' }).click()
  await confirm2fa(sec.getByText('Onbekend account: niemand'))
  await expect(sec.getByText('Onbekend account: niemand')).toBeVisible()
  await form.locator('#oi-groups').fill('homepage-admins=jonas')
  await form.getByRole('button', { name: 'Opslaan' }).click()
  await expect(sec.getByText('Opgeslagen (staat uit).')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.reload()
  await menu('Instellingen', 'Beveiliging')
  await sec.getByRole('tab', { name: 'authentik' }).click()
  await expect(sec.locator('#oi-groups')).toHaveValue('homepage-admins=jonas')
  await page.reload()
})

test('tegels opruimen: vanzelf uit Docker-labels aan en uit', async () => {
  // Ronde 2 nr. 7: het vinkje bewaart, ook na herladen.
  await menu('Beheer', 'Tegels opruimen')
  const win = page.getByRole('dialog', { name: 'opruimen' })
  await win.getByText(/^vanzelf/).click()
  const box = win.getByLabel(/een container in Portainer/)
  await box.check()
  await expect.poll(() => page.evaluate(() => fetch('/api/opruimen', { headers: { 'X-Requested-With': 'homepage' } })
    .then((r) => r.json()).then((r) => r.auto.docker))).toBe(true)
  await page.reload()
  await menu('Beheer', 'Tegels opruimen')
  await win.getByText(/^vanzelf/).click()
  await expect(win.getByLabel(/een container in Portainer/)).toBeChecked()
  await win.getByLabel(/een container in Portainer/).uncheck()
  await expect.poll(() => page.evaluate(() => fetch('/api/opruimen', { headers: { 'X-Requested-With': 'homepage' } })
    .then((r) => r.json()).then((r) => r.auto.docker))).toBe(false)
  await page.reload()
})

test('weergave: klok bovenaan aan en uit', async () => {
  // Ronde 3 nr. 8 (het weer zelf: backend/tests/test_klokweer.py, zonder internet hier).
  await expect(page.locator('.kw')).toHaveCount(0)
  await menu('Instellingen', 'Weergave')
  const win = page.getByRole('dialog', { name: 'weergave' })
  await win.getByLabel('klok en datum bovenaan').check()
  await expect(page.locator('.kw .t')).toHaveText(/^\d{2}:\d{2}$/)
  await win.getByLabel('klok en datum bovenaan').uncheck()
  await expect(page.locator('.kw')).toHaveCount(0)
  await page.reload()
})

// Plugin Zoeken uit (alleen in deze browser): de oude weg, met de zoekmachine in een nieuw tabblad.
async function zonderZoeken() {
  await page.route('**/api/plugins', async (r) => {
    const res = await r.fetch()
    r.fulfill({ response: res, json: (await res.json()).map((p) => (p.key === 'zoeken' ? { ...p, aan: false } : p)) })
  })
  await page.reload()
}
async function metZoeken() {
  await page.unroute('**/api/plugins')
  await page.reload()
}

test('zoekveld: ?vraag zoekt op het web, pas bij Enter', async () => {
  await zonderZoeken()
  // Ronde 4 nr. 6. window.open vervangen: er gaat hier niets naar buiten.
  await page.evaluate(() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null } })
  const calls = []
  const seen = (req) => { if (req.url().includes('/api/search')) calls.push(req.url()) }
  page.on('request', seen)
  const box = page.getByLabel('Zoeken')
  await box.fill('?homelab dashboard')
  const card = page.locator('.results')
  await expect(card.getByText('DuckDuckGo', { exact: true })).toBeVisible()
  await page.waitForTimeout(400)  // de eigen zoek-API wacht 250 ms: ook die mag niets krijgen
  expect(calls).toEqual([])
  expect(await page.evaluate(() => window.__opened)).toEqual([])
  await box.press('Enter')
  expect(await page.evaluate(() => window.__opened)).toEqual(['https://duckduckgo.com/?q=homelab%20dashboard'])
  await expect(box).toHaveValue('')
  page.off('request', seen)
  // Ronde 5 nr. 5: een andere zoekmachine kiezen in Weergave.
  await page.reload()
  await menu('Instellingen', 'Weergave')
  const win = page.getByRole('dialog', { name: 'weergave' })
  await win.getByLabel('zoekmachine').selectOption('searxng')
  await win.getByLabel('adres van SearXNG').fill('https://zoek.lan')
  await win.getByRole('button', { name: 'Opslaan' }).last().click()
  await expect(win.getByText('Opgeslagen: ?vraag zoekt met SearXNG.')).toBeVisible()
  await page.reload()
  await page.evaluate(() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null } })
  await page.getByLabel('Zoeken').fill('?lxc')
  await expect(page.locator('.results').getByText('SearXNG', { exact: true })).toBeVisible()
  await page.getByLabel('Zoeken').press('Enter')
  expect(await page.evaluate(() => window.__opened)).toEqual(['https://zoek.lan/search?q=lxc'])
  await page.evaluate(() => fetch('/api/zoekmachine', { method: 'PUT', headers: { 'X-Requested-With': 'homepage',
    'Content-Type': 'application/json' }, body: JSON.stringify({ soort: 'duckduckgo' }) }))
  await metZoeken()
})

test('zoekveld: niets gevonden, dan de tip en een knop om op het web te zoeken', async () => {
  // Ronde 6 nr. 9.
  await zonderZoeken()
  await page.evaluate(() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null } })
  await page.getByLabel('Zoeken').fill('qzxv-bestaat-niet')
  const card = page.locator('.results')
  await expect(card.getByText('Tip: begin met')).toBeVisible()
  expect(await page.evaluate(() => window.__opened)).toEqual([])
  await card.getByRole('button', { name: /DuckDuckGo/ }).click()
  expect(await page.evaluate(() => window.__opened)).toEqual(['https://duckduckgo.com/?q=qzxv-bestaat-niet'])
  await expect(page.getByLabel('Zoeken')).toHaveValue('')
  await metZoeken()
})

test('sneltoetsen met ?', async () => {
  // Ronde 9 nr. 7: ? toont de sneltoetsen, maar niet terwijl je typt.
  await page.locator('body').click({ position: { x: 5, y: 5 } })
  await page.keyboard.press('?')
  const win = page.getByRole('dialog', { name: 'sneltoetsen' })
  await expect(win).toBeVisible()
  await expect(win.getByText('Ctrl+K of /')).toBeVisible()
  await expect(win.getByText('↓ / ↑')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.getByLabel('Zoeken').fill('a?')
  await expect(win).toHaveCount(0)
  await page.getByLabel('Zoeken').fill('')
})

test('statuspagina: uitleg bij een storing', async () => {
  // Ronde 6 nr. 4. Hier is geen echte storing: de lijst van het venster krijgt er één bij; bewaren gaat naar de echte API.
  const van = new Date(Date.now() - 3600000).toISOString()
  await page.route('**/api/statuspagina', async (r) => {
    if (r.request().method() !== 'GET') return r.continue()
    const res = await r.fetch()
    const json = await res.json()
    r.fulfill({ response: res, json: { ...json, storingen: [{ name: 'Publieke naam', van, tot: null, duur_s: 3600,
      key: `1|${van}`, uitleg: null }] } })
  })
  await menu('Instellingen', 'Openbare statuspagina')
  const win = page.getByRole('dialog', { name: 'openbare statuspagina' })
  await win.getByLabel(/^Uitleg bij Publieke naam/).fill('Router herstart, werkt weer.')
  await win.getByRole('button', { name: 'bewaren' }).click()
  await expect(win.getByText('Uitleg bij Publieke naam bewaard.')).toBeVisible()
  await page.unroute('**/api/statuspagina')
  await page.reload()
})

test('ronde 4: feed op /status, groepen-claim en ClusterForge-token testen', async () => {
  // Ronde 5 nr. 10. De statuspagina staat aan (de tests hierboven).
  const anon = await page.context().browser().newContext({ baseURL: page.url() })
  const p2 = await anon.newPage()
  await p2.goto('/status')
  const feed = p2.getByRole('link', { name: 'volgen (feed)' })
  await expect(feed).toHaveAttribute('href', '/api/openbaar/status.atom')
  const atom = await p2.request.get('/api/openbaar/status.atom')
  expect(atom.status()).toBe(200)
  expect(atom.headers()['content-type']).toContain('application/atom+xml')
  expect(await atom.text()).toContain('<feed xmlns="http://www.w3.org/2005/Atom">')
  await anon.close()

  // De claim met de groepen (#120) wordt bewaard.
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'authentik' }).click()
  await expect(sec.locator('#oi-gclaim')).toHaveValue('groups')
  await sec.locator('#oi-gclaim').fill('roles')
  await sec.locator('form:has(#oi-gclaim)').getByRole('button', { name: 'Opslaan' }).click()
  await confirm2fa(sec.getByText('Opgeslagen (staat uit).'))
  await expect(sec.getByText('Opgeslagen (staat uit).')).toBeVisible()
  await page.reload()
  await menu('Instellingen', 'Beveiliging')
  await sec.getByRole('tab', { name: 'authentik' }).click()
  await expect(sec.locator('#oi-gclaim')).toHaveValue('roles')
  await page.reload()

  // Token testen (#124): een ClusterForge-tegel; ClusterForge zelf is hier niet bereikbaar, dus de antwoorden van de
  // integratie en van de test worden nagebootst. Wat getest wordt: de knop en wat het venster ermee doet.
  const H = { 'X-Requested-With': 'homepage', 'Content-Type': 'application/json' }
  const id = await page.evaluate(async (H) => {
    const layout = await (await fetch('/api/layout', { headers: H })).json()
    const group = layout.pages.flatMap((p) => p.groups)[0].id
    const r = await fetch('/api/services', { method: 'POST', headers: H, body: JSON.stringify({ group_id: group,
      name: 'CF e2e', url: 'http://192.0.2.10:8080', type: 'clusterforge', config: {}, secrets: { token: 'cfa_x' } }) })
    return (await r.json()).id
  }, H)
  await page.route(`**/api/services/${id}/integration`, (r) => r.fulfill({ json: { sections: [
    { kind: 'clusterforge-beheer', title: 'dashboard laten beheren door ClusterForge' }] } }))
  await page.route('**/api/clusterforge/beheer/test', (r) => r.fulfill({ json: {
    ok: true, clusters: ['Databasecluster', 'Homepage'], nodes: 5, nodes_error: null } }))
  await page.reload()
  await page.getByRole('button', { name: 'Details van CF e2e' }).click()
  await page.getByRole('button', { name: 'token testen' }).click()
  await expect(page.getByText('✓ Het token ziet 2 clusters: Databasecluster, Homepage.')).toBeVisible()
  await expect(page.getByText('✓ /nodes werkt: 5 nodes.')).toBeVisible()
  await page.unroute(`**/api/services/${id}/integration`)
  await page.unroute('**/api/clusterforge/beheer/test')
  await page.evaluate(async ({ H, id }) => { await fetch(`/api/services/${id}`, { method: 'DELETE', headers: H }) }, { H, id })
  await page.reload()
})

test('kijker: het dashboard vraagt niets wat een kijker niet mag', async ({ browser }) => {
  // Ronde 5 nr. 1. Een kijker via een Authentik-groep (forward-auth) laadt het dashboard en zet een favoriet: geen
  // enkel verzoek naar de API mag een fout geven (een knop of venster dat een kijker toch ziet, geeft anders 403).
  const H = { 'X-Requested-With': 'homepage', 'Content-Type': 'application/json' }
  const { code, at } = await freshCode(secret, usedStep)
  usedStep = at
  const setup = await page.evaluate(async ({ H, code }) => {
    const post = (url, body, method = 'POST') => fetch(url, { method, headers: H, body: JSON.stringify(body) })
    await post('/api/auth/reauth', { code })
    const u = await post('/api/users', { username: 'e2ekijker' })
    const f = await post('/api/auth/forward/settings', { enabled: true, groups: { 'e2e-kijkers': 'e2ekijker' } }, 'PUT')
    return { user: u.status, forward: f.status, secret: (await f.json()).secret }
  }, { H, code })
  expect(setup.user).toBe(201)
  expect(setup.forward).toBe(200)

  const ctx = await browser.newContext()
  const r = await ctx.request.post('/api/auth/forward', { headers: { 'X-Requested-With': 'homepage',
    'X-Homepage-Forward-Secret': setup.secret, 'X-authentik-username': 'e2e-bezoeker', 'X-authentik-groups': 'e2e-kijkers' } })
  expect(r.status()).toBe(200)
  const viewer = await ctx.newPage()
  const bad = []
  viewer.on('response', (res) => {
    if (res.url().includes('/api/') && res.status() >= 400) bad.push(`${res.request().method()} ${res.url()} ${res.status()}`)
  })
  viewer.on('pageerror', (e) => bad.push(String(e)))
  await viewer.goto('/')
  await expect(viewer.getByText('alleen lezen')).toBeVisible()
  const star = viewer.locator('button.fav').first()
  await expect(star).toBeVisible()
  await star.click()
  await expect(star).toHaveAttribute('aria-pressed', 'true')
  await star.click()
  await viewer.waitForTimeout(1500)
  expect(bad).toEqual([])
  await ctx.close()
  // Ronde 5 nr. 3: ⚿ → authentik toont dat "e2e-bezoeker" via de groep binnenkwam; vergeten haalt het weg.
  await page.reload()
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'authentik' }).click()
  const gl = sec.getByRole('region', { name: 'via een groep binnengekomen' })
  await expect(gl.getByText('e2e-bezoeker', { exact: true })).toBeVisible()
  await expect(gl.getByText(/via groep e2e-kijkers als e2ekijker/)).toBeVisible()
  await gl.getByRole('button', { name: 'vergeten' }).click()
  await expect(gl).toHaveCount(0)
  // Ronde 6 nr. 2: hoe lang een sessie via een groep geldt.
  await sec.getByLabel('Sessie via een groep geldt').selectOption('1')
  await expect(sec.getByText(/^Opgeslagen; 1 lopende sessies ingekort\.$/)).toBeVisible()
  await sec.getByLabel('Sessie via een groep geldt').selectOption('')
  await expect(sec.getByText('Opgeslagen.', { exact: true })).toBeVisible()
  await page.reload()
  await page.evaluate(async (H) => {
    await fetch('/api/auth/forward/settings', { method: 'PUT', headers: H, body: JSON.stringify({ enabled: false }) })
  }, H)
})

test('kijker via een groep ziet alleen de gekozen pagina', async ({ browser }) => {
  // Ronde 8 nr. 5 (ronde 7 nr. 3). De groep e2e-kijkers wijst naar het account e2ekijker (test hierboven); dat account
  // krijgt één eigen pagina "Gasten". Via forward-auth binnen: alleen die pagina, en de rest bestaat niet.
  const H = { 'X-Requested-With': 'homepage', 'Content-Type': 'application/json' }
  const { code, at } = await freshCode(secret, usedStep)
  usedStep = at
  const setup = await page.evaluate(async ({ H, code }) => {
    const call = async (url, body, method = 'POST') => {
      const r = await fetch(url, { method, headers: H, body: body === undefined ? undefined : JSON.stringify(body) })
      return r.json()
    }
    await call('/api/auth/reauth', { code })
    const pg = await call('/api/pages', { name: 'Gasten' })
    const gr = await call('/api/groups', { page_id: pg.id, name: 'Voor gasten' })
    await call('/api/services', { group_id: gr.id, name: 'Wifi-gast', url: 'https://wifi.lan', type: '', config: {} })
    const users = (await (await fetch('/api/users', { headers: H })).json()).users
    const kijker = users.find((u) => u.username === 'e2ekijker')
    await call(`/api/users/${kijker.id}/paginas`, { paginas: [pg.id] }, 'PUT')
    // Een nieuw geheim: het vorige kwam maar één keer terug (test hierboven).
    const f = await call('/api/auth/forward/settings', { enabled: true, new_secret: true,
      groups: { 'e2e-kijkers': 'e2ekijker' } }, 'PUT')
    const other = (await (await fetch('/api/layout', { headers: H })).json()).pages
      .find((p) => p.id !== pg.id && p.groups.some((g) => g.services.length)).groups.find((g) => g.services.length).services[0].id
    return { secret: f.secret, kijker: kijker.id, page: pg.id, other }
  }, { H, code })

  const ctx = await browser.newContext()
  const r = await ctx.request.post('/api/auth/forward', { headers: { 'X-Requested-With': 'homepage',
    'X-Homepage-Forward-Secret': setup.secret, 'X-authentik-username': 'e2e-gast2', 'X-authentik-groups': 'e2e-kijkers' } })
  expect(r.status()).toBe(200)
  const gast = await ctx.newPage()
  await gast.goto('/')
  await expect(gast.getByText('alleen lezen')).toBeVisible()
  await expect(gast.locator('.tile', { hasText: 'Wifi-gast' })).toBeVisible()
  const pages = (await (await gast.request.get('/api/layout', { headers: { 'X-Requested-With': 'homepage' } })).json()).pages
  expect(pages.map((p) => p.name)).toEqual(['Gasten'])
  const hist = await gast.request.get(`/api/services/${setup.other}/history?range=24h`, { headers: { 'X-Requested-With': 'homepage' } })
  expect(hist.status()).toBe(404)
  await ctx.close()

  // Opruimen: alle pagina's terug, forward-auth uit, de pagina weg.
  const again = await freshCode(secret, usedStep)
  usedStep = again.at
  await page.evaluate(async ({ H, code, kijker, pg }) => {
    await fetch('/api/auth/reauth', { method: 'POST', headers: H, body: JSON.stringify({ code }) })
    await fetch(`/api/users/${kijker}/paginas`, { method: 'PUT', headers: H, body: JSON.stringify({ paginas: [] }) })
    await fetch('/api/auth/forward/settings', { method: 'PUT', headers: H, body: JSON.stringify({ enabled: false }) })
    await fetch(`/api/pages/${pg}`, { method: 'DELETE', headers: H })
  }, { H, code: again.code, kijker: setup.kijker, pg: setup.page })
  await page.reload()
})

test('weergave: plaats zoeken voor het weer', async () => {
  // Ronde 5 nr. 4. Open-Meteo is hier niet bereikbaar: het antwoord van de server wordt nagebootst.
  await page.route('**/api/klokweer/zoek?*', (r) => r.fulfill({ json: [
    { naam: 'Gent', streek: 'Vlaanderen', land: 'België', lat: 51.05, lon: 3.72 }] }))
  await menu('Instellingen', 'Weergave')
  const win = page.getByRole('dialog', { name: 'weergave' })
  await win.getByLabel('het weer van nu').check()
  await win.getByLabel('plaats zoeken').fill('Gent')
  await win.getByRole('button', { name: 'zoeken', exact: true }).click()
  await expect(win.getByText('Vlaanderen, België · 51.05, 3.72')).toBeVisible()
  await win.getByRole('button', { name: 'Gent', exact: true }).click()
  await expect(win.getByLabel('breedtegraad')).toHaveValue('51.05')
  await expect(win.getByLabel('lengtegraad')).toHaveValue('3.72')
  await expect.poll(() => page.evaluate(() => fetch('/api/klokweer', { headers: { 'X-Requested-With': 'homepage' } })
    .then((r) => r.json()).then((r) => `${r.plaats} ${r.lat} ${r.lon}`))).toBe('Gent 51.05 3.72')
  await page.evaluate(() => fetch('/api/klokweer', { method: 'PUT', headers: { 'X-Requested-With': 'homepage',
    'Content-Type': 'application/json' }, body: JSON.stringify({ klok: false, weer: false }) }))
  await page.unroute('**/api/klokweer/zoek?*')
  await page.reload()
})

test('gsm: compacte lijst, groepen inklappen en het zoekveld', async ({ browser }) => {
  // Ronde 7 nr. 10 (J4). Een nieuw venster op gsm-breedte met dezelfde sessie; zonder eigen keuze staat de lijst aan.
  const ctx = await browser.newContext({ storageState: await page.context().storageState(),
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  const gsm = await ctx.newPage()
  try {
    await gsm.goto(page.url())
    await gsm.evaluate(() => localStorage.removeItem('compact'))
    await gsm.reload()
    await expect(gsm.locator('.view.list')).toBeVisible()
    await expect(gsm.getByRole('button', { name: '☰ lijst' })).toHaveAttribute('aria-pressed', 'true')
    const tegels = gsm.locator('.view.list .tile')
    await expect(tegels.first()).toBeVisible()
    const box = await tegels.first().boundingBox()
    expect(box.height).toBeLessThan(60)  // één regel per tegel
    expect(await gsm.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)  // niet opzij
    // Een groep dicht- en weer openklappen.
    const fold = gsm.getByRole('button', { name: 'Dichtklappen' }).first()
    const n = await tegels.count()
    await fold.click()
    await expect(tegels).toHaveCount(n - Number((await gsm.getByRole('button', { name: 'Openklappen' }).first().textContent()).replace(/\D/g, '')))
    await gsm.getByRole('button', { name: 'Openklappen' }).first().click()
    await expect(tegels).toHaveCount(n)
    // Het zoekveld staat bovenaan, ook zonder toetsenbord.
    const zoek = gsm.getByLabel('Zoeken')
    await expect(zoek).toBeVisible()
    await zoek.fill('qzxv-bestaat-niet')
    await expect(gsm.getByText('Tip: begin met')).toBeVisible()
    // Terug naar tegels: de keuze blijft na herladen.
    await zoek.fill('')
    await gsm.getByRole('button', { name: '☰ lijst' }).click()
    await gsm.reload()
    await expect(gsm.locator('.view.list')).toHaveCount(0)
  } finally {
    await ctx.close()
  }
})

test('importeren: een te groot bestand geeft een duidelijke fout en importeert niets', async () => {
  // Ronde 14 nr. 8 (ronde 13 nr. 7): hoogstens 2000 tegels per import.
  const lines = ['- Groot:']
  for (let i = 0; i < 2001; i++) lines.push(`    - T${i}:\n        href: http://10.0.0.${i % 250}`)
  const before = (await (await page.request.get('/api/layout')).json()).pages.length
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'import', exact: true }).click()
  const win = page.getByRole('dialog', { name: 'importeren' })
  await win.locator('#imp-text').fill(lines.join('\n'))
  await win.getByRole('button', { name: 'Voorvertoning' }).click()
  await expect(win.locator('.err')).toContainText('Te groot voor één import: meer dan 2000 tegels, hoogstens 2000')
  await expect(win.getByLabel('voorvertoning')).toHaveCount(0)
  await win.getByRole('button', { name: 'Importeren' }).click()
  await expect(win.locator('.err')).toContainText('Splits het bestand')
  expect((await (await page.request.get('/api/layout')).json()).pages.length).toBe(before)
  await win.getByRole('button', { name: 'Sluiten' }).last().click()
  await expect(win).toHaveCount(0)
  await page.getByRole('button', { name: '✓ klaar' }).click()
})

test('importeren: een back-up van Uptime Kuma, eerst de voorvertoning', async () => {
  // Ronde 12 nr. 10 (ronde 11 nr. 1 en ronde 12 nr. 5). Vlak voor de fabrieksreset: de nieuwe pagina stoort zo niemand.
  const backup = JSON.stringify({ version: '1.23.16', monitorList: [
    { id: 1, name: 'Kuma-groep', type: 'group' },
    { id: 2, name: 'Kuma-web', type: 'http', url: 'https://kuma-web.example', interval: 60, maxretries: 2, parent: 1 },
    { id: 3, name: 'Kuma-ssh', type: 'port', hostname: '192.168.40.20', port: 22, interval: 120 },
    { id: 4, name: 'Kuma-spel', type: 'gamedig', hostname: 'mc' },
  ] })
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'import', exact: true }).click()
  const win = page.getByRole('dialog', { name: 'importeren' })
  // Ronde 13 nr. 6: het bestand op het tekstvak laten vallen.
  const dt = await page.evaluateHandle((t) => {
    const d = new DataTransfer()
    d.items.add(new File([t], 'Uptime_Kuma_Backup.json', { type: 'application/json' }))
    return d
  }, backup)
  await win.locator('#imp-text').dispatchEvent('drop', { dataTransfer: dt })
  await expect(win.locator('#imp-text')).toHaveValue(backup)
  await win.getByRole('button', { name: 'Voorvertoning' }).click()
  const pv = win.getByLabel('voorvertoning')
  await expect(pv).toContainText('3 tegels, 2 met een check, 1 zonder check')
  await expect(pv.locator('li', { hasText: 'Kuma-ssh' })).toContainText('tcp 192.168.40.20:22')
  await expect(pv.locator('li', { hasText: 'Kuma-spel' })).toContainText('gamedig')
  // De voorvertoning bewaart niets.
  expect((await (await page.request.get('/api/layout')).json()).pages.map((p) => p.name)).not.toContain('Uptime Kuma')
  // Ronde 13 nr. 10: Kuma-spel (zonder check) uitvinken; die komt niet mee.
  await pv.getByRole('checkbox', { name: 'Kuma-spel' }).uncheck()
  await expect(pv).toContainText('1 komen niet mee')
  // Ronde 14 nr. 10: het vinkje van een groep zet al zijn tegels uit, en weer aan.
  const groep = pv.getByRole('checkbox', { name: 'groep Kuma-groep' })
  await groep.uncheck()
  await expect(pv.getByRole('checkbox', { name: 'Kuma-web' })).not.toBeChecked()
  await expect(pv).toContainText('2 komen niet mee')
  await groep.check()
  await expect(pv.getByRole('checkbox', { name: 'Kuma-web' })).toBeChecked()
  await expect(pv).toContainText('1 komen niet mee')
  // Een groep met één tegel uit staat half: een klik zet dan alles aan.
  await expect(pv.getByRole('checkbox', { name: 'groep Uptime Kuma' })).toHaveJSProperty('indeterminate', true)
  await win.getByRole('button', { name: 'Importeren' }).click()
  await expect(win.getByText('Geïmporteerd: 2 groepen, 2 services.')).toBeVisible()
  await expect(win.getByText(/checks overgeslagen/)).toHaveCount(0)
  const layout = await (await page.request.get('/api/layout')).json()
  const kuma = layout.pages.find((p) => p.name === 'Uptime Kuma')
  const checks = Object.fromEntries(kuma.groups.flatMap((g) => g.services).map((s) => [s.name, s.check]))
  expect(checks['Kuma-web'].type).toBe('http')
  expect(checks['Kuma-ssh']).toMatchObject({ type: 'tcp', target: '192.168.40.20:22' })
  expect(checks).not.toHaveProperty('Kuma-spel')
  // Ronde 15 nr. 3: het dashboard staat meteen op de nieuwe pagina.
  await expect(page.locator('nav button.on', { hasText: 'Uptime Kuma' })).toBeVisible()
  // De knop Sluiten onderaan sluit meteen (de import is gebeurd); ✕ of Escape zou eerst vragen.
  await win.getByRole('button', { name: 'Sluiten' }).last().click()
  await expect(win).toHaveCount(0)
  await page.getByRole('button', { name: '✓ klaar' }).click()
})

test('importeren uit Dashy, één pagina exporteren en zonder dubbels terugzetten', async () => {
  // Ronde 15 nr. 8 (ronde 14 nr. 4 en 5, ronde 15 nr. 2 en 3).
  const conf = [
    'pageInfo:', '  title: Dashy-thuis', 'appConfig:', '  statusCheck: true', 'sections:',
    '  - name: Media', '    items:',
    '      - title: Dashy-plex', '        icon: hl-plex', '        url: https://dashy-plex.example',
    '      - title: Dashy-wiki', '        url: https://dashy-wiki.example', '        statusCheck: false',
  ].join('\n')
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'import', exact: true }).click()
  let win = page.getByRole('dialog', { name: 'importeren' })
  await win.locator('#imp-text').fill(conf)
  await win.getByRole('button', { name: 'Voorvertoning' }).click()
  const pv = win.getByLabel('voorvertoning')
  await expect(pv).toContainText('2 tegels, 1 met een check')
  await expect(pv.locator('li', { hasText: 'Dashy-plex' })).toContainText('http https://dashy-plex.example')
  await win.getByRole('button', { name: 'Importeren' }).click()
  await expect(win.getByText('Geïmporteerd: 1 groepen, 2 services.')).toBeVisible()
  await win.getByRole('button', { name: 'Sluiten' }).last().click()
  await expect(page.locator('nav button.on', { hasText: 'Dashy-thuis' })).toBeVisible()

  // Alleen deze pagina exporteren.
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'export pagina' }).click()])
  expect(dl.suggestedFilename()).toBe('homepage-dashy-thuis.yaml')
  const text = readFileSync(await dl.path(), 'utf8')
  expect(text).toContain('Dashy-plex')
  expect(text).not.toContain('Kuma-web')

  // Terug importeren: alles bestaat al en staat uitgevinkt, dus er is niets te importeren.
  await page.getByRole('button', { name: 'import', exact: true }).click()
  win = page.getByRole('dialog', { name: 'importeren' })
  await win.locator('#imp-text').fill(text)
  await win.getByRole('button', { name: 'Voorvertoning' }).click()
  await expect(win.getByLabel('voorvertoning')).toContainText('2 staan er al (uitgevinkt)')
  await expect(win.getByLabel('voorvertoning').locator('li', { hasText: 'Dashy-wiki' })).toContainText('bestaat al')
  await win.getByRole('button', { name: 'Importeren' }).click()
  await expect(win.locator('.err')).toContainText('Niets aangevinkt')
  await win.getByRole('button', { name: 'Sluiten' }).last().click()
  await page.getByRole('button', { name: '✓ klaar' }).click()
})

test('importeren: zoeken in een lange voorvertoning', async () => {
  // Ronde 16 nr. 5: 20 bladwijzers, zoeken, één uitvinken, en de vinkjes blijven na het zoeken.
  const links = Array.from({ length: 19 }, (_, i) => `<DT><A HREF="https://bm-${i}.example/">Bm-${i}</A>`)
  const html = ['<!DOCTYPE NETSCAPE-Bookmark-file-1>', '<DL><p>', '<DT><H3>Zoeklijst</H3>', '<DL><p>', ...links,
    '<DT><A HREF="https://zoekmij.example/">Zoekmij</A>', '</DL><p>', '</DL><p>'].join('\n')
  await menu('Beheer', 'Dashboard bewerken')
  await page.getByRole('button', { name: 'import', exact: true }).click()
  const win = page.getByRole('dialog', { name: 'importeren' })
  await win.locator('#imp-text').fill(html)
  await win.getByRole('button', { name: 'Voorvertoning' }).click()
  const pv = win.getByLabel('voorvertoning', { exact: true })
  await expect(pv).toContainText('20 tegels')
  await pv.getByRole('searchbox', { name: 'zoeken in de voorvertoning' }).fill('ZOEKMIJ')
  await expect(pv.getByRole('status')).toHaveText('1 gevonden')
  await expect(pv.locator('li')).toHaveCount(1)
  await pv.getByRole('checkbox', { name: 'Zoekmij' }).uncheck()
  await pv.getByRole('searchbox', { name: 'zoeken in de voorvertoning' }).fill('')
  await expect(pv.locator('li')).toHaveCount(20)
  await expect(pv.getByRole('checkbox', { name: 'Zoekmij' })).not.toBeChecked()
  await expect(pv).toContainText('1 komen niet mee')
  await win.locator('#imp-name').fill('Zoekpagina')
  await win.getByRole('button', { name: 'Importeren' }).click()
  await expect(win.getByText('Geïmporteerd: 1 groepen, 19 services.')).toBeVisible()
  await win.getByRole('button', { name: 'Sluiten' }).last().click()
  await page.getByRole('button', { name: '✓ klaar' }).click()
})

test('auditlog: filteren op IP en als CSV downloaden; recente zoekopdrachten', async () => {
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'auditlog' }).click()
  await sec.getByLabel('Filter op IP').fill('127.')
  const csv = sec.getByRole('link', { name: 'CSV' })
  await expect(csv).toHaveAttribute('href', /ip=127\./)
  const r = await page.request.get(await csv.getAttribute('href'))
  expect(r.status()).toBe(200)
  expect((await r.text()).split('\n')[0].trim()).toBe('tijd,wie,wat,ip,details,node')
  await page.keyboard.press('Escape')
  await expect(sec).toHaveCount(0)
  // Een zoekopdracht met Enter onthoudt hij; met een leeg veld staat ze in de rij "recent".
  const box = page.getByRole('searchbox', { name: 'Zoeken' })
  await box.fill('zzgeenresultaat')
  await box.press('Enter')
  await box.fill('')
  await box.focus()
  const rij = page.getByRole('group', { name: 'recente zoekopdrachten' })
  await expect(rij.getByRole('button', { name: 'zzgeenresultaat' })).toBeVisible()
  await rij.getByRole('button', { name: 'zzgeenresultaat' }).click()
  await expect(box).toHaveValue('zzgeenresultaat')
  await box.fill('')
  await box.blur()
})

test('nodes in Gezondheid, auditlog op datum, recente zoekopdrachten wissen', async () => {
  // Ronde 31 nr. 2: de API meldt zich bij het opstarten; Gezondheid → homepage zelf toont die node.
  await menu('Infrastructuur', 'Gezondheid')
  const health = page.getByRole('dialog', { name: 'Gezondheid' })
  await health.locator('.tabs button', { hasText: 'homepage zelf' }).click()
  const nodes = health.getByLabel('nodes van het dashboard')
  await expect(nodes).toBeVisible()
  await expect(nodes.locator('tbody tr')).toHaveCount(1)
  await expect(nodes.getByText('(deze)')).toBeVisible()
  await page.getByRole('button', { name: 'Gezondheid sluiten' }).click()
  // Ronde 31 nr. 6: van en tot; morgen en later geeft niets, de CSV volgt.
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'auditlog' }).click()
  await expect(sec.locator('tbody tr').first()).toBeVisible()
  await sec.getByLabel('Vanaf datum').fill('2099-01-01')
  await expect(sec.getByText('Niets gevonden.')).toBeVisible()
  await expect(sec.getByRole('link', { name: 'CSV' })).toHaveAttribute('href', /van=2099-01-01/)
  await sec.getByLabel('Vanaf datum').fill('')
  await expect(sec.getByText('Niets gevonden.')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(sec).toHaveCount(0)
  // Ronde 31 nr. 7: de rij met recente zoekopdrachten wissen.
  const box = page.getByRole('searchbox', { name: 'Zoeken' })
  await box.fill('zzwisdit')
  await box.press('Enter')
  await box.fill('')
  await box.focus()
  const rij = page.getByRole('group', { name: 'recente zoekopdrachten' })
  await expect(rij.getByRole('button', { name: 'zzwisdit' })).toBeVisible()
  await rij.getByRole('button', { name: 'wis', exact: true }).click()
  await expect(rij).toHaveCount(0)
  expect(await page.evaluate(() => localStorage.getItem('hp-recent-zoek'))).toBeNull()
  await box.blur()
})

test('nodes: worker-kolom; auditlog: bewaartermijn', async () => {
  // Ronde 32 nr. 1: de tabel nodes heeft een kolom worker.
  await menu('Infrastructuur', 'Gezondheid')
  const health = page.getByRole('dialog', { name: 'Gezondheid' })
  await health.locator('.tabs button', { hasText: 'homepage zelf' }).click()
  const nodes = health.getByLabel('nodes van het dashboard')
  await expect(nodes.locator('th', { hasText: /^worker$/ })).toBeVisible()
  // De eigen node kan je niet vergeten.
  await expect(nodes.getByRole('button', { name: /vergeten$/ })).toHaveCount(0)
  await page.getByRole('button', { name: 'Gezondheid sluiten' }).click()
  // Ronde 32 nr. 5: bewaartermijn van het auditlog, met 2FA.
  await menu('Instellingen', 'Beveiliging')
  const sec = page.getByRole('dialog', { name: 'cat /var/log/auth.log' })
  await sec.getByRole('tab', { name: 'auditlog' }).click()
  const keep = sec.getByLabel('Auditlog bewaren, in dagen')
  await expect(keep).toHaveValue('365')
  await keep.fill('400')
  await sec.getByRole('button', { name: 'opslaan' }).click()
  await confirm2fa(sec.getByText('bewaard'))
  await expect(sec.getByText('bewaard')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(sec).toHaveCount(0)
})

test('nodes: klok, schijf en load; Ctrl+K naar de nodes', async () => {
  // Ronde 33 nr. 5: Ctrl+K opent Gezondheid op homepage zelf.
  await page.keyboard.press('Control+k')
  await page.keyboard.type('nodes van het dashboard')
  await page.keyboard.press('Enter')
  const health = page.getByRole('dialog', { name: 'Gezondheid' })
  await expect(health.getByRole('tab', { name: /^homepage zelf/ })).toHaveAttribute('aria-selected', 'true')
  const nodes = health.getByLabel('nodes van het dashboard')
  // Ronde 33 nr. 1-2: klok, schijf vrij en load; de klok van de eigen node is gemeten.
  for (const kol of ['klok', 'schijf vrij', 'load']) await expect(nodes.locator('th', { hasText: new RegExp(`^${kol}$`) })).toBeVisible()
  await expect(nodes.locator('tbody tr').first().locator('td').nth(3)).toHaveText(/^[+-]?\d+(\.\d)? s$/)
  await page.getByRole('button', { name: 'Gezondheid sluiten' }).click()
})

test('huisstijl: accentkleur uit het palet, live en na herladen', async () => {
  // Plugins Huisstijl en Loginscherm (Jonas, 2026-12-07).
  await menu('Instellingen', 'Huisstijl')
  const win = page.getByRole('dialog', { name: 'huisstijl' })
  await expect(win.getByLabel('Plugin Huisstijl')).toBeChecked()
  await expect(win.getByLabel('Plugin Loginscherm')).toBeChecked()
  await expect(win.getByLabel('Plugin Widgets')).toBeChecked()
  await expect(win.getByLabel('Plugin Live status')).toBeChecked()
  await expect(win.getByLabel('Plugin Webzoeken')).toBeChecked()
  await expect(win.getByLabel('Plugin Tegels per groep')).toBeChecked()
  await expect(win.getByLabel('Plugin Iconen raden')).toBeChecked()
  await expect(win.getByLabel('Plugin App installeren')).toBeChecked()
  await expect(win.getByLabel('Plugin Cloud-apps')).toBeChecked()
  await expect(win.getByLabel('Plugin Zoeken')).toBeChecked()
  await expect(win.getByLabel('Plugin Meldingen (ntfy)')).toBeChecked()
  await expect(win.getByLabel('Plugin Blootstelling WAN')).toBeChecked()
  await expect(win.getByLabel('Plugin IP-reputatie')).toBeChecked()
  await expect(win.getByLabel('Plugin CVE-radar')).toBeChecked()
  await expect(win.getByLabel('Plugin Dreigingsfeeds')).toBeChecked()
  await expect(win.getByLabel('Plugin Certificaten en domein')).toBeChecked()
  await expect(win.getByLabel('Plugin Actieve bans')).toBeChecked()
  await expect(win.getByLabel('Plugin API-sleutels en verbruik')).toBeChecked()
  const accent = () => page.evaluate(() => getComputedStyle(document.body).getPropertyValue('--accent').trim())
  await win.getByRole('button', { name: 'kleur #1e90ff' }).click()
  // Live voorbeeld: meteen op het dashboard, nog niet bewaard.
  await expect.poll(accent).toBe('30, 144, 255')
  await expect(win.getByLabel('R (0-255)')).toHaveValue('30')
  await win.getByLabel('naam (titel van het tabblad en het loginscherm)').fill('Jonas lab')
  await win.getByRole('button', { name: 'opslaan' }).click()
  await expect(win.getByText('Opgeslagen.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.reload()
  await expect.poll(accent).toBe('30, 144, 255')
  await expect(page).toHaveTitle('Jonas lab')
  // Terug naar de gewone kleur, zodat de andere tests niets merken.
  await menu('Instellingen', 'Huisstijl')
  await win.getByRole('button', { name: 'gewone kleur' }).click()
  await expect(win.getByText('Terug naar de gewone kleur.')).toBeVisible()
  await expect.poll(accent).not.toBe('30, 144, 255')
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('widgets: kaartjes kiezen en de rij bovenaan', async () => {
  // Plugin Widgets (Jonas, 2026-12-07).
  await menu('Instellingen', 'Widgets')
  const win = page.getByRole('dialog', { name: 'widgets' })
  for (const k of ['ClusterForge', 'Zabbix', 'NAS', 'Weer', 'Agenda']) await win.getByLabel(`Widget ${k}`).uncheck()
  await expect(win.getByLabel('Widget Back-ups')).toBeChecked()
  await win.getByRole('button', { name: 'Opslaan' }).click()
  await expect(win.getByText('Opgeslagen.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  // Hier is niets ingesteld (geen Proxmox of PBS): de rij toont dan niets. Met een antwoord zoals bij Jonas wel.
  const rij = page.getByRole('region', { name: 'Widgets' })
  await expect(rij).toHaveCount(0)
  await page.route('**/api/widgetrij', (r) => r.fulfill({ json: { items: [
    { key: 'backups', title: 'Back-ups', level: 'warn', text: '9 van 10 in orde', rows: [{ t: 'nas', s: 'geen back-up', level: 'warn' }] },
    { key: 'zabbix', title: 'Zabbix', level: null, text: 'Geen Zabbix-tegel ingesteld', rows: [], leeg: true }] } }))
  await page.reload()
  await expect(rij.getByText('Back-ups', { exact: true })).toBeVisible()
  await expect(rij.getByText('Zabbix', { exact: true })).toHaveCount(0)
  await rij.getByRole('button', { name: /Back-ups/ }).click()
  await expect(rij.getByText('geen back-up')).toBeVisible()
  await page.unroute('**/api/widgetrij')
  // Terug naar alles, zoals voor de andere tests.
  await menu('Instellingen', 'Widgets')
  for (const k of ['ClusterForge', 'Zabbix', 'NAS', 'Weer', 'Agenda']) await win.getByLabel(`Widget ${k}`).check()
  await win.getByRole('button', { name: 'Opslaan' }).click()
  await expect(win.getByText('Opgeslagen.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('webzoeken: eigen zoekbalk opent de zoekmachine in een nieuw tabblad', async () => {
  await zonderZoeken()
  const veld = page.getByRole('searchbox', { name: 'Webzoekbalk' })
  await expect(veld).toBeVisible()
  await expect(veld).toHaveAttribute('placeholder', /DuckDuckGo/)
  await page.evaluate(() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null } })
  await veld.fill('proxmox backup')
  await veld.press('Enter')
  expect(await page.evaluate(() => window.__opened)).toEqual(['https://duckduckgo.com/?q=proxmox%20backup'])
  await expect(veld).toHaveValue('')
  await metZoeken()
})

test('ntfy: centrale server, minimale prioriteit en testmelding', async () => {
  // Plugin ntfy (Jonas, 2026-12-08): de centrale ntfy van ClusterForge, topic homepage. Sinds het centrale
  // meldingsysteem (#445) gaan de prioriteiten 2 t/m 4.
  await page.goto('/?open=ntfy')
  const win = page.getByRole('dialog', { name: 'ntfy' })
  await expect(win.locator('#nt-url')).toHaveAttribute('placeholder', 'http://192.168.40.11')
  await expect(win.locator('#nt-topic')).toHaveValue('homepage')
  await win.locator('#nt-prio').selectOption('4')
  await win.getByRole('button', { name: 'Bewaren' }).click()
  await expect(win.getByText('Bewaard.')).toBeVisible()
  await expect(win.locator('#nt-prio')).toHaveValue('4')
  await expect(win.getByRole('button', { name: 'Testmelding sturen' })).toBeEnabled()
  await win.locator('#nt-prio').selectOption('3')
  await win.getByRole('button', { name: 'Bewaren' }).click()
  await expect(win.getByText('Bewaard.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
})

test('blootstelling WAN: poorten en CVE\'s, verouderd als InternetDB faalt', async () => {
  // Plugin Blootstelling WAN (Jonas, 2026-12-08). InternetDB is hier niet bereikbaar: het antwoord nagebootst.
  await page.route('**/api/wan', (r) => r.fulfill({ json: { ip: '203.0.113.7', ip_bron: 'publiek IP (Netwerk)',
    ts: new Date(Date.now() - 3 * 864e5).toISOString(), verouderd: true, fout: 'niet bereikbaar (firewall of DNS?)', fout_ts: new Date().toISOString(),
    instellingen: { ip: '', melden: true },
    data: { ip: '203.0.113.7', ports: [22, 443, 8080], vulns: ['CVE-2024-6387'], tags: [], cpes: [], hostnames: [],
      cves: [{ id: 'CVE-2024-6387', url: 'https://nvd.nist.gov/vuln/detail/CVE-2024-6387' }],
      wijziging: { poorten_nieuw: [8080], poorten_dicht: [], cves_nieuw: ['CVE-2024-6387'] } } } }))
  await page.goto('/?open=wan')
  const win = page.getByRole('dialog', { name: 'blootstelling WAN' })
  await expect(win.getByText('203.0.113.7')).toBeVisible()
  await expect(win.getByText('verouderd', { exact: true })).toBeVisible()
  await expect(win.locator('.chip.new')).toHaveText('8080')
  await expect(win.getByRole('link', { name: 'CVE-2024-6387' })).toHaveAttribute('href', /nvd\.nist\.gov/)
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/wan')
})

test('IP-reputatie: een IP in het zoekveld, drie bronnen en het quotum', async () => {
  // Plugin IP-reputatie (Jonas, 2026-12-08). De bronnen zelf zijn hier niet bereikbaar: het antwoord nagebootst.
  await page.route('**/api/ipreputatie?**', (r) => r.fulfill({ json: { ip: '45.1.2.3', oordeel: 'kwaadaardig',
    quotum: { crowdsec: { gebruikt: 3, quotum: 30, per: 'maand', over: 27, geldig: true }, abuseipdb: { gebruikt: 5, quotum: 1000, per: 'dag', over: 995, geldig: true },
      greynoise: { gebruikt: 2, quotum: null, per: 'dag', over: null, geldig: true } },
    bronnen: [
      { bron: 'crowdsec', naam: 'CrowdSec CTI', data: { oordeel: 'kwaadaardig', score: 'malicious, score 4/5', details: ['SSH Bruteforce'], link: 'https://app.crowdsec.net/cti/45.1.2.3' }, verouderd: false, fout: null },
      { bron: 'abuseipdb', naam: 'AbuseIPDB', data: { oordeel: 'kwaadaardig', score: '87% kans op misbruik', details: [], link: 'https://www.abuseipdb.com/check/45.1.2.3' }, verouderd: false, fout: null },
      { bron: 'greynoise', naam: 'GreyNoise', data: null, verouderd: false, fout: 'quotum op (429)' }] } }))
  await page.getByLabel('Zoeken').fill('45.1.2.3')
  await page.locator('.results').getByRole('button', { name: /reputatie/ }).click()
  const win = page.getByRole('dialog', { name: 'IP-reputatie' })
  await expect(win.getByText('45.1.2.3: kwaadaardig')).toBeVisible()
  await expect(win.getByText('87% kans op misbruik')).toBeVisible()
  await expect(win.getByText('quotum op (429)')).toBeVisible()
  await expect(win.getByText(/3\/30 per maand, nog 27/)).toBeVisible()
  // Een privé-adres biedt geen reputatie aan.
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.getByLabel('Zoeken').fill('192.168.1.10')
  await expect(page.locator('.results').getByRole('button', { name: /reputatie/ })).toHaveCount(0)
  await page.getByLabel('Zoeken').fill('')
  await page.unroute('**/api/ipreputatie?**')
})

test('CVE-radar: actief misbruikte lekken voor je merken, met EPSS en NVD', async () => {
  // Plugin CVE-radar (Jonas, 2026-12-08). CISA en FIRST zijn hier niet bereikbaar: het antwoord nagebootst.
  const today = new Date().toISOString().slice(0, 10)
  await page.route('**/api/cveradar', (r) => r.fulfill({ json: { ts: new Date().toISOString(), verouderd: false, fout: null,
    instellingen: { merken: ['OpenSSH', 'Proxmox'], melden: true },
    data: { totaal: 1300, catalogus: '2026.12.08', epss_fout: null, nieuw: ['CVE-2024-6387'], merken: ['OpenSSH', 'Proxmox'], rijen: [
      { cve: 'CVE-2024-6387', merk: 'OpenSSH', leverancier: 'OpenBSD', product: 'OpenSSH', naam: 'regreSSHion', toegevoegd: today, deadline: '',
        uitleg: '', actie: '', ransomware: false, epss: 0.9731, percentiel: 0.999, url: 'https://nvd.nist.gov/vuln/detail/CVE-2024-6387' },
      { cve: 'CVE-2019-0001', merk: 'Proxmox', leverancier: 'Proxmox', product: 'VE', naam: 'oud', toegevoegd: '2019-01-01', deadline: '',
        uitleg: '', actie: '', ransomware: true, url: 'https://nvd.nist.gov/vuln/detail/CVE-2019-0001' }] } } }))
  await page.goto('/?open=cveradar')
  const win = page.getByRole('dialog', { name: 'CVE-radar' })
  await expect(win.getByRole('link', { name: 'CVE-2024-6387' })).toHaveAttribute('href', /nvd\.nist\.gov/)
  await expect(win.getByText('EPSS 97.3%')).toBeVisible()
  await expect(win.getByRole('link', { name: 'CVE-2019-0001' })).toHaveCount(0)
  await win.getByLabel('periode').selectOption('0')
  await expect(win.getByRole('link', { name: 'CVE-2019-0001' })).toBeVisible()
  await expect(win.getByText('ransomware')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/cveradar')
})

test('dreigingsfeeds: tellers per feed en je eigen IP op een lijst', async () => {
  // Plugin Dreigingsfeeds (Jonas, 2026-12-08). De feeds zijn hier niet bereikbaar: het antwoord nagebootst.
  const now = new Date().toISOString()
  const feed = (f, naam, data, extra = {}) => ({ feed: f, naam, uitleg: '', aan: true, sleutel_nodig: false, data, ts: now, verouderd: false, fout: null, fout_ts: null, ...extra })
  await page.route('**/api/dreiging', (r) => r.fulfill({ json: { wan: '203.0.113.9', instellingen: { feeds: ['threatfox', 'spamhaus', 'tor'], melden: true, abusech_key: '' },
    feeds: [feed('threatfox', 'ThreatFox', null, { fout: 'geen Auth-Key van abuse.ch ingesteld' }),
      feed('spamhaus', 'Spamhaus DROP', { aantal: 1234, wan_erop: true }),
      feed('tor', 'Tor-exits', { aantal: 1500, wan_erop: false }, { verouderd: true })] } }))
  await page.goto('/?open=dreiging')
  const win = page.getByRole('dialog', { name: 'dreigingsfeeds' })
  await expect(win.getByText('Je publieke IP staat op deze lijst.')).toBeVisible()
  await expect(win.getByText('geen Auth-Key van abuse.ch ingesteld')).toBeVisible()
  await expect(win.getByText('1.234')).toBeVisible()
  await expect(win.getByText('verouderd')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/dreiging')
})

test('certificaten en domein: CT-logs, onbekende uitgever en vervaldatum', async () => {
  // Plugin Certificaten en domein (Jonas, 2026-12-08). crt.sh is hier niet bereikbaar: het antwoord nagebootst.
  const c = (id, naam, uitgever) => ({ id, naam, uitgever, vanaf: '2026-12-01', tot: '2027-03-01', url: `https://crt.sh/?id=${id}` })
  await page.route('**/api/certdomein', (r) => r.fulfill({ json: { instellingen: { domeinen: ['example.com'], uitgevers: ["Let's Encrypt"], melden: true },
    domeinen: [{ domein: 'example.com', ts: new Date().toISOString(), verouderd: false, fout: null, fout_ts: null,
      rdap: { expires: '2027-05-01', days_left: 144, registrar: 'Registrar BV', nameservers: [], source: 'rdap', error: null },
      data: { aantal: 2, aantal_namen: 3, namen: [], uitgevers: [{ naam: "Let's Encrypt", n: 1 }, { naam: 'Rare CA', n: 1 }],
        nieuwste: [c(1, 'example.com', "Let's Encrypt"), c(2, 'vpn.example.com', 'Rare CA')], vreemd: [c(2, 'vpn.example.com', 'Rare CA')],
        eerst_verloopt: c(1, 'example.com', "Let's Encrypt") } }] } }))
  await page.goto('/?open=certdomein')
  const win = page.getByRole('dialog', { name: 'certificaten en domein' })
  await expect(win.getByText('Onbekende uitgever:')).toBeVisible()
  await expect(win.locator('.lst.bad').getByRole('link', { name: 'vpn.example.com' })).toHaveAttribute('href', 'https://crt.sh/?id=2')
  await expect(win.getByText(/op 2027-05-01 \(over 144 dagen\)/)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/certdomein')
})

test('actieve bans: telling uit de CrowdSec LAPI', async () => {
  // Plugin Actieve bans (Jonas, 2026-12-08). De LAPI is hier niet bereikbaar: het antwoord nagebootst.
  await page.route('**/api/bans', (r) => r.fulfill({ json: { ts: new Date().toISOString(), verouderd: false, fout: null, fout_ts: null,
    instellingen: { lapi: 'http://192.168.1.50:8080', bouncer_key: '••••4242' },
    data: { aantal: 15234, bans: 15230, eigen: 12, types: {}, landen: [],
      herkomst: [{ naam: 'community', key: 'CAPI', n: 15222 }, { naam: 'eigen detectie', key: 'crowdsec', n: 12 }],
      scenarios: [{ naam: 'http-probing', n: 9 }], nieuwste: [{ waarde: '45.1.2.3', scope: 'Ip', scenario: 'crowdsecurity/http-probing', duur: '3h', type: 'ban' }] } } }))
  await page.goto('/?open=bans')
  const win = page.getByRole('dialog', { name: 'actieve bans' })
  await expect(win.getByText('15.230')).toBeVisible()
  await expect(win.getByText('http-probing', { exact: false }).first()).toBeVisible()
  await expect(win.getByText('(••••4242)')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/bans')
})

test('api-sleutels: gemaskeerd, geldig en verbruik tegenover het quotum', async () => {
  // Plugin API-sleutels en verbruik (Jonas, 2026-12-08). Het overzicht nagebootst: de diensten zijn hier niet gebruikt.
  await page.route('**/api/sleutels', (r) => r.fulfill({ json: {
    diensten: [
      { dienst: 'abuseipdb', naam: 'AbuseIPDB', plugin: 'ipreputatie', plugin_naam: 'IP-reputatie', aan: true, sleutel: '••••5678',
        sleutel_nodig: true, sleutel_mogelijk: true, geldig: true, vandaag: 9, maand: 40, quotum: 10, per: 'dag', gebruikt: 9, over: 1,
        limiet: {}, laatst: new Date().toISOString(), laatst_ok: new Date().toISOString(), fout: null, status: 'ok' },
      { dienst: 'crowdsec-cti', naam: 'CrowdSec CTI', plugin: 'ipreputatie', plugin_naam: 'IP-reputatie', aan: true, sleutel: '••••1234',
        sleutel_nodig: true, sleutel_mogelijk: true, geldig: false, vandaag: 1, maand: 1, quotum: 30, per: 'maand', gebruikt: 1, over: 29,
        limiet: {}, laatst: new Date().toISOString(), laatst_ok: null, fout: 'sleutel geweigerd (403)', status: 'geweigerd' }],
    brave: null,
    apis: [{ id: 1, naam: 'Cloudflare', soort: 'cloudflared', categorie: 'cloud', sleutels: [{ naam: 'token', masker: '••••abcd' }],
      geldig: true, verloopt: new Date(Date.now() + 200 * 86400000).toISOString(), nooit: false, fout: null, tokens: [], gecontroleerd: null }],
    extra: {}, instellingen: { opensubtitles_url: '', brevo_quotum: 300, anthropic_budget_usd: 0, crowdsec_gedeeld: true, brevo_key: '', tmdb_key: '', anthropic_admin_key: '' },
    per_app: [
      { app: 'homepage', diensten: [{ id: 'brevo', naam: 'Brevo SMTP', apps: ['Mailrelay', 'homepage'], sleutel_soort: 'ja', status: 'niet ingesteld', tekst: 'sleutel of adres nog niet ingesteld', sleutel: '' }] },
      { app: 'media', diensten: [{ id: 'opensubtitles', naam: 'OpenSubtitles', apps: ['media'], sleutel_soort: 'ja (in media)', status: 'ok',
        tekst: 'nog 15 downloads vandaag', gebruikt: 5, quotum: 20, per: 'dag', over: 15 }] }] } }))
  await page.goto('/?open=sleutels')
  const win = page.getByRole('dialog', { name: 'api-sleutels en verbruik' })
  // Cloudservices per app (8/12): eerst per app, met "niet ingesteld" zonder sleutel.
  await expect(win.getByRole('heading', { name: /^media/ })).toBeVisible()
  await expect(win.getByText('nog 15 downloads vandaag')).toBeVisible()
  await expect(win.getByText('5 / 20 per dag')).toBeVisible()
  await expect(win.getByText('niet ingesteld', { exact: true })).toBeVisible()
  await win.getByRole('tab', { name: 'Instellingen' }).click()
  await expect(win.getByText('Brevo API-sleutel (niet ingesteld)')).toBeVisible()
  await win.getByRole('tab', { name: 'Details' }).click()
  await expect(win.getByText('9 / 10 per dag')).toBeVisible()
  await expect(win.getByText('••••5678')).toBeVisible()
  await expect(win.getByText('geweigerd', { exact: true })).toBeVisible()
  await expect(win.getByText('••••abcd')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/sleutels')
})

test('zoeken: Whoogle in de homepage, resultaten in een eigen venster', async () => {
  // Plugin Zoeken (Jonas, 2026-12-07). De zoekmachines zelf zijn hier niet bereikbaar: hun antwoord nagebootst.
  await page.route('**/api/zoeken?**', (r) => r.fulfill({ json: { q: 'proxmox', pagina: 1, ms: 120, bronnen: [
    { bron: 'duckduckgo', naam: 'DuckDuckGo', ok: true, n: 2, ms: 100 },
    { bron: 'google', naam: 'Google', ok: false, n: 0, fout: 'geen resultaten (Google vraagt JavaScript)' }],
  results: [{ url: 'https://www.proxmox.com/en/', title: 'Proxmox VE', snippet: 'Virtualisatie', host: 'proxmox.com', bronnen: ['duckduckgo'] },
    { url: 'https://pve.proxmox.com/wiki', title: 'Proxmox wiki', snippet: '', host: 'pve.proxmox.com', bronnen: ['duckduckgo'] }] } }))
  const veld = page.getByRole('searchbox', { name: 'Webzoekbalk' })
  await veld.fill('proxmox')
  await veld.press('Enter')
  const win = page.getByRole('dialog', { name: 'zoeken' })
  await expect(win.getByRole('link', { name: /Proxmox VE/ })).toHaveAttribute('rel', /noreferrer/)
  await expect(win.getByText('Google: geen resultaten')).toBeVisible()
  await expect(win.getByLabel('Zoekterm')).toHaveValue('proxmox')
  // Bronnen kiezen: het venster zelf.
  await win.getByRole('button', { name: '⚙' }).click()
  await expect(win.getByLabel('Bron DuckDuckGo')).toBeChecked()
  await expect(win.getByLabel('Bron Bing')).not.toBeChecked()
  await expect(win.getByLabel('terugvallen op Bing/Mojeek')).toBeChecked()
  // Jonas 7/12: een botcontrole van DuckDuckGo is geen firewallprobleem.
  await page.unroute('**/api/zoeken?**')
  await page.route('**/api/zoeken?**', (r) => r.fulfill({ json: { q: 'pbs', pagina: 1, ms: 90, results: [], bronnen: [
    { bron: 'duckduckgo', naam: 'DuckDuckGo', ok: false, n: 0, fout: 'DuckDuckGo weigert zoekopdrachten van deze server (botcontrole)', geblokkeerd: true },
    { bron: 'bing', naam: 'Bing', ok: false, n: 0, reserve: true, fout: 'Bing vraagt een controle', geblokkeerd: true }] } }))
  await win.getByLabel('Zoekterm').fill('pbs')
  await win.getByLabel('Zoekterm').press('Enter')
  await expect(win.getByText(/weigeren zoekopdrachten van deze server/)).toBeVisible()
  await expect(win.getByText('Bing (reserve)')).toBeVisible()
  await expect(win.getByText(/firewall/)).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(win).toHaveCount(0)
  await page.unroute('**/api/zoeken?**')
})

test('fabrieksreset: back-up, WIS ALLES, en opnieuw een account', async () => {
  await menu('Instellingen', 'Fabrieksreset')
  const win = page.getByRole('dialog', { name: 'fabrieksreset' })
  await expect(win.getByText('Wat weg gaat')).toBeVisible()
  const wis = win.getByRole('button', { name: 'Alles wissen' })
  await expect(wis).toBeDisabled()
  const [dl] = await Promise.all([page.waitForEvent('download'), win.getByRole('button', { name: 'Volledige back-up downloaden' }).click()])
  expect(dl.suggestedFilename()).toMatch(/^homepage-voor-reset-.*\.dump$/)
  expect(readFileSync(await dl.path()).subarray(0, 5).toString()).toBe('PGDMP')
  await win.locator('#fr-zin').fill('wis alles')
  await wis.click()
  await bevestig('Alles wissen')
  await confirm2fa(page.locator('#t'))
  await expect(page.locator('#t')).toHaveValue(TOKEN)
  await expect(page.getByText('Fabrieksreset klaar')).toBeVisible()
  await expect(page.locator('html')).not.toHaveClass(/\bwall\b/)
  await page.fill('#u', 'opnieuw')
  await page.fill('#p', PASS)
  await page.fill('#p2', PASS)
  await page.getByRole('button', { name: 'Account aanmaken' }).click()
  secret = (await page.locator('#s').textContent()).trim()
  const { code, at } = await freshCode(secret)
  usedStep = at
  await page.fill('#c', code)
  await page.getByRole('button', { name: 'Activeren' }).click()
  await expect(page.getByRole('heading', { name: 'Nog leeg' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Weergave' })).toBeVisible()
})
