// Ronde 34 nr. 4: de frontendtests alsof het TIJDREIS_DAGEN (standaard 400) dagen later is, om vaste datums te
// vinden die aflopen. Gebruik: npm run test:tijdreis. Alleen new Date() zonder argumenten en Date.now() verschuiven;
// een datum uit tekst of getallen blijft wat hij is.
const shift = Number(process.env.TIJDREIS_DAGEN || 400) * 86400000
const Real = Date
class Later extends Real {
  constructor(...a) {
    if (a.length === 0) super(Real.now() + shift)
    else super(...a)
  }

  static now() { return Real.now() + shift }
}
globalThis.Date = Later
