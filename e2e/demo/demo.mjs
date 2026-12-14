// Screenshots and a short demo GIF with demo data (python -m app.demo), for the README and the docs.
// Run it through e2e/demo/run.sh, which starts an empty API with demo data and the frontend first.
//   HOMEPAGE_URL   frontend (default http://127.0.0.1:4173)
//   SETUP_TOKEN    setup token of that API (default demo-setup-token)
//   OUT            output folder (default docs/assets/screenshots)
import { chromium } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { mkdirSync, readdirSync, renameSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { freshCode } from '../tests/totp.js'

const BASE = process.env.HOMEPAGE_URL || 'http://127.0.0.1:4173'
const TOKEN = process.env.SETUP_TOKEN || 'demo-setup-token'
const OUT = resolve(process.env.OUT || new URL('../../docs/assets/screenshots', import.meta.url).pathname)
const H = { 'X-Requested-With': 'homepage' }
const VIEW = { width: 1440, height: 900 }
mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch(process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {})

// The first account (with 2FA), through the API: the screenshots start logged in.
const setup = await browser.newContext({ baseURL: BASE })
let r = await setup.request.post('/api/auth/setup', { headers: H,
  data: { token: TOKEN, username: 'demo', password: 'a-long-demo-password-123' } })
if (!r.ok()) throw new Error(`setup: ${r.status()} ${await r.text()}`)
const { secret } = await (await setup.request.get('/api/auth/totp/enroll', { headers: H })).json()
r = await setup.request.post('/api/auth/totp/enable', { headers: H, data: { code: (await freshCode(secret)).code } })
if (!r.ok()) throw new Error(`totp: ${r.status()} ${await r.text()}`)
const storageState = await setup.storageState()
await setup.close()

const pause = (ms) => new Promise((res) => setTimeout(res, ms))

async function open(ctx) {
  const page = await ctx.newPage()
  await page.goto('/')
  await page.locator('.tile').first().waitFor()
  await pause(1500)
  // The Attention strip warns about the demo setup itself (no worker, backup inside the container): hide it.
  const hide = page.locator('.attn button.x')
  if (await hide.isVisible()) await hide.click()
  await pause(300)
  return page
}

// 1. Screenshots at 2x for the README, each window on a fresh page.
{
  const ctx = await browser.newContext({ baseURL: BASE, viewport: VIEW, deviceScaleFactor: 2, storageState,
    reducedMotion: 'reduce', colorScheme: 'dark' })
  const infra = (name) => async (page) => {
    await page.getByRole('button', { name: /^Infrastructure/ }).click()
    await page.getByRole('menuitem', { name }).click()
  }
  const shots = {
    'dashboard.png': null,
    'attention.png': (page) => page.locator('button[title^="Attention:"]').first().click(),
    // Health opens on the tab with a problem (the demo has no worker); the disks tab is the one to show.
    'disk-health.png': async (page) => {
      await infra(/^Health/)(page)
      await page.getByRole('tab', { name: /^(schijven|disks)/ }).first().click()
    },
    'timeline.png': infra(/^Timeline/),
    'cve-radar.png': infra(/^CVE radar/),
  }
  for (const [file, go] of Object.entries(shots)) {
    const page = await open(ctx)
    if (go) { await go(page); await pause(2000) }
    await page.screenshot({ path: join(OUT, file) })
    await page.close()
  }
  await ctx.close()
}

// 2. A short tour as video, turned into a GIF with ffmpeg.
{
  const tmp = join(OUT, '.video')
  rmSync(tmp, { recursive: true, force: true })
  const ctx = await browser.newContext({ baseURL: BASE, viewport: VIEW, storageState, colorScheme: 'dark',
    recordVideo: { dir: tmp, size: VIEW } })
  const page = await open(ctx)
  await pause(1000)
  for (const name of ['Jellyfin', 'Proxmox', 'Home Assistant', 'Nextcloud']) {
    await page.locator('.tile', { hasText: name }).first().hover()
    await pause(700)
  }
  await page.getByRole('button', { name: /^Lab/ }).click()
  await pause(2200)
  await page.getByRole('button', { name: /^problems only/ }).click()
  await pause(2200)
  await page.getByRole('button', { name: /^problems only/ }).click()
  await page.getByRole('button', { name: /^Home/ }).first().click()
  await pause(800)
  await page.getByRole('searchbox', { name: 'Search', exact: true }).click()
  await page.keyboard.type('#critical', { delay: 140 })
  await pause(2200)
  await page.keyboard.press('Escape')
  await pause(1500)
  await ctx.close()
  const webm = readdirSync(tmp).find((f) => f.endsWith('.webm'))
  renameSync(join(tmp, webm), join(OUT, 'demo.webm'))
  rmSync(tmp, { recursive: true, force: true })
  try {
    execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-ss', '1', '-i', join(OUT, 'demo.webm'), '-vf',
      'fps=8,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];' +
      '[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle', join(OUT, 'demo.gif')])
    rmSync(join(OUT, 'demo.webm'))
  } catch (e) {
    console.warn(`ffmpeg failed, kept demo.webm: ${e.message}`)
  }
}

await browser.close()
console.log(`screenshots in ${OUT}`)
