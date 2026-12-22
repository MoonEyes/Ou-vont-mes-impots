// Issue #20 : « Paris 15 » désigne le 15e arrondissement, pas le département du Cantal. Le numéro après Paris, Lyon ou
// Marseille doit trouver l'arrondissement ; après un autre nom, il reste le numéro du département.
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { chercher, type IndexMaCommune } from '../src/ecrans/ma_commune_recherche'

// Lignes reprises de site/data/ma_commune/noms (insee, nom, département, population, codes postaux, type).
const NOMS: Record<string, unknown[]> = {
  p: [
    ['75056', 'Paris', '75', 2103778, '75001 75015 75016 75116', 'commune'],
    ['75056', 'Paris 15e arrondissement', '75', 2103778, '75015', 'arrondissement'],
    ['75056', 'Paris 16e arrondissement', '75', 2103778, '75016 75116', 'arrondissement'],
  ],
  ly: [
    ['69123', 'Lyon', '69', 519127, '69001 69003', 'commune'],
    ['69123', 'Lyon 3e arrondissement', '69', 519127, '69003', 'arrondissement'],
  ],
  ma: [
    ['13055', 'Marseille', '13', 886040, '13001 13008', 'commune'],
    ['13055', 'Marseille 8e arrondissement', '13', 886040, '13008', 'arrondissement'],
  ],
  sainth: [['44162', 'Saint-Herblain', '44', 50561, '44800', 'commune']],
}
const index = { cles_noms: Object.keys(NOMS), prefixes_cp: [], arrondissements: {}, hors_perimetre: { motif: '', territoires: {}, codes_postaux: 0 } } as unknown as IndexMaCommune

beforeAll(() => {
  vi.stubGlobal('fetch', async (url: string) => {
    const cle = /ma_commune\/noms\/(\w+)\.json/.exec(String(url))?.[1]
    if (!cle || !NOMS[cle]) return new Response('introuvable', { status: 404 })
    return new Response(JSON.stringify({ noms: NOMS[cle] }), { status: 200, headers: { 'content-type': 'application/json' } })
  })
})
afterAll(() => {
  vi.unstubAllGlobals()
})

describe('ma commune : nom suivi d’un numéro d’arrondissement (issue #20)', () => {
  for (const [saisie, insee, arrondissement] of [
    ['Paris 15', '75056', '15e arrondissement'],
    ['Paris 16', '75056', '16e arrondissement'],
    ['Lyon 03', '69123', '3e arrondissement'],
    ['Marseille 08', '13055', '8e arrondissement'],
  ]) {
    it(`« ${saisie} » trouve le ${arrondissement}`, async () => {
      const r = await chercher(saisie, index)
      const p = r.propositions[0]
      expect(p, r.message ?? 'aucune proposition').toBeDefined()
      expect(p.insee).toBe(insee)
      expect(`${p.nom} ${p.precision ?? ''}`).toMatch(new RegExp(`(^|\\D)${arrondissement}`))
    })
  }

  it('« Saint-Herblain 44 » : le numéro reste celui du département', async () => {
    const r = await chercher('Saint-Herblain 44', index)
    expect(r.propositions.map((p) => p.insee)).toEqual(['44162'])
  })
})
