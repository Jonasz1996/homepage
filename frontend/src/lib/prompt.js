// De terminaltitel van elke kaart en elk venster ("root@homepage:~#"): de eerste naam van het adres waarop het dashboard
// open staat (homepage.example.com → homepage), of "homepage" op een IP-adres. Niets vast in de code.
export function promptFor(hostname) {
  const h = String(hostname || '').toLowerCase()
  const first = /^[0-9.]+$/.test(h) || h.includes(':') ? '' : h.split('.')[0].replace(/[^a-z0-9-]/g, '').slice(0, 24)
  return `root@${first || 'homepage'}:~#`
}
export const PROMPT = promptFor(typeof location === 'undefined' ? '' : location.hostname)
