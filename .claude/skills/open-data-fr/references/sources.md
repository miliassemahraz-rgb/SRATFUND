# Points d'entrée vérifiés (décembre 2026)

Tous sans clé, sauf mention. Requêtes vérifiées le 14/12/2026 sauf « non sondé ». Toujours via `eustrat.http.fetch` / `fetch_json` (1 requête/s/hôte).
Les URL actives de la collecte sont dans `config/fr/settings.yaml` (`collecte.sources`) : c'est la
référence si ce fichier et la config divergent.

## Sommaire

1. data.gouv.fr
2. Opendatasoft (data.economie.gouv.fr, enseignementsup, Webstat)
3. ADEME data-fair
4. INSEE BDM
5. Eurostat
6. Recherche d'entreprises (Sirene)
7. CORDIS
8. Jeux utilisés par la collecte

## 1. data.gouv.fr

- Recherche : `https://www.data.gouv.fr/api/1/datasets/?q=aides+entreprises&page_size=20`
- Jeu : `https://www.data.gouv.fr/api/1/datasets/<id>/` → `resources[]` (`url`, `format`,
  `last_modified`, `title`). Le Fonds Vert publie un CSV par année : choisir par `title`.
- Producteur : `?organization=<id>` ; tri : `&sort=-last_modified`.
- Licence dans le champ `license` (`lov2` = Licence Ouverte 2.0, `odc-odbl`, `notspecified`).
- Tabulaire (aperçu d'une ressource CSV, non sondé) : `https://tabular-api.data.gouv.fr/api/resources/<rid>/data/?page_size=50`.

## 2. Opendatasoft (explore v2.1)

Base : `https://<portail>/api/explore/v2.1/catalog/datasets`

- Catalogue filtré : `?where=search("minimis")&limit=20`
- Métadonnées : `/<dataset_id>` (champs, licence, `modified`)
- Export complet : `/<dataset_id>/exports/csv` (séparateur `;`, BOM UTF-8) ou `/exports/json`
- Échantillon : `/<dataset_id>/records?limit=20` (plafonné, ne pas paginer pour tout lire)

**`robots.txt` de ces portails déclare `Disallow: /api/` pour les agents génériques** (la sonde le signale). Décision du 14/12/2026 (`frstrat/docs/SOURCES.md`, « Décision robots.txt ») : `robots.txt` régit l'exploration ; un téléchargement ciblé d'une URL que le producteur publie comme accès officiel au jeu (ressource data.gouv, export, API explore documentée) est admis, à raison d'une exécution par semaine, 1 requête/s/hôte, sans énumération, avec le moins de requêtes possible (agrégation ou export unique plutôt que pagination). Aucun parcours de pages. Voir le skill `collecte-web-scraping` § 2.

Portails : `data.economie.gouv.fr` (de minimis, PLF, France Relance), `data.enseignementsup-recherche.gouv.fr`
(agréments CIR/CII, R&D des entreprises), `webstat.banque-france.fr` (43 602 jeux ; format des séries à explorer).

## 3. ADEME data-fair

- Export CSV complet : `https://data.ademe.fr/data-fair/api/v1/datasets/les-aides-financieres-de-l'ademe/convert`
- Schéma : `https://data.ademe.fr/data-fair/api/v1/datasets/<slug>/schema`
- Lignes : `/lines?size=100&q=<texte>` (pour sonder seulement)

## 4. INSEE BDM (SDMX, sans jeton)

- Série : `https://api.insee.fr/series/BDM/V1/data/SERIES_BDM/<idbank>` → XML SDMX ; observations dans
  les éléments `Obs` (`TIME_PERIOD`, `OBS_VALUE`), date de mise à jour dans l'attribut `LAST_UPDATE`.
- Filtre de période : `?startPeriod=2018-01` (vérifié). Plusieurs séries : `<idbank1>+<idbank2>` (syntaxe SDMX, non sondée).
- Climat des affaires tous secteurs : `001565530`. Défaillances d'entreprises : série `001656164` (trimestriel,
  France, brut ; flux `DEFAILLANCES-ENTREPRISES`, liste des flux : `https://api.insee.fr/series/BDM/V1/dataflow/FR1/all`).
- Créations d'entreprises (Melodi, zip CSV) : `https://api.insee.fr/melodi/file/DS_SIDE_CREA_ENT_SERIES/DS_SIDE_CREA_ENT_SERIES_CSV_FR`
  (colonnes `ACTIVITY`, `FREQ`, `GEO_OBJECT`, `LEGAL_FORM`, `SEASONAL_ADJUST`, `TIME_PERIOD`, `OBS_VALUE`).

## 5. Eurostat (JSON-stat 2.0)

- `https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<code>?geo=FR&format=JSON&lang=fr`
- Jeux suivis : `nama_10_gdp` (PIB), `sts_inpr_a` (production industrielle), `irt_lt_mcby_a` (taux
  longs), `rd_e_gerdtot` (R&D), `nrg_pc_205` (prix de l'électricité pour les entreprises, semestriel : `nrg_cons=MWH20-499&tax=X_VAT&currency=EUR`). Filtrer chaque dimension (`unit=`, `na_item=`…) sinon la réponse est grosse.
- Métadonnées / dimensions : `.../dissemination/statistics/1.0/data/<code>?geo=FR&lastTimePeriod=1`.

## 6. Recherche d'entreprises (Sirene)

- `https://recherche-entreprises.api.gouv.fr/search?q=<SIREN>` → `results[0]` :
  `siren`, `nature_juridique`, `activite_principale`, `section_activite_principale`,
  `tranche_effectif_salarie`, `categorie_entreprise`, `date_creation`, `etat_administratif`,
  `siege.region`, `siege.departement`.
- Nature juridique `1xxx` = entrepreneur individuel (personne physique) → masquer ; `7xxx` = public.
- 1 requête/s : ~3 600 SIREN/heure ; d'où le cache incrémental (`sources/sirene.py`, 90 jours).

## 7. CORDIS

- `https://cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip` (mensuel ; `project.csv`,
  `organization.csv`). Français privés : `country == "FR"` et `activityType == "PRC"` ; SIREN depuis
  `vatNumber` `FRkk<SIREN>` ; dispositif = `fundingScheme`. Lecture : `eustrat.sources.cordis.read_cordis_csv`.

## 8. Jeux utilisés par la collecte

| Source | Identifiant | Rôle |
|---|---|---|
| ADEME aides financières | data.gouv `640afdff7a07961cdc232d19` | cible (aides avec SIRET) |
| Fonds Vert | data.gouv `66a215a463a9da4fb801b8cf` | cible (surtout collectivités) |
| Registre de minimis | data.gouv `6970b7d98239ebec02a4c6df` / ODS `aides_minimis` | contexte et ciblage (2026 seulement) |
| CORDIS Horizon Europe | zip ci-dessus | cible (PRC français) |
| PLF par destination | ODS `plf25-depenses-2025-selon-destination`, `plf-2024-…`, `plf-2023-credits_destination_nature` | contexte budget (programmes 134, 172, 174, 181, 192, 345, 424/425…) |
| Eurostat | 5 jeux ci-dessus | contexte macro |
| INSEE | `001565530` (climat), `001656164` (défaillances), Melodi `DS_SIDE_CREA_ENT_SERIES` (créations) | contexte conjoncture |
| Sirene | Recherche d'entreprises | profil bénéficiaires, masquage |
| Subventions des collectivités (SCDL) | data.gouv `?schema=scdl/subventions` (52 jeux ; ressources CSV `type=main`) | cible (aides avec SIRET, hétérogène) |
| FTS (subventions directes UE) | `ec.europa.eu/budget/financial-transparency-system/download/<année>_FTS_dataset_en.xlsx` | cible (FR, hors Horizon) |
| BODACC (procédures collectives) | ODS `bodacc-datadila.opendatasoft.com`, jeu `annonces-commerciales` ; requête d'agrégation : `select=count(*) as n, max(dateparution) as derniere`, `group_by=year(dateparution) as annee`, `where=familleavis="collective" and typeavis="annonce" and jugement like '%"famille": "Jugement d\'ouverture"%'` (sous-type seulement dans le texte JSON de `jugement`) | contexte (ouvertures par année de parution, une requête) |
| Caisse des Dépôts, plan de relance | ODS `opendata.caissedesdepots.fr`, jeu `plan-de-relance-volets-geres-par-la-bdt` (export CSV) ; les jeux « lauréats » (`liste-des-laureats`, `v0_ami-france-2030-dtaa-copie`) n'ont pas de SIREN | contexte (réalisé cumulé 2020-2023, figé) |
| Appels à projets, UE (eu-strat) | fichier local `results/q1/<version>/links.parquet` (colonnes `topic_id`, `title`, `opening_date`, `budget_eur`, `url`), aucune requête | AAP (ouverture et budget, pas de clôture) |
| Région Île-de-France, aides et appels à projets | data.gouv `5ee1acbe92bb5d9e13179ef2` ; export `https://data.iledefrance.fr/api/explore/v2.1/catalog/datasets/aides-appels-a-projets/exports/csv?use_labels=true` (`Date ouverture`, `Date clôture`, `Date début future campagne`) | AAP (dates d'ouverture et de clôture) |
| Région Occitanie, aides et appels à projets | data.gouv `5bd89d5906e3e738ef8c0eba` ; export `https://data.laregion.fr/api/explore/v2.1/catalog/datasets/aides-et-appels-a-projets-de-la-region-occitanie/exports/csv?use_labels=true` (colonne `Type` : Aides, Appels à projets, AMI ; aucune date d'appel) | AAP (sans dates) |
| ANR, investissements d'avenir et France 2030 (DGPIE) | data.gouv `60ca244980d5c4f0aecd07d1` ; ressource CSV « projets » `aca6972b-577c-496a-aa26-009f81256dcb` (adresse horodatée, à résoudre par l'API data.gouv) ; le fichier « partenaires » contient des noms de chercheurs : ne pas le lire | AAP (éditions par action, projets retenus) |
| Catalogue des aides à la transition écologique des entreprises | data.gouv `6859c780b3bad4fe6445a50e` ; ressource CSV `5bd8053f-35fa-439d-bf5e-4ae8cdbdb1e3` (`date_ouverture`, `date_cloture`, `porteurs` JSON) | AAP (ADEME, Bpifrance, CCI, régions : 14 dispositifs à clôture) |

Écartés (C7) : Aides-territoires (401, jeton), ANR DGDS (CSV de 143 Mo, connexion coupée par le proxy ; le jeu historique ESR `fr-esr-aap-anr-projets-retenus-participants-identifies` s'arrête en 2016). Note de sonde : la recherche data.gouv (`/api/1/datasets/?q=`) renvoie 0 résultat pour certaines requêtes de plusieurs mots et coupe parfois la connexion ; réessayer avec un mot simple (« AAP », « ANR », « Bpifrance »). Les hôtes `data.iledefrance.fr` et `data.laregion.fr` ne sont pas dans la liste d'autorisation par défaut de l'environnement `sratfund-fr` (ajoutés le 14/12/2026).
