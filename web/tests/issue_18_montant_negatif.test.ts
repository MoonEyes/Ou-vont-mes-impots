// Issue #18 : un montant négatif (remboursement, régularisation) n'est jamais dit « moins d'un centime ».
import { describe, expect, it } from 'vitest'
import { blocBudget, type Budgets } from '../src/ecrans/commune'
import { sur100 } from '../src/util'

// Aroz (70028), comptes 2025 publiés par l'OFGL : les impôts locaux sont négatifs.
const AGREGATS = ['depenses_totales', 'frais_personnel', 'recettes_fonctionnement', 'impots_locaux', 'concours_etat']
const budgets: Budgets = {
  millesime: '2025',
  source: 'data.ofgl.fr',
  annees: ['2025'],
  agregats: AGREGATS,
  collectivites: { '70028': { nom: 'Aroz', population: { '2025': 149 }, eur: { '2025': [167868, 34434, 81055, -25407, 35258] } } },
}

describe('montants négatifs (issue #18)', () => {
  it('sur100 : un montant négatif reste négatif, jamais « moins d’un centime »', () => {
    for (const x of [-31.3, -0.5, -0.004]) {
      expect(sur100(x), String(x)).not.toContain('moins d’un centime')
      expect(sur100(x), String(x)).toMatch(/[-−]|négati/)
    }
  })

  it('budget d’une commune aux impôts locaux négatifs : la phrase ne dit pas « moins d’un centime »', () => {
    const html = blocBudget(budgets, budgets.collectivites['70028'], 'Le budget d’Aroz', false)
    const ligne = /<li>Impôts locaux[^<]*<\/li>/.exec(html)?.[0]
    expect(ligne, 'ligne des impôts locaux').toBeDefined()
    expect(ligne).not.toContain('moins d’un centime')
  })
})
