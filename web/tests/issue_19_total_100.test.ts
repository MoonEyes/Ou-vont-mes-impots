// @vitest-environment happy-dom
// Issue #19 : les montants « sur 100 € dépensés » d'un bloc de budget totalisent 100 (à l'arrondi près). Les postes
// listés ne couvrent pas toutes les dépenses : le reste doit apparaître (ligne « Autres » ou équivalent).
import { describe, expect, it } from 'vitest'
import { blocBudget, type Budgets } from '../src/ecrans/commune'

// Comptes 2025 publiés par l'OFGL, en euros : Nantes (44109) et Lyon (69123).
const AGREGATS = [
  'depenses_totales',
  'frais_personnel',
  'achats_charges_externes',
  'depenses_intervention',
  'charges_financieres',
  'depenses_equipement',
  'remboursement_dette',
]
const VILLES: [string, number[]][] = [
  ['Nantes', [598993966, 241271493, 103451772, 103591554, 6986673, 98992577, 30668854]],
  ['Lyon', [932925815, 425608092, 152904541, 121124078, 5281349, 162458249, 35364761]],
]

/** Montant « sur 100 € » affiché (« 40,3 € », « 0,52 € » ou « 45 centimes »), en euros. */
function euros(texte: string): number {
  const n = Number(/-?[\d,]+/.exec(texte.replace('−', '-'))![0].replace(',', '.'))
  return /centime/.test(texte) ? n / 100 : n
}

describe('budget d’une collectivité, sur 100 € dépensés (issue #19)', () => {
  for (const [nom, valeurs] of VILLES) {
    it(`${nom} : les montants affichés totalisent 100 €`, () => {
      const b: Budgets = { millesime: '2025', source: 'data.ofgl.fr', annees: ['2025'], agregats: AGREGATS, collectivites: {} }
      const html = blocBudget(b, { nom, population: {}, eur: { '2025': valeurs } }, `Le budget de ${nom}`, false)
      const barres = /<ul class="barres"[\s\S]*?<\/ul>/.exec(html)![0]
      const montants = [...barres.matchAll(/<span class="valeur">([^<]*)/g)].map((m) => euros(m[1]))
      expect(montants.length).toBeGreaterThanOrEqual(6)
      const total = montants.reduce((s, x) => s + x, 0)
      expect(Math.abs(total - 100), `total affiché : ${total.toFixed(1)} € sur 100 €`).toBeLessThanOrEqual(0.5)
    })
  }

  it('la ligne « Autres » est calculée par le site : badge et méthode écrits sous les barres (NEUTRALITE, règle 11)', () => {
    const b: Budgets = { millesime: '2025', source: 'data.ofgl.fr', annees: ['2025'], agregats: AGREGATS, collectivites: {} }
    const d = document.createElement('div')
    d.innerHTML = blocBudget(b, { nom: 'Nantes', population: {}, eur: { '2025': VILLES[0][1] } }, 'Le budget de Nantes', false)
    const apres = d.querySelector('ul.barres')!.nextElementSibling!
    expect(apres.querySelector('[data-calcule]'), 'badge « Calculé par le site »').not.toBeNull()
    expect(apres.querySelector('.methode-calcul')?.textContent).toMatch(/total des dépenses moins les postes/)
    expect(apres.textContent).toMatch(/Autres/)
  })
})
