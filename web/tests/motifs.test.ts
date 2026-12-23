// Un total qui change à la mise à jour peut s'afficher avec une décimale ou des milliers : le prérendu doit passer,
// sinon le site n'est pas republié (issue #14). Une tuile sans chiffre reste refusée.
import { describe, expect, it } from 'vitest'
import { mdCourt } from '../src/composants/caisses'
import { TUILE_ETAT } from './motifs'

const tuile = (texte: string) => `<a data-caisse="etat"><span class="t-chiffre">${texte}</span></a>`

describe('tuile « L’État » de l’accueil', () => {
  it.each([502.963678, 503.5, 1002.4])('chiffre publié %s accepté', (x) => {
    expect(TUILE_ETAT.test(tuile(mdCourt(x)))).toBe(true)
  })
  it.each(['', 'NaN Md€', ' Md€', '503,5'])('« %s » refusé', (texte) => {
    expect(TUILE_ETAT.test(tuile(texte))).toBe(false)
  })
})

describe('tuile « L’État » suivie d’une autre tuile', () => {
  const suivante = '<a data-caisse="secu"><span class="t-chiffre">827,9 Md€</span></a>'
  it.each(['', 'NaN Md€'])('« %s » refusé', (texte) => {
    expect(TUILE_ETAT.test(tuile(texte) + suivante)).toBe(false)
  })
})
