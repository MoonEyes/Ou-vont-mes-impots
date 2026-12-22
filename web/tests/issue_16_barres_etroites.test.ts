// Issue #16 : à petit écran, le détail d'une barre (`.barres li > .aide`, colonne automatique de la grille) doit pouvoir
// passer à la ligne. Insécable, un détail long impose sa largeur à la colonne et la grille déborde de l'écran.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const css = readFileSync(join(process.cwd(), 'src', 'styles.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')

/** Contenu des blocs `@media (max-width: 44.99rem)` (accolades équilibrées). */
function blocsPetitEcran(): string[] {
  const out: string[] = []
  for (const m of css.matchAll(/@media \(max-width: 44\.99rem\)\s*\{/g)) {
    const debut = m.index + m[0].length
    let i = debut
    for (let niveau = 1; niveau > 0 && i < css.length; i++) niveau += css[i] === '{' ? 1 : css[i] === '}' ? -1 : 0
    out.push(css.slice(debut, i - 1))
  }
  return out
}

/** Dernière valeur déclarée pour le détail des barres par ces blocs. */
function valeur(propriete: string): string | null {
  let v: string | null = null
  for (const bloc of blocsPetitEcran())
    for (const [, selecteurs, corps] of bloc.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (!selecteurs.split(',').some((s) => /^\.barres (li >? ?)?\.aide$/.test(s.trim()))) continue
      for (const [, x] of corps.matchAll(new RegExp(`(?:^|;)\\s*${propriete}\\s*:\\s*([^;]+)`, 'g'))) v = x.trim()
    }
  return v
}

describe('barres à petit écran (issue #16)', () => {
  it('le détail d’une barre passe à la ligne et n’élargit pas la grille', () => {
    expect(blocsPetitEcran().length).toBeGreaterThan(0)
    expect(valeur('white-space') ?? 'normal', 'white-space de .barres li > .aide').not.toMatch(/^(nowrap|pre)$/)
    for (const p of ['width', 'min-width']) expect(valeur(p) ?? 'auto', `${p} de .barres li > .aide`).not.toBe('max-content')
  })
})
