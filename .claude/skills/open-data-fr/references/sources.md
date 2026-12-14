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

**Attention : `robots.txt` de ces portails déclare `Disallow: /api/` pour les agents génériques** (la sonde le signale) ; préférer le même fichier sur data.gouv.fr ou l'hôte du producteur, et ne pas collecter un chemin interdit sans accord. BODACC : API Opendatasoft interdite, flux XML DILA hors liste d'hôtes.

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
