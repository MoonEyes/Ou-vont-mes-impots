// @vitest-environment happy-dom
// Le signalement suit les fichiers réellement chargés après le premier rendu, sans perdre la page courante.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { afficher, type Route } from '../src/routeur'
import { charger, oublierLectures, viderCache, commencerJournalPage, terminerJournalPage, lierJournalPage, chargerSiPresentPourPage } from '../src/donnees'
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
  it('un vrai tableau SDIS ouvert après le rendu actualise le signalement déjà ouvert', async () => {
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
    ouvrir(signal(main))
    ouvrir(main.querySelector<HTMLDetailsElement>('#et-sdis-repli')!)
    await attendreQue(() => !!main.querySelector('#et-sdis table'))
    expect(main.querySelector('#et-sdis')!.textContent).toContain('Département fictif')
    const req = fetchFictif.mock.calls.length
    // Sans fermeture/réouverture, le journal rattaché à la page est actualisé.
    await attendreQue(() => avant.value.includes('ofgl_complements/sdis.json'))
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
    // La lecture ancienne est encore en cours : ne pas attribuer le relevé global à B.
    expect(attenduB).toContain('Relevé initial non attesté')
    expect(attenduB).not.toContain('ancienne-fictive.json')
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
    const ja = commencerJournalPage()
    const p = charger('ancienne-fictive.json')
    ja.capturerInitial()
    const vieux = majSignaler(main, { ...a, journal: ja })
    terminerJournalPage(ja)
    const jb = commencerJournalPage()
    await charger('nouvelle-fictive.json')
    jb.capturerInitial(); terminerJournalPage(jb)
    await majSignaler(main, { ...b, journal: jb })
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
    const journal = commencerJournalPage()
    lierJournalPage(main, journal)
    await charger('base-fictive.json')
    journal.capturerInitial(); terminerJournalPage(journal)
    const p = { ...page, journal }
    await majSignaler(main, p); await majSignaler(main, p)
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
    await chargerSiPresentPourPage(main, 'nouvelle-fictive.json')
    ouvrir(signal(main), false); ouvrir(signal(main)); await attendre(0)
    expect(ref.value).toBe('référence copiée et annotée')
    expect(ref.readOnly).toBe(true)
    expect(libre.value).toBe('ma saisie')
    expect(report(main)).toBe(ref)
  })
})


describe('le journal est figé et refuse une attribution non attestée', () => {
  it('une lecture en-tête après le rendu ne modifie pas les références, même à la réouverture', async () => {
    const routes = [accueil, route('/a', async z => { await charger('base-fictive.json'); z.innerHTML = '<h1>A</h1>' })]
    location.hash = '#/a'; await afficher(routes, main, location.hash, false)
    const avant = report(main).value
    expect(avant).toContain('base-fictive.json'); expect(avant).toContain('Relevé initial indicatif')
    await charger('nouvelle-fictive.json') // simule une lecture indépendante de l'en-tête
    ouvrir(signal(main)); await attendre(0)
    expect(report(main).value).toBe(avant)
    expect(report(main).value).not.toContain('nouvelle-fictive.json')
  })

  it('une suite enchaînée d’une page quittée ne cite pas ses fichiers sous un glossaire', async () => {
    const fin = suspendre<void>()
    const routes = [accueil,
      route('/ancien', async z => {
        await charger('base-fictive.json'); z.innerHTML = '<h1>Ancien</h1>'
        return { suite: fin.attente.then(async () => { await charger('nouvelle-fictive.json') }) }
      }),
      route('/glossaire', z => { z.innerHTML = '<h1>Glossaire fictif</h1>' }),
    ]
    location.hash = '#/ancien'
    const a = afficher(routes, main, location.hash, false)
    await attendreQue(() => !!signal(main))
    location.hash = '#/glossaire'; await afficher(routes, main, location.hash, true)
    fin.resoudre(undefined); await a
    ouvrir(signal(main)); await attendre(0)
    expect(report(main).value).toContain('/glossaire/')
    expect(report(main).value).toContain('Relevé initial non attesté')
    expect(report(main).value).not.toContain('base-fictive.json')
    expect(report(main).value).not.toContain('nouvelle-fictive.json')
  })

  it('retour A → B → A : la chaîne tardive de B ne change pas la nouvelle page A', async () => {
    const fin = suspendre<void>()
    const routes = [accueil, route('/a', async z => { await charger('base-fictive.json'); z.innerHTML = '<h1>A</h1>' }),
      route('/b', z => { z.innerHTML = '<h1>B</h1>'; return { suite: fin.attente.then(async () => { await charger('nouvelle-fictive.json') }) } }),
    ]
    location.hash = '#/a'; await afficher(routes, main, location.hash, false)
    location.hash = '#/b'; const b = afficher(routes, main, location.hash, true)
    await attendreQue(() => main.querySelector('h1')?.textContent === 'B')
    location.hash = '#/a'; await afficher(routes, main, location.hash, true)
    fin.resoudre(undefined); await b
    ouvrir(signal(main)); await attendre(0)
    expect(report(main).value).toContain('/a/')
    expect(report(main).value).toContain('Relevé initial non attesté')
    expect(report(main).value).not.toContain('nouvelle-fictive.json')
  })

  it('une lecture ancienne tenue puis enchaînée pendant le rendu suivant ne certifie pas le relevé global', async () => {
    const retard = suspendre<Response>(), commencerB = suspendre<void>()
    fetchFictif.mockImplementation(async (url: string) => url === 'data/ancienne-fictive.json' ? retard.attente : json(donnees[url as keyof typeof donnees]))
    const routes = [accueil,
      route('/a', z => {
        z.innerHTML = '<h1>A</h1>'
        return { suite: charger('ancienne-fictive.json').then(async () => { await charger('nouvelle-fictive.json') }) }
      }),
      route('/b', async z => { await commencerB.attente; await charger('base-fictive.json'); z.innerHTML = '<h1>B</h1>' }),
      route('/c', z => { z.innerHTML = '<h1>C</h1>' }),
    ]
    location.hash = '#/a'; const a = afficher(routes, main, location.hash, true)
    await attendreQue(() => main.querySelector('h1')?.textContent === 'A')
    location.hash = '#/b'; const b = afficher(routes, main, location.hash, true)
    await attendre(0)
    retard.resoudre(json({ millesime: '2024' })); await a
    location.hash = '#/c'; const c = afficher(routes, main, location.hash, true)
    commencerB.resoudre(undefined); await b; await c
    ouvrir(signal(main)); await attendre(0)
    expect(report(main).value).toContain('/c/')
    expect(report(main).value).toContain('Relevé initial non attesté')
    expect(report(main).value).not.toMatch(/ancienne-fictive|nouvelle-fictive|base-fictive/)
  })

  it('SDIS suspendu sur l’ancien écran : aucun fichier attribué au suivant, même si le cache aboutit', async () => {
    const retard = suspendre<Response>()
    fetchFictif.mockImplementation(async (url: string) => url === 'data/ofgl_complements/sdis.json' ? retard.attente : json(donnees[url as keyof typeof donnees]))
    const collectivites = route('/collectivites', z => {
      z.innerHTML = '<h1>Collectivités fictives</h1>' + repliTerritoire('sdis', 'SDIS', 'Tableau fictif')
      brancherTerritoire(z, 'sdis')
    })
    const routes = [accueil, collectivites, route('/glossaire', z => { z.innerHTML = '<h1>Glossaire fictif</h1>' })]
    location.hash = '#/collectivites'; await afficher(routes, main, location.hash, true)
    ouvrir(signal(main)); ouvrir(main.querySelector<HTMLDetailsElement>('#et-sdis-repli')!)
    await attendreQue(() => fetchFictif.mock.calls.some(c => c[0] === 'data/ofgl_complements/sdis.json'))
    location.hash = '#/glossaire'; await afficher(routes, main, location.hash, true)
    const avant = report(main).value
    retard.resoudre(json(donnees['data/ofgl_complements/sdis.json']))
    await attendre(0); ouvrir(signal(main))
    expect(report(main).value).toBe(avant)
    expect(avant).not.toContain('ofgl_complements/sdis.json')
    location.hash = '#/collectivites'; await afficher(routes, main, location.hash, true)
    ouvrir(signal(main)); ouvrir(main.querySelector<HTMLDetailsElement>('#et-sdis-repli')!)
    await attendreQue(() => report(main).value.includes('ofgl_complements/sdis.json'))
    expect(report(main).value).toContain('[rattaché à cette page]')
    expect(fetchFictif.mock.calls.filter(c => c[0] === 'data/ofgl_complements/sdis.json')).toHaveLength(1)
  })

  it('une source rattachée en échec est signalée sans confondre absence et attente', async () => {
    fetchFictif.mockImplementation(async () => new Response('', { status: 500 }))
    const routes = [accueil, route('/sdis', z => {
      z.innerHTML = '<h1>SDIS fictif</h1>' + repliTerritoire('sdis', 'SDIS', 'Tableau fictif')
      brancherTerritoire(z, 'sdis')
    })]
    location.hash = '#/sdis'; await afficher(routes, main, location.hash, true)
    ouvrir(signal(main)); ouvrir(main.querySelector<HTMLDetailsElement>('#et-sdis-repli')!)
    await attendreQue(() => report(main).value.includes('fichier non disponible'))
    expect(report(main).value).toContain('ofgl_complements/sdis.json (fichier non disponible) [rattaché à cette page]')
  })

  it('une lecture initiale suspendue donne une référence courte et se résout sans nouvelle requête', async () => {
    const retard = suspendre<Response>()
    fetchFictif.mockImplementation(async () => retard.attente)
    const routes = [accueil, route('/test', z => { z.innerHTML = '<h1>Test</h1>'; void charger('base-fictive.json') })]
    location.hash = '#/test'; await afficher(routes, main, location.hash, true)
    expect(report(main).value).toContain('lecture en cours')
    ouvrir(signal(main)); retard.resoudre(json({ millesime: '2026' }))
    await attendreQue(() => report(main).value.includes('millésime : 2026'))
    expect(fetchFictif.mock.calls).toHaveLength(1)
  })
  it('un nouvel essai du même fichier pendant la suite remplace seulement son ancien état absent', async () => {
    const fin = suspendre<void>()
    let essais = 0
    fetchFictif.mockImplementation(async () => ++essais === 1 ? new Response('', { status: 500 }) : json({ millesime: '2027' }))
    const routes = [accueil, route('/test', async z => {
      await charger('base-fictive.json').catch(() => null)
      z.innerHTML = '<h1>Test</h1>'
      return { suite: fin.attente.then(async () => { await charger('base-fictive.json') }) }
    })]
    location.hash = '#/test'; const rendu = afficher(routes, main, location.hash, true)
    await attendreQue(() => report(main)?.value.includes('fichier non disponible'))
    fin.resoudre(undefined); await rendu
    await attendre(0)
    expect(report(main).value).toContain('millésime : 2027')
    expect(report(main).value).not.toContain('fichier non disponible')
    expect(report(main).value.match(/data\/base-fictive\.json/g)).toHaveLength(1)
    expect(essais).toBe(2)
  })

})
