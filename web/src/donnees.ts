// Lecture des fichiers JSON du site (copie de site/data au build).
// Seule source réseau du site : des chemins relatifs vers data/, jamais un autre domaine.

export class DonneeAbsente extends Error {
  constructor(public fichier: string) {
    super(`Donnée non disponible : ${fichier}`)
  }
}

export class ContratIncompatible extends Error {}

export const VERSION_CONTRAT_SITE = '1.0'

const cache = new Map<string, Promise<unknown>>()

// Racine du site devant data/ : vide tant que la page est à la racine (développement, tests), chemin absolu
// (« /Ou-vont-mes-impots/ ») sur les pages prérendues, qui vivent dans des sous-dossiers.
let racineSite = ''
export function definirRacine(r: string) {
  racineSite = r
}

function cheminSur(chemin: string): string {
  // Refuse tout ce qui ressemble à une URL absolue ou à une remontée d'arborescence.
  if (!/^[A-Za-z0-9_\-./]+$/.test(chemin) || chemin.includes('..') || chemin.startsWith('/'))
    throw new DonneeAbsente(chemin)
  return racineSite + 'data/' + chemin
}

/** Adresse d'un fichier de données, pour un lien de téléchargement (même règle que charger). */
export const urlDonnee = (chemin: string) => cheminSur(chemin)

export function charger<T = any>(chemin: string): Promise<T> {
  if (!lus.includes(chemin)) lus.push(chemin)
  const p = chargerEnCache<T>(chemin)
  // Les anciennes lectures ne portent pas encore de propriétaire explicite.
  // Une navigation commencée alors qu'elles sont suspendues ne permet pas
  // d'attribuer sans doute le prochain relevé au seul écran demandé.
  lecturesAnciennesEnCours.add(p)
  void p.then(() => lecturesAnciennesEnCours.delete(p), () => lecturesAnciennesEnCours.delete(p))
  return p
}

function chargerEnCache<T>(chemin: string): Promise<T> {
  const deja = cache.get(chemin)
  if (deja) return deja as Promise<T>
  const p = (async () => {
    const url = cheminSur(chemin)
    let r: Response
    try {
      r = await fetch(url, { credentials: 'same-origin' })
    } catch {
      throw new DonneeAbsente(chemin)
    }
    if (!r.ok) throw new DonneeAbsente(chemin)
    try {
      return (await r.json()) as T
    } catch {
      throw new DonneeAbsente(chemin)
    }
  })()
  cache.set(chemin, p)
  p.catch(() => cache.delete(chemin))
  return p
}

/** Variante qui renvoie null quand le fichier est absent. */
export async function chargerSiPresent<T = any>(chemin: string): Promise<T | null> {
  try {
    return await charger<T>(chemin)
  } catch (e) {
    if (e instanceof DonneeAbsente) return null
    throw e
  }
}

export interface Manifeste {
  genere_le?: string
  version_contrat?: string | null
  optionnels: {
    prelevements: string[] | null
    tracabilite: string[] | null
    affectation_prelevements: boolean
  }
}

export async function manifeste(): Promise<Manifeste> {
  const m = await chargerSiPresent<Manifeste>('_manifeste.json')
  return m ?? { optionnels: { prelevements: null, tracabilite: null, affectation_prelevements: false } }
}

/** Contrôle de version du contrat (CONTRAT_INCOMPATIBLE si version majeure différente). */
export function verifierContrat(meta: { version_contrat?: string } | null) {
  const v = meta?.version_contrat
  if (v && v.split('.')[0] !== VERSION_CONTRAT_SITE.split('.')[0])
    throw new ContratIncompatible(`Les données sont au contrat ${v}, le site attend ${VERSION_CONTRAT_SITE}.`)
}

export function viderCache() {
  cache.clear()
}

// Fichiers lus pour la page affichée (lien « Signaler une erreur sur cette page », src/composants/signaler.ts).
const lus: string[] = []
export const fichiersLus = (): string[] => lus.slice()
export const oublierLectures = () => void (lus.length = 0)
/** Lecture déjà en cache (ou en cours) d'un fichier, sans nouvelle requête ; undefined si absent. */
export const lectureEnCache = (chemin: string) => cache.get(chemin)

// Signalement : instantané initial indicatif (l'ancien chargeur est partagé),
// et sources dynamiques dont le propriétaire est explicitement le rendu.
export interface LectureSignalee {
  chemin: string
  millesime?: string | null
  absent?: boolean
  enCours?: boolean
  provenance: 'initiale' | 'rattachee'
}

export class JournalPage {
  private initiales = new Map<string, LectureSignalee>()
  private promessesInitiales = new Map<string, Promise<unknown> | undefined>()
  private rattachees = new Map<string, LectureSignalee>()
  private ecoutes = new Set<() => void>()
  initialNonAtteste = false
  actif = true
  private initialClos = false

  observer(fn: () => void): () => void {
    if (!this.actif) return () => {}
    this.ecoutes.add(fn)
    return () => this.ecoutes.delete(fn)
  }

  private notifier() {
    if (this.actif) for (const fn of this.ecoutes) fn()
  }

  invaliderInitial() {
    if (this.initialNonAtteste || this.initialClos) return
    this.initialNonAtteste = true
    this.notifier()
  }

  arreter() {
    this.actif = false
    this.ecoutes.clear()
  }

  cloreInitial() { this.initialClos = true }

  /** Le relevé global n'est échantillonné que pendant les étapes initiales du rendu. */
  capturerInitial() {
    if (!this.actif || this.initialClos || this.initialNonAtteste) return
    for (const chemin of fichiersLus()) {
      const lecture = lectureEnCache(chemin)
      if (!this.initiales.has(chemin) || this.promessesInitiales.get(chemin) !== lecture) {
        this.promessesInitiales.set(chemin, lecture)
        this.ajouter(chemin, lecture, 'initiale')
      }
    }
  }

  rattacher(chemin: string, lecture: Promise<unknown>) {
    if (this.actif) this.ajouter(chemin, lecture, 'rattachee')
  }

  fichiers(): LectureSignalee[] {
    const out = new Map(this.initialNonAtteste ? [] : this.initiales)
    for (const [k, v] of this.rattachees) out.set(k, v)
    return [...out.values()]
  }

  private ajouter(chemin: string, lecture: Promise<unknown> | undefined, provenance: LectureSignalee['provenance']) {
    if (chemin === '_manifeste.json') return
    const liste = provenance === 'initiale' ? this.initiales : this.rattachees
    const entree: LectureSignalee = { chemin, provenance, ...(lecture ? { enCours: true } : { absent: true }) }
    liste.set(chemin, entree)
    if (lecture) void lecture.then(contenu => {
      if (liste.get(chemin) !== entree) return
      const m = (contenu as { millesime?: unknown } | null)?.millesime
      liste.set(chemin, { chemin, provenance, millesime: typeof m === 'string' || typeof m === 'number' ? String(m) : null })
      this.notifier()
    }, () => {
      if (liste.get(chemin) !== entree) return
      liste.set(chemin, { chemin, provenance, absent: true })
      this.notifier()
    })
    this.notifier()
  }
}

const lecturesAnciennesEnCours = new Set<Promise<unknown>>()
const rendusEnCours = new Set<JournalPage>()
const journauxRacines = new WeakMap<HTMLElement, JournalPage>()
let dernierJournal: JournalPage | null = null

/** Les suites de rendus quittés peuvent encore déclencher des lectures du chargeur ancien.
 * En cas de chevauchement connu, ne pas inventer l'attribution du relevé initial. */
export function commencerJournalPage(): JournalPage {
  dernierJournal?.arreter()
  const journal = new JournalPage()
  if (rendusEnCours.size || lecturesAnciennesEnCours.size) {
    journal.invaliderInitial()
    for (const ancien of rendusEnCours) ancien.invaliderInitial()
  }
  rendusEnCours.add(journal)
  dernierJournal = journal
  oublierLectures()
  return journal
}

export function terminerJournalPage(journal: JournalPage) {
  journal.cloreInitial()
  rendusEnCours.delete(journal)
}

export function lierJournalPage(racine: HTMLElement, journal: JournalPage) { journauxRacines.set(racine, journal) }

/** Pour un chargement tardif déclenché par un écran concret : ne jamais
 * écrire dans le journal global. Le rattachement reste lié à cette racine,
 * même après une navigation ou quand la requête est servie par le cache. */
export async function chargerSiPresentPourPage<T = any>(racine: HTMLElement, chemin: string): Promise<T | null> {
  const lecture = chargerEnCache<T>(chemin)
  journauxRacines.get(racine)?.rattacher(chemin, lecture)
  try {
    return await lecture
  } catch (e) {
    if (e instanceof DonneeAbsente) return null
    throw e
  }
}

// Arbres de l'État disponibles : dossier et millésime.
export interface VueArbre {
  cle: string
  dossier: string
  libelle: string
  millesime: string
  /** Période en clair, sans sigle, pour l'affichage. */
  periode?: string
}

export const VUES_ARBRE: VueArbre[] = [
  { cle: 'execution2024', dossier: 'arbre', libelle: 'Dépensé en 2024 (par politique)', millesime: 'Exécution 2024', periode: 'dépenses réelles 2024' },
  { cle: 'lfi2025', dossier: 'arbre_lfi2025', libelle: 'Budget voté 2025 (par politique)', millesime: 'LFI 2025', periode: 'budget voté 2025' },
  { cle: 'nature2025', dossier: 'arbre_plf2025_nature', libelle: 'Budget proposé 2025 (par type de dépense)', millesime: 'PLF 2025', periode: 'budget proposé 2025' },
  { cle: 'execution2025', dossier: 'millesimes/execution2025', libelle: 'Dépensé en 2025 (par politique)', millesime: 'Exécution 2025', periode: 'dépenses réelles 2025' },
]

export const vueArbre = (cle: string | null) => VUES_ARBRE.find((v) => v.cle === cle) ?? VUES_ARBRE[0]

export interface Noeud {
  id: string
  nom: string
  niveau: string
  md: number
  enfants?: Noeud[]
  fichier?: string
  nb_enfants?: number
  millesime?: string
  source?: string
  unite?: string
}

/**
 * Retrouve un nœud par son identifiant (chemin « a/b/c »), en chargeant à la demande
 * les sous-arbres (« fichier »). Renvoie aussi le chemin des ancêtres pour le fil d'Ariane.
 */
export async function trouverNoeud(dossier: string, id: string): Promise<{ noeud: Noeud; chemin: Noeud[]; racine: Noeud }> {
  const racine = await charger<Noeud>(`${dossier}/racine.json`)
  const chemin: Noeud[] = [racine]
  if (!id || id === 'racine') return { noeud: await deplier(racine), chemin, racine }
  let courant: Noeud = racine
  for (;;) {
    courant = await deplier(courant)
    const suivant: Noeud | undefined = (courant.enfants ?? []).find((e) => id === e.id || id.startsWith(e.id + '/'))
    if (!suivant) throw new DonneeAbsente(`${dossier} : ${id}`)
    chemin.push(suivant)
    if (suivant.id === id) return { noeud: await deplier(suivant), chemin, racine }
    courant = suivant
  }
}

/** Remplace un point de découpe par le sous-arbre chargé. */
export async function deplier(n: Noeud): Promise<Noeud> {
  if (n.enfants || !n.fichier) return n
  const sous = await charger<Noeud>(n.fichier)
  return { ...n, enfants: sous.enfants }
}

/** Liste des programmes (numéro, nom, mission, grand poste) d'après l'arbre d'exécution 2024. */
export async function listeProgrammes(): Promise<{ numero: string; nom: string; mission: string; poste: string; id: string; md: number }[]> {
  const racine = await charger<Noeud>('arbre/racine.json')
  const out: { numero: string; nom: string; mission: string; poste: string; id: string; md: number }[] = []
  const parcourir = (n: Noeud, poste: string, mission: string) => {
    if (n.niveau === 'programme') {
      const m = /(\d{3})$/.exec(n.id)
      if (m) out.push({ numero: m[1], nom: n.nom, mission, poste, id: n.id, md: n.md })
      return
    }
    for (const e of n.enfants ?? [])
      parcourir(e, n.niveau === 'grand_poste' ? n.nom : poste, n.niveau === 'mission' ? n.nom : mission)
  }
  parcourir(racine, '', '')
  return out
}
