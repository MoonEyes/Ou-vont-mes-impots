import { describe, expect, it } from 'vitest'
import { blocBudget, clesBudget, type Budgets } from '../src/ecrans/commune'

const AGREGATS = ['depenses_totales', 'frais_personnel', 'recettes_fonctionnement', 'impots_locaux', 'concours_etat', 'encours_dette']
const ANNEES = ['2022', '2023', '2024', '2025']
type Collectivite = Budgets['collectivites'][string]
const publier = (eur: Collectivite['eur'], population: Collectivite['population'] = {}): Budgets => ({
  millesime: 'fictif', source: 'source fictive', annees: ANNEES, agregats: AGREGATS,
  collectivites: { test: { nom: 'Collectivité fictive', population, eur } },
})
const rendre = (b: Budgets) => ({
  budget: blocBudget(b, b.collectivites.test, 'Budget test', true, 'commune'),
  cles: clesBudget(b, b.collectivites.test),
})
const ancienne = [1200, 600, 800, 200, 150, 300]

describe('budget local : millésime effectivement publié', () => {
  it('un total absent en 2025 ne masque pas celui de 2023 ni ne mélange les agrégats', () => {
    const { budget, cles } = rendre(publier({
      '2023': ancienne, '2025': [null, 9999, 9999, 9999, 8888, 7777],
    }, { '2023': 12, '2025': 2 }))
    expect(budget).toContain('Exercice 2025 : total des dépenses non publié.')
    expect(budget).toContain('Les chiffres présentés concernent l’exercice 2023.')
    expect(budget).toContain('de dépenses en 2023, soit 100 € par habitant')
    expect(budget).not.toContain('Donnée non disponible')
    expect(budget).toContain('150 €')
    expect(cles).toContain('100 €')
    expect(cles).toContain('versés par l’État en 2023')
    expect(cles).toContain('de dette en cours en 2023')
    expect(budget + cles).not.toMatch(/9[\s\u202f]?999|8[\s\u202f]?888|7[\s\u202f]?777/)
    expect(budget + cles).not.toContain('dépensés par habitant en 2025')
  })

  it('signale tous les exercices postérieurs partiels sans les prendre pour des zéros', () => {
    const { budget } = rendre(publier({
      '2022': ancienne, '2023': [null, 50], '2024': [], '2025': [null, 20],
    }))
    expect(budget).toContain('Exercices 2025, 2024, 2023 : total des dépenses non publié.')
    expect(budget).toContain('de dépenses en 2022')
  })

  it('préfère le dernier total réellement publié et sa population', () => {
    const { budget, cles } = rendre(publier({
      '2023': ancienne, '2025': [2400, 1200, 1600, 400, 700, 500],
    }, { '2023': 1, '2025': 24 }))
    expect(budget).toContain('de dépenses en 2025, soit 100 € par habitant')
    expect(budget).not.toContain('total des dépenses non publié')
    expect(cles).toContain('versés par l’État en 2025')
    expect(cles).not.toContain('2023')
  })

  it('choisit les exercices par année même si leur ordre est inhabituel', () => {
    const b = publier({ '2023': ancienne, '2024': [2400, 1200], '2025': [null, 9999] })
    b.annees = ['2025', '2023', '2024', '2022']
    const { budget } = rendre(b)
    expect(budget).toContain('de dépenses en 2024')
    expect(budget).toContain('Exercice 2025 : total des dépenses non publié.')
    expect(budget).not.toMatch(/9[\s\u202f]?999/)
  })

  it('ne prétend pas présent un exercice qui n’a aucune ligne pour cette collectivité', () => {
    const { budget } = rendre(publier({ '2023': ancienne }))
    expect(budget).toContain('de dépenses en 2023')
    expect(budget).not.toContain('Exercice 2025')
  })

  it('aucun total publié : le dit, ne construit ni carte ni ratio fictifs', () => {
    const { budget, cles } = rendre(publier({ '2025': [null, 50, null, null, 77] }, { '2025': 2 }))
    expect(budget).toContain('total des dépenses non publié')
    expect(budget).toContain('Donnée non disponible')
    expect(budget).not.toContain('77 €')
    expect(budget).not.toContain('Sur 100 € dépensés')
    expect(cles).toBe('')
  })

  it('zéro publié récent : affiche le zéro, ne reprend pas un ancien total et ne divise pas par zéro', () => {
    const { budget, cles } = rendre(publier({ '2023': ancienne, '2025': [0, 50, 0, 0, 0, 0] }, { '2025': 8 }))
    expect(budget).toContain('de dépenses en 2025, soit 0 € par habitant')
    expect(budget).toContain('Répartition sur 100 € non calculable : le total des dépenses est nul.')
    expect(budget).not.toContain('Sur 100 € dépensés')
    expect(budget).not.toContain('sur 100 € de recettes')
    expect(budget).not.toContain('non publié')
    expect(budget + cles).not.toMatch(/NaN|Infinity|∞/)
    expect(cles).toContain('0 €')
  })

  it('un zéro antérieur publié reste un montant, même si le dernier exercice est partiel', () => {
    const { budget, cles } = rendre(publier({ '2023': [0], '2025': [null, 70] }, { '2023': 5 }))
    expect(budget).toContain('de dépenses en 2023, soit 0 € par habitant')
    expect(budget).toContain('Exercice 2025 : total des dépenses non publié')
    expect(cles).toContain('dépensés par habitant en 2023')
  })

  it('une valeur négative publiée garde son signe sans répartition sur 100 €', () => {
    const { budget, cles } = rendre(publier({ '2025': [-20, -5] }, { '2025': 2 }))
    expect(budget).toContain('de dépenses en 2025')
    expect(budget).toContain('le total des dépenses est négatif')
    expect(budget).not.toContain('Sur 100 € dépensés')
    expect(budget + cles).not.toMatch(/NaN|Infinity|∞/)
  })

  it.each([undefined, 0, -1, NaN])('population de l’exercice absente ou invalide (%s) : pas d’autre année', (pop) => {
    const { budget, cles } = rendre(publier({
      '2023': ancienne, '2025': [2400, 1200, 1600, 400, 700, 500],
    }, pop === undefined ? { '2023': 12 } : { '2023': 12, '2025': pop }))
    expect(budget).toContain('de dépenses en 2025.')
    expect(budget + cles).not.toContain('par habitant')
    expect(budget + cles).not.toMatch(/NaN|Infinity|∞/)
  })

  it.each([null, 0, -100])('recettes de fonctionnement non disponibles ou non positives (%s) : pas de ratio, montants connus conservés', (recettes) => {
    const { budget } = rendre(publier({ '2023': ancienne, '2025': [2400, 1200, recettes, 400, 700, 500] }))
    expect(budget).toContain('Impôts locaux perçus : 400 €')
    expect(budget).toContain('Versé par l’État (dotations, compensations) : 700 €')
    expect(budget).not.toContain('sur 100 € de recettes de fonctionnement')
    expect(budget).not.toMatch(/NaN|Infinity|∞/)
  })

  it.each([NaN, Infinity, -Infinity])('total non fini (%s) : pas de montant inventé', (total) => {
    const { budget, cles } = rendre(publier({ '2023': ancienne, '2025': [total, 400] }))
    expect(budget).toContain('de dépenses en 2023')
    expect(budget + cles).not.toMatch(/NaN|Infinity|∞/)
  })

  it('conserve les libellés accessibles du bloc des chiffres clés', () => {
    const { cles } = rendre(publier({ '2025': ancienne }, { '2025': 12 }))
    expect(cles).toContain('<ul class="cles" aria-label="Chiffres clés de Collectivité fictive">')
  })
})
