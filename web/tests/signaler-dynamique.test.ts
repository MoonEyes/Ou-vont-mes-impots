// @vitest-environment happy-dom
// Le signalement suit les fichiers réellement chargés après le premier rendu, sans perdre la page courante.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { afficher, type Route } from '../src/routeur'
import { charger, oublierLectures, viderCache } from '../src/donnees'
import { blocSignaler, majSignaler } from '../src/composants/signaler'
import { brancherTerritoire, repliTerritoire } from '../src/ecrans/explorer_territoires'
import { attendre, attendreQue } from './aide-dom'

const json = (contenu: unknown) => new Response(JSON.stringify(contenu), { status: 200 })
const donnees = {
  'data/base-fictive.json': { millesime: '2026' },
  'data/nouvelle-fictive.json': { millesime: 2027 },
  'data/ofgl_complements/sdis.json': {
    millesime: '2025', source: 'Source fictive', annees: ['2025'],
    sdis: { '44': { departement: 'Département fictif', annees: { '2025': [1234, 0, 0, 0, 100, 200] }, par_habitant: { '2025': [45] } } },
  },
}
function report(main: HTMLElement) { return main.querySelector<HTMLTextAreaElement>('.signaler-reference')! }
const ouvrir = (d: HTMLDetailsElement, open = true) => { d.open = open; d.dispatchEvent(new Event('toggle')) }
const signal = (main: HTMLElement) => main.querySelector<HTMLDetailsElement>('.signaler details')!
const suspendre = <T,>() => { let resoudre!: (x: T) => void; const attente = new Promise<T>(r => { resoudre = r }); return { attente, resoudre } }
const route = (chemin: string, rendre: (c: HTMLElement) => unknown): Route => ({
  chemin, titre: chemin, description: chemin, sansVoisins: true,
  charger: async () => ({ rendre: rendre as never }),
})
const accueil = route('/', () => {})
let main: HTMLElement
let fetchFictif: ReturnType<typeof vi.fn>
beforeEach(() => {
  oublierLectures(); viderCache()
  document.body.innerHTML = '<main id="contenu"></main><div id="annonce" aria-live="polite"></div>'
  main = document.querySelector<HTMLElement>('main')!
  window.scrollTo = (() => {}) as never
  fetchFictif = vi.fn(async (url: string) => {
    const d = donnees[url as keyof typeof donnees]
    if (!d) throw new Error('Donnée fictive inconnue : ' + url)
    return json(d)
  })
  vi.stubGlobal('fetch', fetchFictif)
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); oublierLectures(); viderCache() })

describe('référence de signalement des contenus chargés après le rendu', () => {
  it('un vrai tableau SDIS ouvert après le rendu est inclus à la prochaine ouverture du signalement', async () => {
    const chemin = '/explorer/collectivites'
    const routes = [accueil, route(chemin, async (z) => {
      await charger('base-fictive.json')
      z.innerHTML = '<h1>Collectivités fictives</h1><input id="note" value="texte conservé">' + repliTerritoire('sdis', 'SDIS', 'Tableau fictif')
      brancherTerritoire(z, 'sdis')
    })]
    location.hash = '#' + chemin + '?annee=2025&nom=A%26B'
    await afficher(routes, main, location.hash, false)
    const avant = report(main)
    expect(avant.value).toContain('base-fictive.json')
    expect(avant.value).not.toContain('ofgl_complements/sdis.json')
    ouvrir(main.querySelector<HTMLDetailsElement>('#et-sdis-repli')!)
    await attendreQue(() => !!main.querySelector('#et-sdis table'))
    expect(main.querySelector('#et-sdis')!.textContent).toContain('Département fictif')
    const req = fetchFictif.mock.calls.length
    ouvrir(signal(main))
    // Le cache est déjà résolu : au prochain tour de boucle, la référence doit être complète.
    await attendre(0)
    expect(avant.value).toContain('ofgl_complements/sdis.json (millésime : 2025)')
    expect(avant.value).toContain('explorer/collectivites/?annee=2025&nom=A%26B')
    expect(report(main)).toBe(avant)
    expect(avant.readOnly).toBe(true)
    expect(main.querySelector<HTMLInputElement>('#note')!.value).toBe('texte conservé')
    expect(fetchFictif.mock.calls.length).toBe(req)
  })

  it('l’ouverture du signalement fonctionne avant la fin de la suite initiale, puis la suite enrichit la référence', async () => {
    const fin = suspendre<void>()
    const chemin = '/essai'
    const routes = [accueil, route(chemin, async z => {
      await charger('base-fictive.json')
      z.innerHTML = '<h1>Essai</h1>'
      return { suite: fin.attente.then(async () => { await charger('nouvelle-fictive.json') }) }
    })]
    location.hash = '#' + chemin
    const rendu = afficher(routes, main, location.hash, false)
    await attendreQue(() => !!signal(main))
    ouvrir(signal(main))
    try {
      await attendre(0)
      expect(report(main).value).toContain('base-fictive.json')
      expect(report(main).value).not.toContain('nouvelle-fictive.json')
    } finally { fin.resoudre(undefined); await rendu }
    expect(report(main).value).toContain('nouvelle-fictive.json (millésime : 2027)')
  })

  it('une référence ancienne suspendue ne remplace jamais celle d’une navigation plus récente', async () => {
    const ancienne = suspendre<Response>()
    fetchFictif.mockImplementation(async (url: string) => url === 'data/ancienne-fictive.json' ? ancienne.attente : json(donnees[url as keyof typeof donnees]))
    const routes = [
      accueil,
      route('/ancien', z => { z.innerHTML = '<h1>Ancien</h1>'; void charger('ancienne-fictive.json') }),
      route('/nouveau', async z => { await charger('nouvelle-fictive.json'); z.innerHTML = '<h1>Nouveau</h1>' }),
    ]
    location.hash = '#/ancien'
    const a = afficher(routes, main, location.hash, false)
    await attendreQue(() => !!signal(main))
    await attendre(0)
    const textareaA = report(main)
    location.hash = '#/nouveau'
    await afficher(routes, main, location.hash, false)
    const textareaB = report(main)
    expect(textareaB).not.toBe(textareaA)
    const attenduB = textareaB.value
    expect(attenduB).toContain('/nouveau/')
    expect(attenduB).toContain('nouvelle-fictive.json')
    ancienne.resoudre(json({ millesime: '2025' }))
    await a
    expect(report(main)).toBe(textareaB)
    expect(textareaB.value).toBe(attenduB)
    expect(textareaB.value).not.toContain('ancienne-fictive.json')
  })

  it('deux mises à jour d’une même référence : seule la plus récente écrit, même si la première finit en dernier', async () => {
    const ancienne = suspendre<Response>()
    fetchFictif.mockImplementation(async (url: string) => url === 'data/ancienne-fictive.json' ? ancienne.attente : json(donnees[url as keyof typeof donnees]))
    const a = { titre: 'Avant', adresse: '#/essai?m=2025' }, b = { titre: 'Après', adresse: '#/essai?m=2027' }
    main.innerHTML = blocSignaler(a)
    const p = charger('ancienne-fictive.json')
    const vieux = majSignaler(main, a)
    oublierLectures()
    await charger('nouvelle-fictive.json')
    await majSignaler(main, b)
    const ref = report(main), texte = ref.value
    expect(texte).toContain('?m=2027')
    ancienne.resoudre(json({ millesime: '2025' }))
    await p; await vieux
    expect(ref.value).toBe(texte)
  })

  it('réouvertures, champ libre, référence déjà sélectionnée ou modifiée : pas de recréation ni écrasement', async () => {
    const page = { titre: 'Essai', adresse: '#/essai' }
    main.innerHTML = '<input id="texte" value="initial">' + blocSignaler(page)
    const libre = main.querySelector<HTMLInputElement>('#texte')!
    libre.value = 'ma saisie'
    await charger('base-fictive.json')
    await majSignaler(main, page); await majSignaler(main, page)
    const ref = report(main), premier = ref.value
    ref.focus(); ref.setSelectionRange(0, premier.length)
    ouvrir(signal(main)); ouvrir(signal(main), false); ouvrir(signal(main))
    await attendre(0)
    expect(ref.value).toBe(premier)
    expect(ref.selectionStart).toBe(0)
    expect(ref.selectionEnd).toBe(premier.length)
    expect(report(main)).toBe(ref)
    expect(libre.value).toBe('ma saisie')
    ref.value = 'référence copiée et annotée' // une valeur externe à la génération n’est jamais écrasée.
    await charger('nouvelle-fictive.json')
    ouvrir(signal(main), false); ouvrir(signal(main)); await attendre(0)
    expect(ref.value).toBe('référence copiée et annotée')
    expect(ref.readOnly).toBe(true)
    expect(libre.value).toBe('ma saisie')
    expect(report(main)).toBe(ref)
  })
})

