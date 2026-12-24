# frstrat.collecte : collecte hebdomadaire

## Fonctionnement

Chaque source est un module (`sources/<nom>.py`) avec une fonction `parse` pure et une fonction `collect` (réseau
via `eustrat.http` : 1 requête/s/hôte, User-Agent `fr-strat-collecte/0.1 (open data reuse)`). `run.hebdo` enchaîne
les sources actives, normalise, déduplique, masque les personnes physiques, contrôle la qualité, écrit
`data/fr/collecte/<AAAA-Sss>/` (Parquet + `manifest.json`), met à jour `LATEST` et écrit le journal des
nouveautés par rapport à la semaine précédente. Relancer la même semaine reconstruit la même version.

Une source en échec n'arrête pas les autres : la semaine est « partielle » et reprend la dernière version valide de
la source (`reprise_de` dans le manifeste). Une issue GitHub est ouverte si une source échoue, perd plus de 20 %
de lignes ou change de colonnes.

## Sources

Actives : `ademe`, `fonds_vert`, `minimis` (contexte et ciblage seulement), `cordis_fr`, `eurostat`,
`insee_climat`, `insee_creations`, `insee_defaillances`, `bodacc` (ouvertures de procédures collectives par année, une requête d'agrégation, aucune annonce individuelle), `cdc_laureats` (réalisé cumulé du plan de relance de la Banque des Territoires, en contexte : aucun jeu de lauréats de la Caisse des Dépôts n'a d'identifiant), `scdl_subventions` (subventions des collectivités, schéma SCDL, une ressource illisible est sautée et comptée), `subv_regions` (subventions attribuées par sept Régions : colonnes utiles seulement, noms de bénéficiaires jamais lus ; SOURCES.md § 8.12), `fts_fr` (subventions directes de l'UE à des bénéficiaires français, hors Horizon), `aap_eu`, `aap_idf`, `aap_occitanie`, `aap_anr_dgpie`, `aap_tee` (appels à projets, table `aap` : une ligne par édition d'appel, catalogues officiels avec dates quand elles existent ; `aap_eu` lit en local les appels d'eu-strat ; aucun nom ni contact de personne), `budget_plf`, `sirene` (incrémental, cache par SIREN, au plus `max_par_semaine` nouveaux SIREN,
rafraîchis après 90 jours). `tam` est désactivée tant qu'aucun export n'est fourni. Configuration :
`config/fr/settings.yaml` (section `collecte`). Seules des API ouvertes et des fichiers publiés sont utilisés ; les portails Opendatasoft (`Disallow: /api/`) ne sont lus que par téléchargement ciblé de l'accès officiel du jeu (`frstrat/docs/SOURCES.md`, « Décision robots.txt »).

### Nettoyage avant insertion (HF-94) et nouvelles sources (HF-95)

Avant la validation, la déduplication entre sources et l'écriture, chaque source d'aides passe par `nettoyage.py`
(règles dans `config/fr/nettoyage.yaml`, statut approuvé) : identifiants corrigés (Luhn, zéros restaurés, « NR » vers
absent), dates et années hors plage mises en quarantaine, montants nuls en quarantaine, négatifs compensés avec
l'aide correspondante ou gardés comme ajustements signalés, montants extrêmes ou ronds signalés (jamais supprimés),
doublons intra-source retirés si exacts, signalés si probables, nature du montant (attribué, voté, versé,
équivalent-subvention, contribution UE) et seuil de publication. Les lignes écartées vont dans la table
`quarantaine` (version, source, identifiant d'aide, motif, année, montant : aucun nom ni identifiant de personne).
Le bilan par source est dans le manifeste (`nettoyage`) et affiché dans « Qualité des données ». Les séries de
prévision n'additionnent jamais les avances remboursables ni les coûts totaux (`lecture.load_aides_series`).

Sources ajoutées : `annexe_jaune`, `occitanie_subventions`, `idf_associations`, `idf_entreprises`,
`cdc_subventions`, `ademe_programmes_etat`. Sirene en masse : extrait mensuel du fichier StockUniteLegale
(`sirene_stock.py`, cache `data/fr/cache/sirene_stock/`), qui réduit les SIREN « masque non vérifié ».

## Calendrier et publication

Tâche planifiée Claude Code chaque lundi : `bash scripts/hebdo_fr.sh` (identité git, venv, restauration depuis
`donnees-fr`, collecte, publication). Branche `donnees-fr` : un commit orphelin unique (`collecte/<version>/` pour
la dernière version et la précédente, `collecte/LATEST`, `LATEST`, `cache_sirene.parquet`), poussé en
`--force-with-lease` ; l'historique des données n'est pas conservé. Le journal
(`results/fr/collecte/journal/<version>.md|json`) est commité sur la branche de travail. Les données ne sont jamais
commitées sur la branche de travail. Un échec du script ouvre une issue « Collecte hebdomadaire en échec : <étape> ».

## Lecture par la plateforme

```python
from frstrat.collecte import lecture
lecture.sync()                       # si pas de données locales : fetch de donnees-fr
df = lecture.load("aides")           # aides, entreprises, contexte, budget, aap ; version=... pour une version précise
lecture.manifest()                   # sources, statuts, lignes, alertes
```

## Déposer un export TAM

Placer le fichier dans `data/fr/depot/tam/` (`*.csv` ou `*.xlsx`) puis passer `sources.tam.enabled: true` dans
`config/fr/settings.yaml`. Le dépôt n'est pas versionné (dossier `data/`).

## Règle de confidentialité

Les entrepreneurs individuels et autres personnes physiques sont masqués avant toute publication (aucun nom de
personne physique dans les tables publiées, le journal ou la branche `donnees-fr`). Sur une ligne masquée, le SIREN
devient `masque`, `objectif` (texte libre) et toute colonne dont le nom contient « nom » sont vidés ;
`dispositif_source` est conservé : c'est un nom de programme, de régime ou d'attribuant (ADEME `dispositifAide`,
Fonds Vert `demarche`, minimis `regime`, CORDIS `fundingScheme`, SCDL `nomAttribuant`, FTS programme), jamais une
personne.

## Tableau de bord

`python -m frstrat.collecte.tableau [--out CHEMIN] [--version V]` écrit `results/fr/collecte/tableau.html`, une page
autonome (gabarit `tableau_gabarit.html`, seules ressources externes : Google Fonts). Elle ne contient que des
agrégats : aucun SIREN, aucun nom de bénéficiaire, aucune ligne individuelle (ni la liste `plus_grosses` du journal).
`tableau.donnees()` renvoie ces agrégats en JSON ; tests : `tests/fr/test_collecte_tableau.py`.

### Actualités et sections

La page est dynamique : six sections (vue d'ensemble, actualités, sources, aides, entreprises, contexte),
navigation par hash (`#actualites`...). Le moteur `actualites.py` (pur, sans réseau) déduit des tables publiées
des faits observés, jamais de prévision ni de cause : dispositifs nouveaux, en forte hausse ou baisse, arrêtés ;
secteurs dont la part progresse ; sources (première collecte, reprise, colonnes, alertes) ; contexte ; budget ;
de minimis. Seuils en constantes en tête du module. Les actualités sont écrites dans le journal
(`journal/<version>.json`, clé `actualites`) et la page affiche celles de la version courante et des huit journaux
précédents (dédupliquées par id). Effectifs inférieurs à 3 supprimés ; aucun SIREN ni nom.

## Skills de projet

Trois skills Claude Code (`.claude/skills/`) encadrent tout travail sur cet outil, y compris la tâche
planifiée du lundi :

- `collecte-web-scraping` : acquisition respectueuse (fichier > API > HTML, débit, robots.txt, refus
  d'accès jamais contournés) et `scripts/sonde.py` pour sonder une nouvelle source ;
- `collecte-pipeline-donnees` : contrat d'un collecteur, ids stables, masquage, contrôles, versions,
  reprise, journal, lecture par la plateforme ;
- `open-data-fr` : où trouver les données ouvertes françaises et européennes, points d'entrée vérifiés,
  sources fermées connues.
