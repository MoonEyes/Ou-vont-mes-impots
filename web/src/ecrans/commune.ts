// Ta commune (site/data/local/) : budget de la commune, bloc communal, département, région,
// dotations de l'État, taux votés, subventions publiées. Chaque niveau à part : on n'additionne jamais.
import { type NiveauCollectivite, pastilleNiveau } from '../composants/niveaux'
import { fragmentCommune, fragmentDepartement } from '../chemins'
import { partPersonnelle } from '../composants/hub'
import { ouCest } from '../composants/trame'
import { departementDe } from '../departements'
import { chargerSiPresent, urlDonnee } from '../donnees'
import { brancherProjets } from './projets'
import { deCommune, metaCommune } from '../metadonnees'
import { lien, type Rendu } from '../routeur'
import { absent, appliquerLargeurs, enPrerendu, badgeCalcule, badgeStatut, barres, eur, eurLisible, h, pct, source, sur100, surligne } from '../util'
import { blocInvestissementCommune, blocOrganismesCommune, blocSruCommune, type Beneficiaire, type FichierCcas, type FichierEau, type FichierMobilite, type FichierSyndicats, type Territoire } from './territoires'

export interface Geo {
  millesime: string
  source: string
  departement: { code: string; nom: string }
  region: { code: string; nom: string }
  communes: Record<string, { nom: string; population: number; siren: string; epci: string | null; departement: string; region: string }>
  epci: Record<string, { nom: string; population: number; departement_siege: string }>
}
export interface Budgets {
  millesime: string
  source: string
  annees: string[]
  agregats: string[]
  collectivites: Record<string, { nom: string; population: Record<string, number>; eur: Record<string, (number | null)[]> }>
  bloc_communal_consolide?: Budgets['collectivites']
}

const DEPENSES: [string, string][] = [
  ['frais_personnel', 'Personnel'],
  ['achats_charges_externes', 'Achats et services'],
  ['depenses_intervention', 'Aides et subventions versées'],
  ['charges_financieres', 'Intérêts de la dette'],
  ['depenses_equipement', 'Équipements (travaux, bâtiments)'],
  ['subventions_versees_equipement', 'Subventions d’équipement versées'],
  ['remboursement_dette', 'Remboursement d’emprunts'],
]

/** Lien vers un fichier de données publié (« ./data/… » au prérendu, relatif à la page ensuite). */
const lienDonnee = (chemin: string) => {
  const u = urlDonnee(chemin)
  return u.startsWith('/') ? u : `./${u}`
}

/**
 * Sections du détail de la page commune, rendues dans le navigateur seulement (absentes du HTML prérendu, où une
 * liste les annonce) : identifiant de la zone, titre.
 */
const DETAIL_COMMUNE: [string, string][] = [
  ['sec-dotations', 'Ce que l’État verse à la commune'],
  ['sec-taux', 'Les taux d’impôts locaux votés'],
  ['sec-subventions', 'Subventions votées et publiées'],
  ['sec-projets-etat', 'Les projets aidés par l’État, de la commune et de son intercommunalité'],
  ['sec-sru', 'Logement social : la loi SRU'],
  ['sec-organismes', 'Syndicats, action sociale, transports, eau : les organismes rattachés'],
]

function lire(b: Budgets, eur: Record<string, (number | null)[]>, an: string, k: string): number | null {
  const v = eur[an]?.[b.agregats.indexOf(k)]
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

/** Dernier exercice dont le total est publié ; un tableau partiel plus récent n'efface pas un total antérieur.
 * Les autres agrégats et la population seront lus exclusivement dans l'exercice retenu. Zéro est un montant publié. */
function lectureBudget(b: Budgets, c: Budgets['collectivites'][string]) {
  const annees = [...b.annees].sort().reverse().filter((a) => c.eur[a] !== undefined)
  const an = annees.find((a) => lire(b, c.eur, a, 'depenses_totales') !== null)
  return {
    an,
    total: an === undefined ? null : lire(b, c.eur, an, 'depenses_totales'),
    partiels: an === undefined ? annees : annees.slice(0, annees.indexOf(an)),
  }
}

function avertissementBudget(lecture: ReturnType<typeof lectureBudget>): string {
  if (!lecture.partiels.length) return ''
  const exercices = lecture.partiels.length === 1 ? 'Exercice' : 'Exercices'
  return `${exercices} ${lecture.partiels.join(', ')} : total des dépenses non publié.${
    lecture.an === undefined ? '' : ` Les chiffres présentés concernent l’exercice ${lecture.an}.`
  }`
}

function populationPubliee(c: Budgets['collectivites'][string], an: string): number | null {
  const pop = c.population[an]
  return Number.isFinite(pop) && pop > 0 ? pop : null
}

/** Règle « chiffre calculé par le site » (docs/NEUTRALITE.md, règle 11) : montant de l'année divisé par la population
 * publiée avec les comptes de la même année (même source, même périmètre). */
export const METHODE_PAR_HABITANT = 'montant de l’année divisé par la population de la même année, publiée avec les comptes par l’OFGL'

export function blocBudget(b: Budgets, c: Budgets['collectivites'][string], titre: string, cle: boolean, niveau?: NiveauCollectivite): string {
  const lecture = lectureBudget(b, c)
  const { an, total } = lecture
  const avertissement = avertissementBudget(lecture)
  const note = avertissement ? `<p class="aide">${h(avertissement)}</p>` : ''
  if (an === undefined || total === null) return `<h2>${pastilleNiveau(niveau)}${h(titre)}</h2>${note}${absent()}`
  const pop = populationPubliee(c, an)
  const rec = lire(b, c.eur, an, 'recettes_fonctionnement')
  const etat = lire(b, c.eur, an, 'concours_etat')
  const impots = lire(b, c.eur, an, 'impots_locaux')
  const dette = lire(b, c.eur, an, 'encours_dette')
  const lignes = DEPENSES.map(([k, n]) => ({ n, v: lire(b, c.eur, an, k) ?? 0 })).filter((x) => x.v !== 0)
  // Les postes listés ne couvrent pas tout : l'écart avec le total a sa ligne. Il est négatif quand les postes publiés
  // dépassent le total (corrections comptables), et le signe est alors gardé.
  const repartition = total > 0
  const reste = total - lignes.reduce((s, x) => s + x.v, 0)
  if (repartition && Math.abs(reste) >= 1) lignes.push({ n: reste > 0 ? 'Autres dépenses' : 'Autres (solde négatif)', v: reste })
  const part = (x: number) => (x < 0 ? `-${sur100(-x)}` : sur100(x))
  return `<h2>${pastilleNiveau(niveau)}${h(titre)}</h2>
<div class="carte"${cle ? ' data-cle' : ''}${niveau ? ` data-niveau="${niveau}"` : ''}>
  ${note}
  <p class="grand-chiffre">${cle ? surligne(eurLisible(total)) : h(eurLisible(total))}</p>
  <p class="sous-chiffre">de dépenses en ${h(an)}${pop ? `, soit ${h(eur(total / pop))} par habitant` : ''}.${repartition ? ' Sur 100 € dépensés :' : ''}</p>
  ${repartition ? barres(
    lignes.map((x) => ({ nom: x.n, valeur: x.v, texte: part((x.v / total) * 100), detail: eurLisible(x.v) })),
    undefined,
    `Dépenses de ${c.nom}, en euros sur 100 €`,
    -1,
  ) : `<p class="aide">Répartition sur 100 € non calculable : le total des dépenses est ${total === 0 ? 'nul' : 'négatif'}.</p>`}
  ${repartition && Math.abs(reste) >= 1 ? `<p class="aide">Ligne « Autres » : ${badgeCalcule('total des dépenses moins les postes listés au-dessus, même année et même collectivité')}</p>` : ''}
  <ul>
    ${impots !== null ? `<li>Impôts locaux perçus : ${h(eurLisible(impots))}${rec !== null && rec > 0 ? `, soit ${h(sur100((impots / rec) * 100))} sur 100 € de recettes de fonctionnement` : ''}.</li>` : ''}
    ${etat !== null ? `<li>Versé par l’État (dotations, compensations) : ${h(eurLisible(etat))}${rec !== null && rec > 0 ? `, soit ${h(sur100((etat / rec) * 100))} sur 100 € de recettes de fonctionnement` : ''}.</li>` : ''}
    ${dette !== null ? `<li>Dette en cours : ${h(eurLisible(dette))}${pop ? ` (${h(eur(dette / pop))} par habitant)` : ''}.</li>` : ''}
  </ul>
  ${pop ? `<p class="aide">Montants par habitant : ${badgeCalcule(METHODE_PAR_HABITANT)}</p>` : ''}
  ${source(b.source, an)}
</div>`
}

/** Trois chiffres clés d'une collectivité, en cartes : par habitant, total, versé par l'État. */
export function clesBudget(b: Budgets, c: Budgets['collectivites'][string]): string {
  const lecture = lectureBudget(b, c)
  const { an, total } = lecture
  if (an === undefined || total === null) return ''
  const pop = populationPubliee(c, an)
  const etat = lire(b, c.eur, an, 'concours_etat')
  const dette = lire(b, c.eur, an, 'encours_dette')
  const items = [
    pop ? `<li class="cle-famille"><strong>${h(eur(total / pop))}</strong><span>dépensés par habitant en ${h(an)}</span>${badgeCalcule(METHODE_PAR_HABITANT)}</li>` : '',
    etat !== null ? `<li><strong>${h(eurLisible(etat))}</strong><span>versés par l’État en ${h(an)} : dotations et compensations</span>${badgeStatut('trace')}</li>` : '',
    dette !== null ? `<li><strong>${h(eurLisible(dette))}</strong><span>de dette en cours en ${h(an)}${pop ? `, soit ${h(eur(dette / pop))} par habitant` : ''}</span>${badgeStatut('trace')}</li>` : '',
  ].filter(Boolean)
  return items.length ? `<ul class="cles" aria-label="Chiffres clés de ${h(c.nom)}">${items.join('')}</ul>` : ''
}

// « de Nantes », « d’Angers » : src/metadonnees.ts (titre et description de la page aussi).
export { deCommune }

export async function rendre(cible: HTMLElement, params: URLSearchParams): Promise<Rendu | void> {
  const insee = params.get('insee') ?? ''
  if (!/^(\d{5}|2[AB]\d{3})$/.test(insee)) {
    location.hash = '#/local'
    return
  }
  const dep = departementDe(insee)
  const geo = await chargerSiPresent<Geo>(`local/geo/${dep}.json`)
  const g = geo?.communes[insee]
  if (!geo || !g) {
    cible.innerHTML = `<h1>Ta commune</h1>${absent('Commune introuvable dans les données publiées.')}<p><a href="#/local">Choisir une autre commune</a></p>`
    return
  }
  const epci = g.epci ? geo.epci[g.epci] : null
  const attente = (id: string, classe = '') => `<div id="${id}" class="section-donnees${classe}" aria-busy="true"><p class="chargement">Chargement…</p></div>`

  // Fichiers de données de la page (liens « ./data/… », relatifs à la page une fois prérendue).
  const fichiers = `<p class="aide">Les fichiers de données de cette page (JSON, département ${h(dep)}) : <a href="${h(lienDonnee(`local/budgets/communes/${dep}.json`))}">budgets</a>, <a href="${h(lienDonnee(`local/dotations/communes/${dep}.json`))}">dotations</a>, <a href="${h(lienDonnee(`local/taux/${dep}.json`))}">taux votés</a>.</p>`
  // HTML prérendu (2 251 pages, budgets de poids, docs/PERF.md) : titre, introduction, chiffres clés et budget de la
  // commune, liens ; les blocs repris de page en page (intercommunalité, département, région) et les tableaux du
  // détail sont rendus dans le navigateur, à l'ouverture de la page. Tout nouveau bloc va dans DETAIL_COMMUNE.
  const detail = enPrerendu()
    ? `<h2>Le détail : autres budgets, dotations, taux, subventions</h2>
<p class="aide">À l’ouverture de la page dans le navigateur (JavaScript activé) s’affichent aussi :</p>
<ul>${[`les budgets ${epci ? `de l’intercommunalité (${h(epci.nom)}), ` : ''}du département (${h(geo.departement.nom)}) et de la région (${h(geo.region.nom)})`, ...DETAIL_COMMUNE.map(([, titre]) => h(titre.charAt(0).toLowerCase() + titre.slice(1)))].map((x) => `<li>${x}</li>`).join('')}</ul>`
    : DETAIL_COMMUNE.map(([id, titre]) => `<h2>${h(titre)}</h2>\n${attente(id)}`).join('\n')

  // Rendu progressif (recette perf, docs/RECETTE.md) : le titre et les liens s'affichent dès la géographie
  // chargée (environ 100 Ko) ; les budgets puis les dotations, taux et subventions arrivent ensuite.
  cible.innerHTML = `
<div class="entete-local">
  <div>
    <h1>${h(g.nom)}</h1>
    <p class="chapeau">${h(new Intl.NumberFormat('fr-FR').format(g.population))} habitants${epci ? `, ${h(epci.nom)}` : ''}, ${h(geo.departement.nom)} (${h(dep)}), région ${h(geo.region.nom)}. Ce que la commune dépense, ce qu’elle prélève et ce que l’État lui verse.</p>
    <p class="aide">Chaque collectivité a son propre budget : ne pas additionner commune, intercommunalité, département et région (une partie de l’argent passe de l’une à l’autre).</p>
    <p class="actions"><a class="bouton" href="#/local">Chercher une autre commune</a></p>
  </div>
  ${ouCest(dep, geo.departement.nom)}
</div>
${attente('sec-budgets', ' section-attente')}
${detail}
<h2>Pour aller plus loin</h2>
<ul class="liens-sortie">
  <li><a href="#/explorer/collectivites">Les collectivités locales en France</a></li>
  <li><a href="${lien('/decisions/controle', { dep })}">Les rapports de contrôle dans le département ${h(geo.departement.nom)}</a></li>
  <li><a href="${lien('/explorer/ue', { dep })}">Les fonds européens dans le département ${h(geo.departement.nom)}</a></li>
  <li><a href="${fragmentDepartement(dep, geo.departement.nom)}">Les communes du département ${h(geo.departement.nom)}</a></li>
  <li><a href="${lien('/local/croiser', { insee })}">Comparer ${h(g.nom)} avec des communes qui se ressemblent</a></li>
  <li><a href="#/local">Choisir une autre commune</a></li>
</ul>
${fichiers}
${partPersonnelle()}`
  // Investissement réalisé et délibérations publiées : ajouté par le navigateur seulement (rien au HTML prérendu).
  if (typeof IntersectionObserver !== 'undefined') void import('./commune_investissement').then((m) => m.brancher(cible, { insee, dep, nom: g.nom, siren: g.siren ?? null, epci: g.epci, nomEpci: epci?.nom ?? null })).catch((e) => console.error(e))

  const remplir = (id: string, html: string) => {
    const z = cible.querySelector<HTMLElement>(`#${id}`)
    if (!z) return
    z.innerHTML = html
    z.removeAttribute('aria-busy')
    z.classList.remove('section-attente')
    appliquerLargeurs(z)
  }

  const budgets = (async () => {
    const seule = enPrerendu()
    const [bc, be, bd, br] = await Promise.all([
      chargerSiPresent<Budgets>(`local/budgets/communes/${dep}.json`),
      epci && !seule ? chargerSiPresent<Budgets>(`local/budgets/epci/${epci.departement_siege}.json`) : Promise.resolve(null),
      seule ? Promise.resolve(null) : chargerSiPresent<Budgets>('local/budgets/departements.json'),
      seule ? Promise.resolve(null) : chargerSiPresent<Budgets>('local/budgets/regions.json'),
    ])
    const commune = bc?.collectivites[insee]
    const ep = g.epci && be ? be.collectivites[g.epci] : null
    const bloc = g.epci && be?.bloc_communal_consolide ? be.bloc_communal_consolide[g.epci] : null
    const dpt = bd?.collectivites[g.departement]
    const reg = br?.collectivites[g.region]
    remplir(
      'sec-budgets',
      `${commune && bc ? clesBudget(bc, commune) : ''}${commune && bc ? blocBudget(bc, commune, `Le budget ${deCommune(commune.nom)}`, true, 'commune') : absent('Budget de la commune non disponible.')}
${bloc && be ? blocBudget(be, bloc, `Le bloc communal (communes et intercommunalité, sans double compte)`, false) : ep && be ? blocBudget(be, ep, `L’intercommunalité : ${ep.nom}`, false, 'epci') : ''}
${dpt && bd ? blocBudget(bd, dpt, `Le département : ${dpt.nom}`, false, 'departement') : ''}
${reg && br ? blocBudget(br, reg, `La région : ${reg.nom}`, false, 'region') : ''}`,
    )
  })()

  // Fichiers plus bas dans la page : demandés après les budgets pour ne pas leur prendre la bande passante.
  const locales = budgets.then(async () => {
    if (enPrerendu()) return
    const [dot, taux, dec] = await Promise.all([
      chargerSiPresent<{ source: string; millesime: string; annees: string[]; communes: Record<string, { eur: Record<string, Record<string, number>> }>; investissement_etat: Record<string, Record<string, { total: number; nb_projets: number; projets: [string, string | null, number, number][] }>> }>(`local/dotations/communes/${dep}.json`),
      chargerSiPresent<{ source: string; colonnes: string[]; communes: Record<string, Record<string, number[]>> }>(`local/taux/${dep}.json`),
      chargerSiPresent<{ source: string; limites: string; collectivites: Record<string, { type: string; code: string; nom: string; lignes: number; total_eur: number; annees: string[] }> }>('local/decisions/index.json'),
    ])
    const d = dot?.communes[insee]
    const t = taux?.communes[insee]
    const inv = dot?.investissement_etat[insee]
    const subv = dec ? Object.values(dec.collectivites).filter((c) => c.type === 'commune' && c.code === insee) : []
    const derniereDot = d ? Object.keys(d.eur).sort().pop() : undefined
    const tExo = t ? Object.keys(t).sort().pop() : undefined
    const col = (k: string) => taux?.colonnes.indexOf(k) ?? -1
    remplir(
      'sec-dotations',
      d && derniereDot && dot
        ? `<div class="tableau-defile"><table><caption>Dotation globale de fonctionnement (DGF), euros</caption><thead><tr><th scope="col">Année</th><th scope="col" class="nombre">DGF totale</th><th scope="col" class="nombre">Par habitant</th></tr></thead><tbody>${Object.keys(d.eur)
            .sort()
            .reverse()
            .map((a) => `<tr><th scope="row">${a}</th><td class="nombre">${d.eur[a].dgf_totale !== undefined ? h(eur(d.eur[a].dgf_totale)) : '–'}</td><td class="nombre">${d.eur[a].dgf_totale !== undefined ? h(eur(d.eur[a].dgf_totale / g.population)) : '–'}</td></tr>`)
            .join('')}</tbody></table></div>
${
  inv
    ? `<h3>Subventions de l’État aux projets d’investissement</h3><ul>${Object.keys(inv)
        .sort()
        .reverse()
        .slice(0, 4)
        .map((a) => `<li>${a} : ${h(eurLisible(inv[a].total))} pour ${inv[a].nb_projets} projet${inv[a].nb_projets > 1 ? 's' : ''}${inv[a].projets[0]?.[1] ? ` (dont « ${h(inv[a].projets[0][1])} »)` : ''}</li>`)
        .join('')}</ul>`
    : ''
}${source(dot.source, dot.millesime)}`
        : absent('Dotations non disponibles.'),
    )
    remplir(
      'sec-taux',
      t && tExo && taux
        ? `<div class="tableau-defile"><table><caption>Taux votés en % (commune, intercommunalité et taxes annexes)</caption><thead><tr><th scope="col">Année</th><th scope="col" class="nombre">Taxe foncière bâti</th><th scope="col" class="nombre">Taxe foncière non bâti</th><th scope="col" class="nombre">Taxe d’habitation (résidences secondaires)</th><th scope="col" class="nombre">Ordures ménagères</th></tr></thead><tbody>${Object.keys(t)
            .sort()
            .reverse()
            .map(
              (a) =>
                `<tr><th scope="row">${a}</th>${['tfb_global', 'tfnb_global', 'thrs_global', 'teom_taux_plein']
                  .map((k) => `<td class="nombre">${col(k) >= 0 && t[a][col(k)] !== null && t[a][col(k)] !== undefined ? h(pct(t[a][col(k)], 2)) : '–'}</td>`)
                  .join('')}</tr>`,
            )
            .join('')}</tbody></table></div>${source(taux.source)}`
        : absent('Taux non disponibles.'),
    )
    remplir(
      'sec-subventions',
      `${
        subv.length
          ? `<ul>${subv.map((s) => `<li>${h(s.nom)} : ${h(eurLisible(s.total_eur))} sur ${s.lignes} ligne${s.lignes > 1 ? 's' : ''} publiées${s.annees.length ? ` (${h(s.annees.join(', '))})` : ''}</li>`).join('')}</ul>`
          : '<p>Aucune liste de subventions publiée en données ouvertes pour cette commune.</p>'
      }
${dec ? `<p class="aide">${h(dec.limites)}</p>` : ''}`,
    )
  })
  brancherProjets(cible, { insee, nom: g.nom })
  // Données par département (territoires, local_satellites) : projets aidés par l'État, logement social, organismes.
  const territoires = budgets.then(async () => {
    if (enPrerendu()) return
    const [ter, syn, ccas, mob, eau] = await Promise.all([
      chargerSiPresent<Territoire>(`territoires/${dep}.json`),
      chargerSiPresent<FichierSyndicats>(`local_satellites/syndicats/${dep}.json`),
      chargerSiPresent<FichierCcas>(`local_satellites/ccas/${dep}.json`),
      chargerSiPresent<FichierMobilite>(`local_satellites/mobilite/${dep}.json`),
      chargerSiPresent<FichierEau>(`local_satellites/eau/${dep}.json`),
    ])
    let projets = absent('Projets non disponibles.')
    if (ter) {
      // Un bénéficiaire (l'intercommunalité) peut être publié dans le fichier d'un autre département.
      const refs = ter.investissement_etat.par_commune[insee] ?? []
      const autres = [...new Set(refs.map(([, d]) => d).filter((d) => d !== dep))]
      const fichiers = new Map<string, Territoire | null>([[dep, ter]])
      for (const d of autres) fichiers.set(d, /^(\d{2,3}|2[AB])$/.test(d) ? await chargerSiPresent<Territoire>(`territoires/${d}.json`) : null)
      const benef = refs
        .map(([id, d]) => fichiers.get(d)?.investissement_etat.beneficiaires.find((b) => b.id === id))
        .filter((b): b is Beneficiaire => !!b)
        .sort((a, b) => (a.type === 'commune' ? 0 : 1) - (b.type === 'commune' ? 0 : 1) || a.nom.localeCompare(b.nom, 'fr'))
      projets = blocInvestissementCommune(benef, ter)
    }
    remplir('sec-projets-etat', projets)
    remplir('sec-sru', ter ? blocSruCommune(ter.sru?.communes[insee], ter) : absent('Inventaire non disponible.'))
    remplir('sec-organismes', blocOrganismesCommune(insee, syn, ccas, mob, eau))
  })
  const suite = Promise.all([locales, territoires]).then(() => undefined)
  return {
    ...metaCommune(g.nom, dep, geo.departement.nom, g.population),
    adresse: fragmentCommune(insee, g.nom, g.population),
    fil: [
      { nom: geo.departement.nom, fragment: fragmentDepartement(dep, geo.departement.nom) },
      { nom: g.nom, fragment: fragmentCommune(insee, g.nom, g.population) },
    ],
    suite: suite.catch((e) => {
      console.error(e)
      cible.querySelectorAll<HTMLElement>('.section-donnees[aria-busy]').forEach((z) => {
        z.innerHTML = absent()
        z.removeAttribute('aria-busy')
        z.classList.remove('section-attente')
      })
    }),
  }
}
