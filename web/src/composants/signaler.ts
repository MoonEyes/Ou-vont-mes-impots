// Bloc « Signaler une erreur sur cette page » : invite à écrire à l'adresse de contact dédiée du site, avec une
// référence prête à copier (adresse de la page, fichiers de données qu'elle affiche et leur millésime).
// Rien n'est envoyé par le site : aucun lien, aucun formulaire ni bouton d'envoi, aucun appel réseau ; la personne
// copie la référence (champ en lecture seule) dans son propre courriel. Aucune donnée personnelle n'est reprise : ni salaire, ni saisie, ni identité.
import { versChemin } from '../chemins'
import type { JournalPage } from '../donnees'
import { enPrerendu, h } from '../util'

/** Seul moyen de contact du site (alias dédié, aussi cité dans les mentions légales), affiché en texte simple. */
export const CONTACT = 'proton.me.easel124@passinbox.com'
/** Adresse publique du site quand la page ne la porte pas (développement, tests, prérendu). */
export const SITE_DEFAUT = __URL_SITE__
/** Pages sans bloc « Signaler » : l'accueil ne montre aucune donnée chiffrée propre, sa dernière impression reste le site. */
export const PAGES_SANS_SIGNALER = new Set(['/'])
/** Au-delà, la liste des fichiers est tronquée (référence de taille raisonnable). */
export const MAX_FICHIERS = 40

export interface FichierAffiche {
  /** chemin sous data/ (« arbre/racine.json ») */
  chemin: string
  /** millésime déclaré par le fichier, null s'il n'en déclare pas un seul ; absent : fichier non disponible */
  millesime?: string | null
  absent?: boolean
  enCours?: boolean
  provenance?: 'initiale' | 'rattachee'
}

export interface PageSignalee {
  /** titre de la page affichée */
  titre: string
  /** adresse interne « #/… » */
  adresse: string
  fichiers?: FichierAffiche[]
  journal?: JournalPage
}

/** Adresse publique de la page (vrai chemin, paramètres de vue compris). */
export function adressePublique(fragment: string): string {
  const site = (typeof document !== 'undefined' && document.documentElement?.dataset?.site) || SITE_DEFAUT
  return site.replace(/\/*$/, '/') + versChemin(fragment)
}

const ligneFichier = (f: FichierAffiche) =>
  `- data/${f.chemin}${f.absent ? ' (fichier non disponible)' : f.enCours ? ' (lecture en cours)' : f.millesime ? ` (millésime : ${f.millesime})` : ''}${f.provenance === 'rattachee' ? ' [rattaché à cette page]' : f.provenance === 'initiale' ? ' [relevé indicatif]' : ''}`

/** Liste des fichiers de données affichés, une ligne par fichier. */
export function texteFichiers(fichiers: FichierAffiche[]): string {
  if (!fichiers.length) return 'Aucun fichier de données lu par cette page.'
  const vus = fichiers.slice(0, MAX_FICHIERS).map(ligneFichier)
  if (fichiers.length > MAX_FICHIERS) vus.push(`- et ${fichiers.length - MAX_FICHIERS} autres fichiers`)
  return vus.join('\n')
}

/** Référence à copier dans le courriel : page et fichiers affichés (liste ajoutée dans le navigateur). */
export function texteReference(p: PageSignalee): string {
  const lignes = [`Page : ${adressePublique(p.adresse)}`, 'Fichiers de données affichés :']
  // HTML prérendu : référence courte sans liste de fichiers (poids des pages, docs/PERF.md) ; la liste est ajoutée
  // dans le navigateur par majSignaler.
  if (enPrerendu()) lignes.push('(liste ajoutée une fois la page chargée)')
  else if (p.journal) {
    // Le chargeur historique ne sait pas attribuer chaque continuation à
    // son écran. Les seules sources explicitement rattachées sont celles
    // dont le lecteur a reçu la racine du rendu courant.
    const fichiers = p.journal.fichiers()
    lignes.push(p.journal.initialNonAtteste
      ? 'Relevé initial non attesté (chargements concurrents) : les fichiers de ce relevé sont omis.'
      : 'Relevé initial indicatif : certaines lectures partagées ne peuvent pas encore être attribuées à un écran précis.')
    lignes.push('Les sources chargées ensuite sans rattachement explicite ne sont pas recensées.')
    lignes.push(!fichiers.length
      ? p.journal.initialNonAtteste ? 'Aucune source rattachée explicitement à cette page.' : 'Aucun fichier relevé pendant le rendu initial.'
      : texteFichiers(fichiers))
  } else if (p.fichiers) lignes.push(texteFichiers(p.fichiers))
  else lignes.push('Référence de sources non attestée pour ce rendu.')
  return lignes.join('\n')
}

/** Bloc de fin de page, replié derrière un lien discret « Signaler une erreur sur cette page » : l'adresse de contact,
 * la référence à copier et l'avertissement (aucune donnée personnelle). Absent de l'accueil (voir PAGES_SANS_SIGNALER).
 * Dans le navigateur, le champ est rempli par majSignaler (valeur seulement) : l'adresse de la page, ses paramètres et
 * la liste des fichiers restent hors du texte de la page ; le HTML prérendu porte la référence courte. */
export function blocSignaler(p: PageSignalee): string {
  return `<aside class="signaler" aria-label="Signaler une erreur"><details><summary>Signaler une erreur sur cette page</summary><p class="aide">Écris à <span class="signaler-contact">${h(CONTACT)}</span> en indiquant l’adresse de cette page et les fichiers de données affichés : la référence ci-dessous est prête à copier. Le site n’envoie rien lui-même. N’ajoute aucune donnée personnelle inutile, ni ton salaire, ni ta saisie.</p><textarea class="signaler-reference" readonly rows="4" aria-label="Référence de la page à copier dans ton courriel">${enPrerendu() ? h(texteReference(p)) : ''}</textarea></details></aside>`
}

/** Fichiers du journal du rendu, jamais le journal global à l’ouverture. */
export async function fichiersAffiches(journal?: JournalPage): Promise<FichierAffiche[]> {
  return journal?.fichiers() ?? []
}

interface EtatReference {
  cible: HTMLElement
  page: PageSignalee
  desabonner?: () => void
  /** Dernière valeur automatique : une valeur ajoutée à la main ne doit pas être écrasée. */
  texteRendu: string
}
const references = new WeakMap<HTMLTextAreaElement, EtatReference>()

/** La référence appartient au rendu courant, pas seulement au conteneur partagé par toutes les pages. */
const estCourante = (ref: HTMLTextAreaElement, etat: EtatReference) =>
  etat.page.journal?.actif !== false && etat.cible.querySelector('.signaler-reference') === ref

function rafraichir(ref: HTMLTextAreaElement, etat: EtatReference): void {
  if (!estCourante(ref, etat) || ref.value !== etat.texteRendu) return
  const texte = texteReference(etat.page)
  if (texte === ref.value) return
  // Ne pas recréer le champ, ni faire perdre une sélection déjà faite dans la référence.
  const selection = document.activeElement === ref
    ? { debut: ref.selectionStart, fin: ref.selectionEnd, sens: ref.selectionDirection, tout: ref.selectionStart === 0 && ref.selectionEnd === ref.value.length }
    : null
  ref.value = texte
  etat.texteRendu = texte
  if (selection) ref.setSelectionRange(
    selection.tout ? 0 : Math.min(selection.debut, texte.length),
    selection.tout ? texte.length : Math.min(selection.fin, texte.length),
    selection.sens ?? undefined,
  )
}

/** Branche une seule écoute par référence, dès l'affichage, même si une suite de chargement tourne encore. */
export function brancherSignaler(cible: HTMLElement, p: PageSignalee): HTMLTextAreaElement | null {
  if (enPrerendu()) return null
  if (!cible.querySelector('.signaler-reference')) (cible.querySelector('.ecran') ?? cible).insertAdjacentHTML('beforeend', blocSignaler(p))
  const ref = cible.querySelector<HTMLTextAreaElement>('.signaler-reference')
  if (!ref) return null
  const existant = references.get(ref)
  if (existant) {
    if (existant.page.journal !== p.journal) {
      existant.desabonner?.()
      existant.desabonner = p.journal?.observer(() => rafraichir(ref, existant))
    }
    existant.page = p
    existant.cible = cible
    return ref
  }
  const etat: EtatReference = { cible, page: p, texteRendu: ref.value }
  references.set(ref, etat)
  etat.desabonner = p.journal?.observer(() => rafraichir(ref, etat))
  const details = ref.closest('details')
  // Une ouverture rafraîchit le texte à partir du même journal, sans recenser
  // les lectures d'autres écrans. Les lectures rattachées le font aussi quand
  // le bloc est déjà ouvert, sans recréer le champ.
  details?.addEventListener('toggle', () => {
    if (details.open) rafraichir(ref, etat)
  })
  return ref
}

/** Met à jour la référence de la page affichée une fois tout chargé (le bloc est ajouté s'il manque). */
export async function majSignaler(cible: HTMLElement, p: PageSignalee): Promise<void> {
  const ref = brancherSignaler(cible, p)
  if (ref) rafraichir(ref, references.get(ref)!)
}
