# fr-strat collecte, C6 : élargir la collecte au maximum de sources françaises

Demande : « la collecte doit se faire sur le maximum de sources possible (en relation avec le contexte
français) ». Recherche SkillDB faite le 14/12/2026 (catalogue interrogé via skilldb.dev) : aucun skill
propre aux sources françaises ; les skills génériques retenus comme références de méthode sont listés en
fin de document. Les sources ci-dessous viennent d'une recherche directe sur data.gouv.fr et de sondes
réelles le 14/12/2026.

Méthode imposée : skills de projet `open-data-fr`, `collecte-web-scraping`, `collecte-pipeline-donnees`
(`.claude/skills/`). Une source = un module `frstrat/collecte/sources/<nom>.py` (parse pur + collect),
fixture réelle anonymisée, tests, ligne dans `frstrat/docs/SOURCES.md`, réglage dans
`config/fr/settings.yaml`. Aucune donnée de personne physique publiée (masquage fail-safe existant).

## Lot 1 : aides avec bénéficiaire (table `aides`)

| Source | Accès vérifié | Apport | Règles |
|---|---|---|---|
| `scdl_subventions` : subventions des collectivités au format national SCDL | data.gouv `?schema=scdl/subventions` : 52 jeux | aides régionales, départementales, communales avec SIRET (associations surtout, entreprises aussi) | itérer sur tous les jeux du schéma, ressource CSV la plus récente de chacun ; colonnes SCDL (`idBeneficiaire`, `montant`, `dateConvention`, `objet`, `nature`, `nomAttribuant`) ; `source` = `scdl_subventions`, `dispositif_source` = `nomAttribuant` ; une ressource illisible est sautée et comptée, pas d'échec de toute la source |
| `france_relance` : lauréats France Relance | data.gouv `601aa4ef5f65a4e389cb9792` (CSV, maj 14/12/2026), `604b41376268c26e7f983c50`, `63ca4ba359801bcd8e64bd98` | historique 2020-2022 (rénovation énergétique, transformation numérique) | lire chaque ressource tabulaire ; SIRET/SIREN si présent, sinon masquée par construction |
| `kohesio` : bénéficiaires FEDER / FSE+ / FTJ en France | `kohesio.ec.europa.eu` (hôte autorisé ; chemin d'API à trouver : export de données publié par la Commission, pas l'API interne de l'application) | couverture nationale des fonds de cohésion | si seule l'API interne de l'application existe, ne pas l'utiliser : documenter et passer |
| `fts_fr` : bénéficiaires français des subventions directes de l'UE | `eustrat/sources/fts.py` existant (ec.europa.eu) | LIFE, Erasmus+, CEF, Innovation Fund… | réutiliser le lecteur d'eu-strat, filtrer pays = FR ; SIREN depuis le n° de TVA s'il existe |
| `cdc_laureats` : Caisse des Dépôts (France 2030 « démonstrateurs ville durable », Plan de relance BdT) | `opendata.caissedesdepots.fr` (ODS v2.1, 2 jeux « lauréats » + mesures phares) | France 2030 partiel | lauréats → `aides` si montant et identifiant ; mesures agrégées → `contexte` |

## Lot 2 : contexte (table `contexte`)

| Source | Accès vérifié | Indicateurs |
|---|---|---|
| `insee_creations` | `api.insee.fr/melodi/file/DS_SIDE_CREA_ENT_SERIES/DS_SIDE_CREA_ENT_SERIES_CSV_FR` (zip CSV) | créations d'entreprises, annuel France (et par secteur si présent) |
| `bodacc` | `bodacc-datadila.opendatasoft.com` (ODS v2.1, 9 jeux) | procédures collectives par année (et par département), agrégées : aucune annonce individuelle publiée |
| `insee_defaillances` | INSEE BDM : chercher l'idbank « défaillances d'entreprises » dans `api.insee.fr/series/BDM/V1/dataflow` | défaillances annuelles |
| `eurostat` (+ `nrg_pc_205`) | jeu ajouté à la source existante, filtre explicite | prix de l'électricité pour les entreprises |

## Lot 3 : référentiel des dispositifs (nouvelle table `dispositifs`)

| Source | Accès | Usage |
|---|---|---|
| Base des aides aux entreprises (DGE / ISM) | data.gouv `5ac5d2e5c751df3f642710f7` (ressources republiées hors liste d'hôtes : à sonder, ne pas ajouter de miroir tiers sans accord) | catalogue des dispositifs ouverts (financeur, type, thématique) pour la Task 5 |
| Aides-territoires | API sur jeton (401) | seulement si un jeton est fourni via `request_credential` |

## Écartés (à garder dans SOURCES.md)

Commande publique (DECP) : marchés, pas des aides. Listes communales isolées hors SCDL : couvertes par
le lot 1 dès qu'elles suivent le schéma. Republications par des tiers (datapublic.ai, cquest) : on prend
la source officielle. TAM, Bpifrance, Légifrance, budget.gouv : inchangé (voir open-data-fr).

## Ordre et critères d'acceptation

1. Lot 2 (rapide, faible risque), puis lot 1 dans l'ordre du tableau, puis lot 3.
2. Pour chaque source : sonde (`scripts/sonde.py`), docstring de correspondance, tests verts sans réseau,
   essai réel `python -m frstrat.collecte --sources <nom>`, manifeste sans alerte inattendue.
3. Mise à jour de `open-data-fr/references/sources.md`, de `SOURCES.md`, du README.
4. Le tableau de bord et les actualités prennent les nouvelles sources sans code spécifique (noms lisibles
   ajoutés à la table de libellés).

## Skills SkillDB consultés (aperçus seulement)

- Building a Polite Crawler — https://skilldb.dev/skills/bot-traffic-and-crawler-defense-skills/building-a-polite-crawler
  (identification, robots.txt, requêtes conditionnelles ETag/If-Modified-Since, Retry-After) : la piste des
  requêtes conditionnelles est à reprendre pour les gros fichiers hebdomadaires.
- Data Pipeline (web scraping) — https://skilldb.dev/skills/web-scraping-skills/data-pipeline
- Data Pipeline Architecture — https://skilldb.dev/skills/data-engineering-skills/data-pipeline-architecture
  (idempotence, backfill, contrats de données)
- Data Quality — https://skilldb.dev/skills/data-engineering-skills/data-quality (fraîcheur, contrôles)
- Écarté : « Web Scraping at Scale » et « Anti Detection » (contournement de détection, proxys) :
  contraire à la règle du projet.
