# fr-strat J0 : note de faisabilité des sources françaises

Version 0.1, 14 décembre 2026. Vérifications faites le 14 décembre 2026 par requêtes réelles ; chaque chiffre vient d'un script de `phase0_fr/` (nommé entre parenthèses). Les fichiers bruts sont dans `data/fr/raw/` (ignoré par git). Inspiré de `docs/SOURCES.md` d'eu-strat.

## Synthèse

1. **Utilisable aujourd'hui, avec SIREN** : ADEME (41 345 aides, 2021 à 2026, 99,3 % de SIRET), Fonds Vert (2023-2025, SIREN/SIRET), CORDIS (participants français privés, 2022-2026), registre de minimis (2026 seulement, 28 259 aides). Les jointures vers la base Sirene (API Recherche d'entreprises) fonctionnent : 30 SIREN sur 30 retrouvés pour chacune des trois sources testées, sur de petits échantillons de 30 (le taux réel peut être un peu plus bas), mais 8 des 30 bénéficiaires du registre de minimis sont des entrepreneurs individuels (personnes physiques) à masquer.
2. **Le TAM n'a pas pu être collecté** : le site est une application web à session, la recherche par formulaire n'a pas abouti avec un client HTTP simple et aucun export direct n'a été trouvé. Je n'ai pas automatisé de navigateur. Sans TAM, les grosses aides (≥ 100 k€ (seuil réglementaire non vérifié par sonde, HF-04)) de Bpifrance, des régions et de l'État ne sont pas visibles. C'est le trou principal.
3. **Bpifrance : aucune liste ouverte de lauréats trouvée** (le site data.bpifrance.fr n'a pas répondu à travers le proxy ; data.gouv ne contient que des indicateurs). France 2030 : une seule liste partielle (Caisse des Dépôts, « démonstrateurs ville durable »).
4. **Le budget par programme est partiel** : PLF 2023 à 2025 par programme et par action, exécution (RAP) 2024 et 2025 sous forme d'indicateurs de performance, budget vert PLF 2026 ; il manque les crédits PLF/LFI 2026 et PLF 2027 par programme (la source `budget_etat`, § 9, ajoute la LFI 2021 à 2023 et le PLF 2027 en subventions aux opérateurs). Le CIR ne publie en ouvert que des listes d'experts agréés, pas les montants.
5. **2026 n'est pas une année complète** pour la plupart des sources (ADEME : 3 497 aides contre 6 747 en 2025 ; TAM : délai de publication ; minimis : démarre en 2026). Conséquence : la fiabilité des prévisions ne peut pas être publiée sur 2026 ; je propose la validation croisée par famille de dispositifs (décision 1).
6. **Conséquence pour les prévisions** : jeux historiques de 3 à 4 années par dispositif (2022 ou 2023 à 2025) ; les prévisions 2027-2029 seront à bandes larges et marquées « non testé » pour les dispositifs récents. Contexte macro : Eurostat (4 séries annuelles jusqu'en 2025) et INSEE (climat des affaires, mensuel) sont utilisables ; les défaillances d'entreprises (INSEE), les séries Banque de France Webstat et la requête Eurostat `nrg_pc_205` restent à finaliser en Task 2.

## 1. Tableau des sources

| # | Source | Accès | Format | Années couvertes | Champs clés | SIREN/SIRET | Licence | Délai de publication |
|---|---|---|---|---|---|---|---|---|
| 1 | TAM (aides d'État) | `webgate.ec.europa.eu/competition/transparency/public`, sans clé, application web à session | HTML ; export non trouvé | non mesuré | bénéficiaire (identifiant, nom, type), région, secteur, instrument, objectif, montant nominal, élément d'aide, date d'octroi, autorité (liste lue sur le formulaire, pas sur des données) | identifiant national : présence non mesurée | non vérifiée | non mesuré |
| 2 | ADEME, aides financières | data.gouv `640afdff7a07961cdc232d19` ; CSV `data.ademe.fr/data-fair/api/v1/datasets/les-aides-financieres-de-l'ademe/convert` | CSV, 11,6 Mo | conventions 2021-01-22 à 2026-12-11 | date de convention, bénéficiaire, objet, dispositif, montant, nature, notification UE | SIRET 99,3 % | Licence Ouverte 2.0 | non mesuré (instantané unique ; dates jusqu'au 11/12/2026 mais 2026 à moitié de 2025) ; fichier mis à jour quotidiennement |
| 2b | Fonds Vert | data.gouv `66a215a463a9da4fb801b8cf` ; un CSV par année | CSV (+ XLSX) | 2023, 2024, 2025 | projet, bénéficiaire, forme juridique, montant engagé, commune, région | SIREN 100 % (2023), SIRET 97,7 % (2024), 100 % (2025) | Licence Ouverte 2.0 | annuel : fichier 2025 publié le 22/06/2026, soit environ 6 mois après la fin de l'année |
| 2c | Registre de minimis | data.gouv `6970b7d98239ebec02a4c6df` ; CSV `data.economie.gouv.fr/.../aides_minimis/exports/csv` | CSV, 4,8 Mo | octrois du 01/01/2026 au 10/12/2026 | régime, nom, montant (éq.-subvention), instrument, secteur NACE (98,2 %), commune, dates, autorité | SIREN 99,8 % | non précisée (« notspecified ») | médiane 37 jours entre octroi et publication |
| 3 | CORDIS Horizon Europe | `cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip`, sans clé | ZIP de CSV, 38,6 Mo | signatures 2021 (20 projets) à 2026-11-20 | pays, type d'activité, contribution UE, PME, date de signature, schéma de financement | n° de TVA 98,1 % des PRC français → SIREN | réutilisation Commission, attribution | non mesuré ; fichier mensuel, signatures jusqu'au 20/11/2026 |
| 4 | Budget de l'État | data.economie.gouv.fr (Opendatasoft) ; `budget.gouv.fr` bloqué (défi JavaScript) | JSON/CSV par jeu | voir § 6 | exercice, mission, programme, action, titre, AE, CP | sans objet | Licence Ouverte 2.0 (jeux consultés) | PLF publié à l'automne ; non mesuré pour l'exécution |
| 5 | CIR / CII | data.enseignementsup-recherche.gouv.fr | JSON/CSV | listes d'agréments ; R&D des entreprises jusqu'en 2024 | organismes et experts agréés ; dépenses de R&D | sans objet | Licence Ouverte 2.0 | R&D entreprises : année 2024 en novembre 2026, soit environ 11 mois |
| 6 | France Relance | data.economie.gouv.fr `france-relance-donnees-agregees`, `plan-de-relance-tableau-de-bord` | JSON/CSV | 2020-2021 (maj 2021) | mesure, indicateur, valeur, région, département | aucun (agrégé) | Licence Ouverte 2.0 | figé |
| 7 | Contexte | Eurostat (API), INSEE BDM (API sans jeton), Banque de France Webstat | JSON / SDMX XML | 2025 (annuel), 2026-11 (mensuel) | séries macro | sans objet | libres | Eurostat : maj du 09/12/2026 pour 2025 ; INSEE : mois m publié en m ; Webstat non mesuré |
| 7b | BODACC (procédures collectives, agrégées) | `bodacc-datadila.opendatasoft.com` API explore v2.1, une requête d'agrégation (décision robots.txt, § 8) | JSON | 2018-2026 (2026 incomplète) | ouvertures de procédures collectives par année de parution | sans objet (aucune annonce individuelle) | Licence Ouverte (DILA) | quotidien |
| 7c | Caisse des Dépôts, plan de relance (réalisé cumulé) | `opendata.caissedesdepots.fr`, export CSV (décision robots.txt, § 8) ; aucun jeu de lauréats avec identifiant | CSV | fin 2020 à fin 2023 (figé) | réalisé cumulé par volet, fin de trimestre | sans objet (agrégé) | Licence Ouverte 2.0 (Etalab) | figé (maj 04/02/2025) |
| 8 | Recherche d'entreprises | `recherche-entreprises.api.gouv.fr/search?q=<SIREN>`, sans clé | JSON | état courant | NAF, nature juridique, tranche d'effectif, catégorie, région du siège | clé d'entrée | Licence Ouverte 2.0 (Sirene) | sans objet (état courant) |
| 9 | Bpifrance | `data.bpifrance.fr` : pas de réponse à travers le proxy ; data.gouv : indicateurs seulement | — | — | — | — | — | — |
| 10 | Réglementation | Légifrance : défi anti-robot (HTTP 403) ; PISTE sur compte | — | — | — | — | — | — |
| 11 | Aides-territoires | API : 401 « JWT Token not found » | JSON | — | — | — | — | — |

## 2. Résultats par source

### 2.1 TAM (State Aid Transparency) — non collecté (`probe_tam.py`, `probe_tam5.py`, `probe_tam7.py`, `probe_tam8.py`, `probe_tam9.py`)

- Page d'accueil : écran de choix de langue, puis formulaire HTML `publicSearchForm` (POST `/public/search`, jeton CSRF). Champs vus : pays, régions d'autorité, titre et numéro de cas de la mesure, bénéficiaire (identifiant, nom, type), région, secteur d'activité, instrument, objectif, montant nominal, **élément d'aide** (équivalent-subvention), date d'octroi, autorité, entité mandatée, intermédiaire financier, Covid-19. Les champs voulus (identifiant national, NACE, taille, région, montant, instrument, objectif, date, autorité) existent donc ; la base juridique n'a pas été vue.
- Le serveur dépose un cookie de répartition de charge mal formé (`domain=;`) que `requests` ignore. En le conservant à la main (`probe_tam7.py`, `probe_tam8.py`), ce qui rétablit seulement un cookie de session que `requests` avait écarté, comme le ferait un navigateur, et ne touche à aucune protection (aucune authentification, aucun captcha, aucune limite de débit n'était en jeu), la page de résultats `/public/search/results` s'ouvre mais affiche « Cannot be null » : la recherche « France » n'est pas retenue en session. La route `/public/search/export` répond en JSON d'erreur (« Can not save user data because of errors »).
- Pas de captcha ni de mur de connexion constatés. Mais l'application dépend d'une session et de scripts, et aucun point d'export direct n'est documenté. Conformément à la consigne, je m'arrête : pas de navigateur automatisé ni de contournement.
- **Non vérifié** : plafond de lignes à l'export, délai de publication, seuil exact, licence. L'exemple d'eu-strat (FTS) montre qu'un export annuel existe pour les fonds de l'UE ; pour le TAM, il faudrait soit un export manuel fait par une personne (écran « Export »), soit une demande à `COMP-TAM-SUPPORT@ec.europa.eu` (adresse affichée sur la page).

### 2.2 ADEME, aides financières (`probe_ademe.py`, `probe_ademe_stats.py`)

Champs : attribuant et son SIRET, `dateConvention`, `referenceDecision`, `nomBeneficiaire`, `idBeneficiaire` (SIRET), `objet`, `dispositifAide`, `montant`, `nature` (toujours « aide en numéraire »), `conditionsVersement`, `datesPeriodeVersement`, `notificationUE`. Pas de NAF, de taille, de région ni de nature juridique : à reprendre dans Sirene.

| Année de convention | Aides | Montant (M€) |
|---|---|---|
| 2021 | 7 881 | 1 384,1 |
| 2022 | 8 210 | 1 673,8 |
| 2023 | 6 461 | 2 204,8 |
| 2024 | 8 549 | 2 209,1 |
| 2025 | 6 747 | 2 356,6 |
| 2026 | 3 497 | 2 518,0 |

- SIRET à 14 chiffres : 99,3 % ; manquants : 0,7 % ; aucun montant nul ou négatif sur 2022-2026 (33 464 lignes, 10 962,3 M€).
- `dispositifAide` renseigné pour 70,4 % des lignes (dispositifs les plus fréquents : Fonds Tourisme Durable 2 747 ; Tremplin pour la transition écologique des PME 2 025 ; Renouvellement forestier 1 978).
- `notificationUE = OUI` : 3 162 lignes (7,6 %), candidates au doublon avec le TAM.
- Le fichier est un instantané : l'historique des états antérieurs n'existe pas. Pour le test passé « au 31/12/2024 » on ne peut que filtrer par `dateConvention` ≤ 2024-12-31, sans savoir ce qui était déjà publié à cette date (fuite possible d'aides ajoutées ou corrigées plus tard). À noter dans les limites.
- Le montant 2026 (2 518 M€ pour 3 497 aides) est supérieur à celui de 2025 avec la moitié des lignes : quelques très grosses conventions pèsent. À inspecter en Task 2 (valeurs extrêmes).

### 2.3 Fonds Vert (`probe_fondsvert.py`, `probe_fondsvert_stats.py`)

| Année | Lignes | Montant engagé (M€) | Clé |
|---|---|---|---|
| 2023 | 10 782 | 1 956,4 | `siren` renseigné à 100 % |
| 2024 | 8 868 | 1 618,3 | `siret_beneficiaire` 97,7 % |
| 2025 | 5 590 | 874,7 | `siret_beneficiaire` 100 % |

Aucune colonne de date : l'année est celle du fichier. Les bénéficiaires sont surtout des collectivités (2025 : 3 027 communes sur 5 590 lignes ; 136 SAS) ; la part d'entreprises est faible. Utile comme contexte de dispositif, peu pour le ciblage d'entreprises.

### 2.4 Registre de minimis (`probe_deminimis.py`, `probe_deminimis_stats.py`)

Aides de minimis octroyées depuis le 01/01/2026 (secteurs général, SIEG, pêche et aquaculture ; autres secteurs plus tard selon le descriptif). 28 259 lignes, 303,4 M€, montant médian 2 500 €, p95 50 000 €. Champs : régime, nom et **identifiant (SIREN 9 chiffres, 99,8 %)**, montant (équivalent-subvention), instrument (85 % subvention directe), secteur NACE (98,2 % renseigné), commune, date d'octroi, de déclaration, de publication, autorité (DGE, DGDDI, DGFiP, régions Auvergne-Rhône-Alpes, Nouvelle-Aquitaine, etc.). Délai médian d'octroi à publication : 37 jours ; décembre 2026 : 212 lignes seulement (incomplet), novembre 2026 : 3 157. **Seule source avec petites aides, mais une seule année (2026)**, donc pas d'historique pour la prévision.

### 2.5 CORDIS Horizon Europe, participants français (`probe_cordis.py`, réutilise `eustrat.sources.cordis.read_cordis_csv`)

24 628 projets, 152 738 participants, 0 ligne illisible. 13 840 participations françaises, dont privées à but lucratif (`PRC`) : 4 725.

| Année de signature | PRC français | Projets | Contribution UE (M€) |
|---|---|---|---|
| 2021 | 2 | 2 | 9,4 |
| 2022 | 1 424 | 787 | 799,8 |
| 2023 | 1 146 | 644 | 452,7 |
| 2024 | 854 | 498 | 366,5 |
| 2025 | 536 | 273 | 366,2 |
| 2026 | 762 | 430 | 318,0 |

Dernière signature : 2026-11-20. SIREN dérivé du numéro de TVA (`vatNumber` renseigné à 98,1 %, format `FRkk<SIREN>` valide à 99,8 %) ; PME renseigné à 99,9 %. La baisse de 2022 à 2025 reflète les cohortes d'appels (première vague de signatures en 2022), pas forcément un recul de la participation française. Le programme Horizon Europe n'a pas d'équivalent avant 2021 dans ce fichier (H2020 collecté à part depuis le 20 décembre 2026 : voir 8.13).

### 2.6 Budget de l'État (`probe_budget.py`, `probe_budget2.py`, `probe_budget3.py`, `probe_datagouv.py`)

Voir § 6 (matrice). `www.budget.gouv.fr` répond par un défi JavaScript (Incapsula) : non utilisé, rien contourné.

### 2.7 CIR / CII (`probe_cir.py`, `probe_cir2.py`)

Le MESR publie en ouvert : listes d'experts, d'organismes et de bureaux de style agréés CIR (31 092 lignes, maj 02/12/2026), CII (5 031), CICo (417), ainsi que « Les moyens consacrés à la R&D par les entreprises » (342 lignes, dernière année 2024, statut « Définitif »). **Aucun jeu de montants de CIR/CII par année ou par taille d'entreprise trouvé** ; ces chiffres figurent dans les rapports (annexes budgétaires, dépense fiscale) hors données ouvertes. Pour le CIR comme dispositif, la seule piste ouverte est la dépense fiscale du PLF (jeu `plf-2024-vm-tome-2_depenses-fiscales`, 468 lignes, PLF 2024).

### 2.8 France Relance (`probe_cir.py`)

`france-relance-donnees-agregees` : 199 835 enregistrements, dernière mise à jour 2021-09-06 ; `plan-de-relance-tableau-de-bord` : 155 enregistrements, 2021-07-01. Données figées, agrégées par région/département (pas de bénéficiaire). Utilisables comme contexte 2020-2021, pas comme historique 2022-2026.

### 2.9 Contexte (`probe_contexte.py`, `probe_contexte2.py`)

- Eurostat (geo=FR) : `nama_10_gdp` jusqu'à 2025 (maj 09/12/2026), `sts_inpr_a` jusqu'à 2025, `irt_lt_mcby_a` jusqu'à 2025, `rd_e_gerdtot` jusqu'à 2025. `nrg_pc_205` : semestriel, dimensions `siec`, `nrg_cons`, `tax`, `currency`, `unit` (jusqu'à 2026-S1, maj 19/10/2026) ; mon filtre initial était faux, la requête filtrée définitive reste à écrire en Task 2.
- INSEE BDM : `api.insee.fr/series/BDM/V1/data/SERIES_BDM/<idbank>` répond **sans jeton** (HTTP 200, SDMX XML). Série 001565530 « Indicateur du climat des affaires, tous secteurs » : dernière valeur 2026-11 = 94,6 ; 59 observations mensuelles entre 2022-01 et 2026-11 (comptées sur les éléments `Obs` du SDMX, `probe_matrice.py`). **Défaillances d'entreprises : identifiant retrouvé en C6** (flux `DEFAILLANCES-ENTREPRISES`, série 001656164, voir § 8). Le téléchargement CSV de `www.insee.fr` a échoué (erreurs de proxy).
- Banque de France Webstat : l'API Opendatasoft `webstat.banque-france.fr/api/explore/v2.1/catalog/datasets` répond (43 602 jeux) sans clé ; le jeu `observations` et la clé de série testée n'existent pas : le format des séries reste à explorer.

### 2.10 Recherche d'entreprises (`probe_recherche_entreprises.py`, `probe_jointure.py`)

Sans clé. Champs utiles : `siren`, `nature_juridique`, `activite_principale` (NAF), `section_activite_principale`, `tranche_effectif_salarie`, `categorie_entreprise`, `date_creation`, `etat_administratif`, `siege.region`, `siege.departement`. Un échantillon de 60 SIREN ADEME (2022+) : 60 trouvés, tous en HTTP 200 sur 94 s à 1 requête par seconde (aucun en-tête de limite de débit renvoyé ; **débit supérieur non testé**, je m'en suis tenu à 1/s). Au rythme de 1/s, 50 000 SIREN distincts prendraient environ 14 heures : prévoir un cache disque et une collecte en plusieurs nuits, ou la base Sirene en fichier (data.gouv, non sondée).

Taux de jointure SIREN → Sirene par source (30 SIREN tirés au hasard par source) :

| Source | SIREN trouvés | Catégorie d'entreprise renseignée | 1er chiffre de la nature juridique (nombre de SIREN) |
|---|---|---|---|
| CORDIS PRC français (SIREN issu du n° de TVA) | 30/30 | 29/30 | 5 (sociétés commerciales) : 30 |
| Fonds Vert 2025 (SIRET → SIREN) | 30/30 | 30/30 | 7 (organismes publics, communes) : 27 ; 5 : 3 |
| Registre de minimis 2026 | 30/30 | 22/30 | 5 : 20 ; 1 (entrepreneur individuel) : 8 ; 6 : 1 ; 9 : 1 |
| ADEME (60 SIREN, 2022+) | 60/60 | non mesuré | non mesuré |

Échantillons de 30 : à lire comme un ordre de grandeur (script `probe_jointure.py`). Le registre de minimis contient donc 27 % d'entrepreneurs individuels sur cet échantillon : le masquage (HF-05) est indispensable.

### 2.11 Bpifrance, Aides-territoires, Légifrance

- `data.bpifrance.fr` : hôte autorisé mais aucune réponse (erreurs de proxy après reprises). data.gouv, recherche « Bpifrance » : 4 jeux dont aucun n'est une liste de lauréats (véhicules à faibles émissions, rapport de la Cour des comptes 2017). Bpifrance n'est donc visible qu'au travers du TAM (aides ≥ 100 k€ (seuil réglementaire non vérifié par sonde, HF-04)), de France 2030 et du registre de minimis.
- Aides-territoires : API protégée par jeton JWT (HTTP 401). Jeton à demander au service si le commanditaire le souhaite ; sinon écarté. Dataset connexe « Aides publiques à l'IA » (Wavoo, data.gouv `6b031c42fd4c963d7dba4b5e`) : catalogue de 73 dispositifs, pas de bénéficiaires.
- Légifrance : page protégée par un défi anti-robot (HTTP 403 « Just a moment »). Non contourné. Alternative : `config/fr/reglementation.yaml` tenu à la main (décision 5).
- Régional : data.gouv publie quelques listes de bénéficiaires FEDER/FSE (Bretagne `622fd789cb48ee52c9927462`, maj 05/05/2025) mais pas de couverture nationale ; régions Île-de-France et Pays de la Loire : listes anciennes (2017-2018).

## 3. Clés de jointure

| Source | Clé | Taux de présence mesuré |
|---|---|---|
| ADEME | `idBeneficiaire` = SIRET (14 chiffres) → SIREN | 99,3 % |
| Fonds Vert | `siren` (2023) ; `siret_beneficiaire` (2024-2025) | 100 % / 97,7 % / 100 % |
| Minimis | `identifiant_beneficiaire` = SIREN | 99,8 % |
| CORDIS | `vatNumber` `FRkk<SIREN>` | 98,1 % des PRC français |
| TAM | identifiant national du bénéficiaire (non mesuré) | — |

## 4. Dernière année complète, par source

| Source | Dernière année complète | Remarque |
|---|---|---|
| ADEME | **2024, par inférence** : déduite d'un seul instantané du fichier (volumes par année), sans mesure directe du retard de publication ; 2025 probablement presque complète, à confirmer | 2026 : 3 497 aides contre 6 747 en 2025 ; instantané unique, donc le retard de publication ne peut pas être mesuré directement. À mesurer par comparaison de deux instantanés (Task 2). |
| Fonds Vert | **2025** | fichier 2025 publié le 22/06/2026 ; le fichier 2026 n'existe pas encore |
| Minimis | aucune (2026 incomplète : décembre 212 lignes)  | un an d'historique seulement |
| CORDIS | 2025 ; 2026 en cours (signatures jusqu'au 20/11/2026) | mise à jour mensuelle |
| TAM | non mesurée | — |
| Eurostat | 2025 (annuel) | — |
| INSEE climat des affaires | 2026-11 | mensuel |
| MESR R&D entreprises | 2024 | — |
| Budget | PLF 2025 (crédits par programme) ; exécution RAP 2025 | voir § 6 |

## 5. Matrice dispositif × année (`probe_matrice.py`)

Cellule = nombre d'aides / montant en M€, par année d'octroi. La matrice complète ADEME par `dispositifAide` (123 dispositifs d'au moins 50 lignes sur 2022-2026, plus « sans dispositif » et « autres ») est dans **`frstrat/docs/matrice_ademe_dispositifs.md`** (générée par la sonde, 131 lignes) ; les 15 plus gros sont repris ci-dessous. 2026 est incomplète. L'ADEME montre que beaucoup de dispositifs sont des appels à projets qui s'ouvrent et se ferment : un dispositif actif sur 2022-2025 en continu est l'exception (Fonds Tourisme Durable jusqu'en 2024, Tremplin PME jusqu'en 2025, Renouvellement forestier 2024-2025). Les dispositifs récents ou arrêtés auront peu d'historique (HF-10).

### ADEME (extrait)

| Dispositif | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| (sans dispositif) | 3 047 / 562,6 | 910 / 269,3 | 636 / 212,2 | 413 / 435,0 | 259 / 406,5 |
| autres (< 50 lignes sur la période) | 1 096 / 384,6 | 1 083 / 613,5 | 1 027 / 726,9 | 842 / 797,2 | 1 154 / 1 508,9 |
| Fonds Tourisme Durable (restaurateurs et hébergeurs) | 984 / 16,3 | 865 / 11,2 | 898 / 16,1 | 0 | 0 |
| Tremplin pour la transition écologique des PME | 534 / 5,6 | 576 / 5,2 | 451 / 7,2 | 462 / 3,0 | 2 / 0,0 |
| Renouvellement forestier | 0 | 1 / 40,0 | 1 126 / 36,9 | 850 / 26,1 | 1 / 0,0 |
| Aides aux actions ponctuelles | 1 / 0,1 | 2 / 0,1 | 264 / 14,9 | 377 / 18,7 | 31 / 1,5 |
| Aides aux actions en faveur de la transition écologique | 296 / 17,0 | 150 / 14,2 | 2 / 0,4 | 1 / 0,2 | 0 |
| Étude de faisabilité en géothermie de surface et aérothermie | 0 | 153 / 1,9 | 231 / 3,5 | 58 / 0,7 | 0 |
| PACTE Industrie (parcours transition énergétique) | 0 | 3 / 0,0 | 50 / 0,6 | 140 / 1,7 | 228 / 2,5 |
| Études d'écoconception des produits et des services | 0 | 53 / 1,4 | 77 / 2,2 | 89 / 3,3 | 161 / 3,6 |
| Aides aux relais | 0 | 0 | 173 / 23,5 | 145 / 18,2 | 41 / 4,2 |
| Développer le vélotourisme | 0 | 43 / 0,7 | 101 / 1,5 | 184 / 3,0 | 0 |
| Fonds vert, Territoires d'industrie en transition écologique | 0 | 0 | 158 / 52,0 | 142 / 33,1 | 7 / 1,4 |
| Aides au changement de comportement | 0 | 0 | 0 | 0 | 278 / 17,8 |
| Contrat Chaleur Renouvelable | 1 / 2,0 | 42 / 96,1 | 78 / 133,2 | 66 / 94,8 | 36 / 30,9 |

### Autres sources

| Source / famille | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| ADEME toutes aides | 8 210 / 1 673,8 | 6 461 / 2 204,8 | 8 549 / 2 209,1 | 6 747 / 2 356,6 | 3 497 / 2 518,0 (incomplète) |
| Fonds Vert (toutes lignes) | — | 10 782 / 1 956,4 | 8 868 / 1 618,3 | 5 590 / 874,7 | — |
| Minimis (aucun historique avant 2026) | — | — | — | — | régime « Minimis » 27 738 / 276,6 ; « Minimis_Peche » 333 / 1,2 ; « Minimis_SIEG » 188 / 25,6 (partielle) |
| CORDIS PRC FR, HORIZON-RIA | 484 / 205,6 | 307 / 115,1 | 242 / 92,3 | 82 / 29,7 | 179 / 96,4 |
| CORDIS PRC FR, HORIZON-IA | 345 / 157,4 | 216 / 63,7 | 159 / 62,2 | 63 / 29,3 | 135 / 46,1 |
| CORDIS PRC FR, HORIZON-JU-IA | 165 / 228,3 | 138 / 114,3 | 77 / 61,6 | 124 / 227,5 | 42 / 30,9 |
| CORDIS PRC FR, HORIZON-JU-RIA | 87 / 27,6 | 167 / 57,7 | 101 / 30,9 | 85 / 25,9 | 148 / 79,8 |
| CORDIS PRC FR, HORIZON-EIC-ACC-BF (Accelerator) | 47 / 106,8 | 22 / 52,2 | 17 / 41,9 | 0 | 0 |
| CORDIS PRC FR, HORIZON-EIC | 34 / 20,3 | 40 / 29,5 | 37 / 18,7 | 31 / 24,7 | 13 / 12,4 |
| CORDIS PRC FR, HORIZON-CSA | 98 / 16,3 | 62 / 9,6 | 35 / 6,4 | 18 / 3,1 | 51 / 9,8 |
| CORDIS PRC FR, schémas MSCA (4 schémas : Cofund-D, DN, DN-JD, SE) | 95 / 3,2 | 139 / 6,8 | 108 / 5,7 | 88 / 4,5 | 128 / 7,0 |
| CORDIS PRC FR, autres schémas (moins de 50 lignes sur la période) | | | | | 313 lignes au total 2022-2026 |
| TAM | non collecté | | | | |
| Bpifrance | aucune source ouverte | | | | |

Le registre de minimis n'a **pas de colonne de base juridique** : seul le champ `regime` (Minimis, Minimis_Peche, Minimis_SIEG) est disponible. CORDIS : la colonne `legalBasis` existe dans `project.csv` mais n'a pas été dépouillée ; le schéma de financement (`fundingScheme`) sert de dispositif.

Conséquence : au mieux 3 années complètes par dispositif (2023-2025), 4 pour l'ADEME et CORDIS en agrégé ; 2022 absent pour le Fonds Vert (créé en 2023).

## 6. Budget de l'État par programme (`probe_budget2.py`, `probe_budget3.py`)

Jeux trouvés sur data.economie.gouv.fr (nombre d'enregistrements entre parenthèses) :

| Année | Jeu | État |
|---|---|---|
| LFI/PLF 2022 | `projet-de-loi-de-finances-initiale-pour-2022-lfi-2022` et trois jeux PLF 2022 | **0 enregistrement** : métadonnées seulement |
| LFI/PLF 2023 | `plf-2023-credits_destination_nature` (2 320) ; jeux « LFI 2023 » (`credits-ae-et-cp-votes-nomenclature-par-destination-et-nature-lfi-2023`, 2 322) | présents (mars 2023) |
| PLF 2024 | `plf-2024-depenses-2024-selon-nomenclatures-destination-et-nature` (2 392) ; dépenses pluriannuelles par titre (419) | présents |
| PLF 2025 | `plf25-depenses-2025-selon-destination` (2 404 ; champs exercice, programme, action, AE, CP) ; `plf25-depenses-2025-du-bg-et-des-ba-selon-nomenclatures-destination-et-nature` (2 415) | présents (octobre 2024) |
| PLF/LFI 2026 | seulement `plf-2026-budget-vert` (1 816) | **pas de crédits par programme trouvés** |
| PLF 2027 | opérateurs et subventions (`plf-2027-pap-operateurs-subventions-lfi-n-1-et-plf-n`, 289 lignes : **LFI 2026 par opérateur** et PLF 2027) | présents (nov. 2026) |
| Exécution | `performance-de-la-depense` (RAP 2024, 2 177) et `performance-de-la-depense-rap-2025` (2 140) | indicateurs de performance, pas des crédits |

Programmes à suivre : dans `plf25-depenses-2025-selon-destination`, 134, 172, 174, 181, 192 et 345 sont présents (lecture limitée aux 100 premiers programmes de l'API, donc 424/425 et 362/363/364 **non vérifiés** dans ce jeu) ; dans le PAP opérateurs PLF 2027 : 134, 172, 174, 181, 192, 424 et 425. Un contrôle exhaustif par programme et année sera fait en Task 2.

## 7. Points bloquants et limites

1. TAM : pas d'export obtenu. Voir décision 2.
2. Bpifrance : pas de source ouverte.
3. Budget : pas de crédits par programme pour 2022 (en données) ni pour 2026 ; `budget.gouv.fr` fermé par défi JavaScript.
4. CIR/CII : pas de montants ouverts.
5. Instantanés uniques : le test passé à la date du 31/12/2024 ne peut pas reconstituer l'état de publication de l'époque (ADEME, CORDIS). Les corrections tardives peuvent donc fuir dans le test. À signaler dans l'interface.
6. Hôtes hors liste d'autorisation du proxy : non testés (Bpifrance direct, `www.economie.gouv.fr`, `www.info.gouv.fr`, etc.). Toute source hébergée ailleurs est invisible pour moi.
7. Une réponse protégée a été rencontrée sur Légifrance (403) et budget.gouv.fr (défi JavaScript) : rien n'a été contourné.
8. Licence du registre de minimis non précisée ; licence du TAM non vérifiée.
9. Une partie des variables prévues (défaillances d'entreprises INSEE, séries Webstat, requête `nrg_pc_205`) reste à identifier : ce sont des tâches de Task 2, pas des blocages.

## 8. Sources ajoutées en C6 (14 décembre 2026)

Élargissement de la collecte (plan `docs/superpowers/plans/2026-12-14-fr-collecte-c6-sources.md`). Chaque source suit la méthode des skills de projet : sonde (`.claude/skills/collecte-web-scraping/scripts/sonde.py`), `parse` pur, fixture réelle réduite dans `tests/fr/fixtures/`, essai réel. Règle sur les portails Opendatasoft (`/api/`) : voir 8.9.

### Lot 2 : contexte

| Source | Accès | Années | Licence | SIREN | Notes |
|---|---|---|---|---|---|
| `insee_creations` | `api.insee.fr/melodi/file/DS_SIDE_CREA_ENT_SERIES/DS_SIDE_CREA_ENT_SERIES_CSV_FR` (zip de CSV, 1,2 Mo, sans jeton) | 2018-2025 (années complètes ; mensuel brut jusqu'à 2026-10) | Licence Ouverte 2.0 | sans objet | total France, micro-entrepreneurs, neuf postes d'activité ; somme des 12 mois ; 88 lignes |
| `insee_defaillances` | INSEE BDM, flux `DEFAILLANCES-ENTREPRISES`, série **001656164** (défaillances par date de jugement, brut, trimestriel, France, tous secteurs) | 2018-2025 (années à 4 trimestres ; 2026 : 2 trimestres) | données publiques de l'INSEE | sans objet | somme des 4 trimestres ; 8 lignes ; le flux contient 573 séries (départements, secteurs, cumul glissant à 12 mois : 001656101) |
| `eurostat` + `nrg_pc_205` | API de diffusion, filtre `nrg_cons=MWH20-499`, `tax=X_VAT`, `currency=EUR`, `geo=FR` | 2018-2025 (moyenne des deux semestres ; 2026 : S1 seul) | réutilisation Commission | sans objet | prix de l'électricité pour les entreprises, tranche IB (20 à 499 MWh/an), hors TVA ; 0,123 €/kWh en 2018, 0,209 en 2025 (pic 0,260 en 2023) |

### Lot 1 : aides avec bénéficiaire (table `aides`)

| Source | Accès | Lignes (essai du 14/12/2026) | Années | Part avec SIREN | Licence |
|---|---|---|---|---|---|
| `scdl_subventions` | data.gouv `?schema=scdl/subventions` : 52 jeux, 70 ressources CSV principales (65 sur `static.data.gouv.fr`, 5 sur des hôtes de collectivités) | 21 373 (57 des 70 ressources lues, 2 583 lignes écartées pour montant ou date inutilisable) | 2015-2026 (le gros : 2017-2023 ; 2024-2026 presque vide, les collectivités publient avec retard) | 39 % avant Sirene (les fichiers qui donnent des SIRET/SIREN ; beaucoup de communes ne mettent que le nom) ; 1,9 % vérifiées après Sirene (cache encore petit) | variable selon le jeu : Licence Ouverte 2.0 (la plupart), non précisée (une vingtaine), ODbL, licence ouverte antérieure |
| `fts_fr` | `ec.europa.eu/budget/financial-transparency-system/download/<année>_FTS_dataset_en.xlsx`, 18 Mo par exercice | 8 609 (5 exercices ; environ 2,5 min au total) | exercices 2021-2025 (2026 absent) | 60 % (TVA `FRkk<SIREN>`) ; 14 % vérifiées après Sirene | réutilisation Commission, mention de la source |

`scdl_subventions` : le schéma SCDL est mal tenu dans les faits. Sur 70 ressources CSV : 57 lisibles après normalisation des en-têtes (accents, casse, variantes `Identification du bénéficiaire*`, `numsiren`...), de l'UTF-16 d'Excel, des dates en horodatage Unix (`1735689600`), jj/mm/aaaa et années aberrantes (225, 5019 : ligne écartée), des montants à virgule et à espaces ; 8 illisibles (autre structure : relevé comptable, noms de personnes en colonnes « demandeur », en-têtes sur plusieurs lignes) ; 5 sur des hôtes de collectivités hors liste d'hôtes du proxy (`data.centrevaldeloire.fr`, `datarmor.cotesdarmor.fr`, `data.eurelien.fr`, `asnieres-sur-seine.fr` : sautées et signalées dans le journal d'exécution ; la reprise de ces hôtes coûte une minute de tentatives chacun). Chaque ressource est sautée sans faire échouer la source. Jeux à ressources annuelles : toutes les ressources principales sont lues, les lignes en double entre ressources d'un même jeu sont retirées. Aucun nom de bénéficiaire n'est conservé. Limite : un jeu couvre une collectivité et parfois une seule année, le total n'est pas exhaustif ; les montants sont des conventions de subvention, pas des paiements.

`fts_fr` : sous-ensemble des 7 050 lignes françaises de l'exercice 2024 : subventions (« Action Grant », « Operating Grant », « Prizes ») hors Horizon Europe et Euratom (déjà dans `cordis_fr`) ; 376 lignes à montant nul écartées sur l'ensemble. Programmes : Erasmus+, Creative Europe, MIE (CEF), LIFE, Europe numérique, Marché unique, Fonds de défense, NDICI... Les bénéficiaires de type « Other public bodies » (45 %) n'ont souvent pas de TVA, donc pas de SIREN.

Écartées au lot 1 :
- **`france_relance`** : les trois jeux cités (`601aa4ef…`, `604b4137…`, `63ca4ba3…`) listent des projets de l'État et des collectivités (bâtiments de l'État, transformation numérique, guichets DITP) sans identifiant de bénéficiaire ni SIREN ; le premier n'a même pas de montant et se télécharge par redirection vers l'API Opendatasoft (admis par la décision robots.txt, mais sans montant) ; les deux autres sont des classeurs Excel multi-feuilles (en-têtes décalés). Hors périmètre des aides aux entreprises et sans clé de jointure : non collecté.
- **`kohesio`** : `kohesio.ec.europa.eu` est une application Angular dont les données passent par une API interne non documentée ; aucun export officiel n'a été trouvé, et le portail de données européen (`data.europa.eu`) est hors liste d'hôtes du proxy. Non collecté. Voie légitime : demander l'ajout de `cohesiondata.ec.europa.eu` / `data.europa.eu` à l'environnement et rechercher l'export FEDER/FSE+ publié par la Commission.
- **`cdc_laureats` (lauréats avec identifiant)** : aucun jeu de lauréats de la Caisse des Dépôts n'a de SIREN/SIRET : voir 8.10. Rien n'est ajouté à `aides`.

### Lot 3 : référentiel des dispositifs

La « Base de données des Aides aux Entreprises » (DGE, data.gouv `5ac5d2e5c751df3f642710f7`) n'a pour seule ressource qu'une republication par un tiers (`data.cquest.org/dge_aides_entreprises/`, mise à jour 23/10/2026), hors liste d'hôtes ; le plan interdit d'ajouter un miroir tiers sans accord. Aides-territoires : 401 (jeton). **Aucune table `dispositifs` créée.** Voie légitime : un jeton Aides-territoires fourni par le commanditaire (`request_credential`), ou l'ajout de l'hôte officiel de la base DGE s'il en existe un.

### 8.9 Écartées ou reportées (C6)

- **Portails Opendatasoft et `robots.txt`** : voir « Décision robots.txt » ci-dessous. Elle remplace la mise en attente de C6 : `minimis`, `budget_plf`, `bodacc` et `cdc_laureats` sont collectées par téléchargement ciblé.

### Décision robots.txt (14 décembre 2026)

**Constat.** Les portails Opendatasoft `data.economie.gouv.fr`, `bodacc-datadila.opendatasoft.com` et `opendata.caissedesdepots.fr` déclarent `Disallow: /api/` pour `User-agent: *`. C'est pourtant par ce chemin que leurs ressources data.gouv, leurs exports et leur API explore documentée servent les données.

**Décision du commanditaire : lecture « téléchargement ciblé ».** `robots.txt` régit l'exploration (parcours, indexation de pages), pas la réutilisation des données qu'un producteur publie lui-même sous Licence Ouverte. Le téléchargement ciblé d'une URL que le producteur publie comme accès officiel au jeu (ressource data.gouv, export ou API documentée d'un portail open data) est donc admis, aux conditions cumulatives suivantes :
1. une exécution par semaine ;
2. 1 requête par seconde et par hôte ;
3. User-Agent honnête `fr-strat-collecte/0.1 (open data reuse)` ;
4. aucune énumération, aucun parcours de pages ;
5. le moins de requêtes possible : une requête d'agrégation ou un export unique plutôt qu'une pagination ;
6. décision tracée ici et dans la docstring de chaque source concernée.

Les autres règles ne changent pas : aucun contournement de 401/403/429, de captcha, de défi JavaScript, ni usage d'une API interne non documentée d'une application (TAM, Kohesio, Légifrance restent écartés). La sonde (`scripts/sonde.py`) l'affiche désormais ainsi : « exploration interdite par robots.txt : téléchargement ciblé admis seulement pour une URL publiée comme accès officiel au jeu ».

**Sources concernées.**

| Source | Portail | URL officielle utilisée | Requêtes par exécution |
|---|---|---|---|
| `minimis` | data.economie.gouv.fr | export CSV du jeu `aides_minimis` (ressource data.gouv `6970b7d98239ebec02a4c6df`) | 1 |
| `budget_plf` | data.economie.gouv.fr | export JSON de chacun des 3 jeux PLF (`.../exports/json`) | 3 |
| `bodacc` | bodacc-datadila.opendatasoft.com | API explore v2.1, requête d'agrégation sur `annonces-commerciales` | 1 |
| `cdc_laureats` | opendata.caissedesdepots.fr | export CSV du jeu `plan-de-relance-volets-geres-par-la-bdt` | 1 |

Les sondes de C6 (catalogue, métadonnées, comptes de familles d'annonces, tests de filtre) ont été faites une fois le 14/12/2026, au même débit, sans parcours d'annonces.

### 8.10 `bodacc` et `cdc_laureats` (C6, 14 décembre 2026)

| Source | Accès | Années | Licence | SIREN | Lignes (essai du 14/12/2026) |
|---|---|---|---|---|---|
| `bodacc` | API explore v2.1 `bodacc-datadila.opendatasoft.com/.../datasets/annonces-commerciales/records`, une requête d'agrégation (compte par année de parution) | 2018-2026 (2026 incomplète, signalée dans `unite` : « année en cours, incomplète au 13/12/2026 ») | Licence Ouverte (`fr-lo` sur data.gouv.fr, jeu « BODACC » de la DILA, `559395f1c751df0f51a453b9`) ; le champ `license` des métadonnées du portail est vide | sans objet (aucune annonce individuelle, aucun nom) | 9 (contexte, `bodacc.procedures_collectives`) |
| `cdc_laureats` | export CSV `opendata.caissedesdepots.fr/.../plan-de-relance-volets-geres-par-la-bdt/exports/csv` | fin 2020 à fin 2023 (plan terminé, série figée, jeu modifié le 04/02/2025) | Licence Ouverte 2.0 (Etalab) | sans objet (agrégé par volet) | 4 (contexte, `cdc.plan_relance_realise`) |

`bodacc` : la famille d'annonces « collective » (3,4 M d'annonces depuis 2008) ne contient pas que des ouvertures : dépôts d'états de créances, plans, clôtures (174 971 annonces en 2024 contre 73 341 ouvertures). Compter toutes les annonces compterait plusieurs fois la même procédure ; la requête retient donc `familleavis="collective"`, `typeavis="annonce"` (hors annulations et rectificatifs) et `jugement` de famille « Jugement d'ouverture » (texte JSON du champ `jugement`), groupés par `year(dateparution)` : 60 178 en 2018, 36 039 en 2021, 76 769 en 2025, 71 793 au 13/12/2026. Date de parution, pas date du jugement. Écarts avec l'INSEE (`insee_defaillances`, jugements) : définitions différentes, ne pas additionner ni comparer terme à terme. Les sous-types (redressement, liquidation, sauvegarde) et les séries par région ou département ne sont pas collectés : le sous-type n'existe que dans le texte JSON de `jugement` (pas de champ regroupable ; `case(...)` et `if(...)` sont refusés dans `group_by` par ODSQL, essai du 14/12/2026), l'obtenir coûterait une requête par sous-type, et les régions ajouteraient dix-huit séries au tableau ; la décision exige le moins de requêtes possible. Les flux XML de la DILA (`echanges.dila.gouv.fr`, hors liste d'hôtes) ne sont plus nécessaires.

`cdc_laureats` : le catalogue `opendata.caissedesdepots.fr` (une requête, filtre `laureat`, `lauréat`, `France 2030`, `relance`) renvoie six jeux, dont aucun ne porte à la fois montant et identifiant :
- `liste-des-laureats` et `dvd_filtres` (Démonstrateurs ville durable, France 2030, 39 lauréats) : montants engagés (incubation, réalisation) mais bénéficiaires désignés par un nom de collectivité ou d'aménageur, sans SIREN ni SIRET (colonnes : `beneficiaire`, `porteur_projet`, `insee_com`...) ; apparier par nom serait une jointure non fiable. Non collectés ;
- `v0_ami-france-2030-dtaa-copie` (AMI transitions agricoles et alimentaires, 155 projets) : ni montant ni identifiant. Non collecté ;
- `mesuresphares_ind_extrafi` : indicateurs extra-financiers aux libellés variables, pas une série. Écarté ;
- `pdr_mesures_phares_regions` : réalisé cumulé de quatre mesures phares par région (6 Mo avec géométries, 2023 limité au T4), sous-ensemble du jeu retenu. Écarté ;
- `plan-de-relance-volets-geres-par-la-bdt` : réalisé financier cumulé de neuf volets (habitat, TEE, santé, tourisme, justice, réindustrialisation, commerces, très haut débit, inclusion numérique), fin de trimestre, T4 2020 à T4 2023. Retenu comme série annuelle de contexte : somme des neuf volets au 4e trimestre, 10 894 M€ fin 2020, 25 893 fin 2021, 37 977 fin 2022, 46 779 fin 2023. Limite : plan terminé, aucune année nouvelle à attendre ; utile comme repère de l'effet de relance, pas pour prévoir 2027-2029.
**Aucune ligne n'est ajoutée à `aides`** par `cdc_laureats`. Le nom de la source reste celui du plan C6.

### 8.11 Appels à projets, table `aap` (C7, 14 décembre 2026)

Une ligne par édition d'appel (schéma `AAP_COLUMNS`). Les sources sont des catalogues officiels ; les éditions déduites des vagues d'octroi (`origine = deduite`) relèvent de la stratégie (`frstrat/aap_deduites.py`), pas de la collecte. Colonne ajoutée au schéma de l'avenant : `annee` (année de l'édition : ouverture si connue, sinon année d'édition donnée par la source), indispensable à la récurrence quand la source ne donne aucune date.

| Source | Accès | Lignes (essai du 14/12/2026) | Période | Dates ? | Licence |
|---|---|---|---|---|---|
| `aap_eu` | lecture locale de `results/q1/<version>/links.parquet` d'eu-strat (aucune requête) | 2 375 sujets d'appel | ouvertures du 09/01/2023 au 15/12/2026 | ouverture oui ; **clôture non** (absente de l'extraction eu-strat) ; budget oui (98,6 %) | réutilisation autorisée par la Commission européenne |
| `aap_idf` | export CSV `data.iledefrance.fr/.../aides-appels-a-projets/exports/csv` (jeu data.gouv `5ee1acbe92bb5d9e13179ef2`), une requête | 279 lignes (359 fiches, 92 aides permanentes sans date écartées ; 12 éditions annoncées en plus) | ouvertures 2019 à 2027, clôtures 2019 à 2028 | ouverture et clôture oui ; budget non | Licence Ouverte 2.0 |
| `aap_occitanie` | export CSV `data.laregion.fr/.../aides-et-appels-a-projets-de-la-region-occitanie/exports/csv` (jeu data.gouv `5bd89d5906e3e738ef8c0eba`), une requête | 47 (41 appels à projets et 6 AMI sur 228 fiches ; les 181 « Aides » permanentes écartées) | pages publiées de 2016 à 2026 | **aucune date d'ouverture ni de clôture, ni budget** (seulement date de publication de la page, non utilisée) | Licence Ouverte 2.0 |
| `aap_anr_dgpie` | jeu data.gouv `60ca244980d5c4f0aecd07d1` (ANR_02 DGPIE, ODbL) : métadonnées puis un CSV « projets » de 5,5 Mo sur `static.data.gouv.fr` | 295 éditions (2 828 projets retenus agrégés par action et édition) | éditions 2006 à 2026 | **pas de date d'ouverture ni de clôture** ; année d'édition oui ; budget = aide allouée aux projets retenus (pas l'enveloppe de l'appel) | Open Database License (ODbL) |
| `aap_tee` | jeu data.gouv `6859c780b3bad4fe6445a50e` (catalogue des aides à la transition écologique des entreprises, Licence Ouverte 2.0) : métadonnées puis un CSV de 0,7 Mo | 14 (sur 223 dispositifs : seuls ceux qui portent une date de clôture) | 2023 à 2027 | ouverture et clôture oui (14/14 clôtures) ; budget non | Licence Ouverte 2.0 |

Règles communes : une exécution par semaine, 1 requête/s/hôte, `robots.txt` selon la « Décision robots.txt » (exports `data.iledefrance.fr` et `data.laregion.fr`, ressources `static.data.gouv.fr`, qui déclarent `Disallow` pour les agents génériques : téléchargement ciblé d'une ressource listée par le producteur sur data.gouv.fr). Les hôtes `data.iledefrance.fr` et `data.laregion.fr` ont été ajoutés à la liste d'autorisation de l'environnement `sratfund-fr` le 14/12/2026. Aucun nom ni coordonnée de personne : les colonnes de contact (IdF), de texte libre (Occitanie, TEE) et les titres, résumés et fichiers « partenaires » (ANR : responsables scientifiques) ne sont jamais lus. `famille` : rattachement par mots-clés quand il est net (une famille a strictement plus de mots-clés que les autres), sinon `autre` ; `dispositif_id` seulement pour les appels UE à règle évidente (MSCA, ERC, EURATOM, EIC Accelerator, EIC Pathfinder et Transition, Europe numérique, LIFE, Fonds pour l'innovation). `statut` : `a_venir`, `clos`, `ouvert` seulement quand les dates le permettent ; il vaut NA quand la clôture est inconnue (appels UE, Occitanie), sauf IdF où une fiche ouverte sans clôture est tenue pour ouverte (le catalogue est le flux du site) et ANR où des projets retenus prouvent la clôture (`clos`).

Écartées, avec la raison :
- **Aides-territoires** (`aides-territoires.beta.gouv.fr`) : API protégée par jeton (HTTP 401 « JWT Token not found »). Non collectée sans jeton du commanditaire (`request_credential` si le commanditaire en fournit un) ; ce serait la source nationale la plus complète (aides et appels de tous financeurs avec dates).
- **ANR, jeu historique ESR** (`fr-esr-aap-anr-projets-retenus-participants-identifies`, id data.gouv `577cc4e3c751df47c09901a0`) : archivé par le ministère (« les données sont à présent publiées par l'ANR »), 13 450 projets retenus de 2006 à 2016 seulement, donc 10 ans sans nouvelle édition ; inutile pour prévoir 2027-2029. Les éditions utiles sont dans le jeu DGPIE retenu.
- **ANR DGDS** (jeu `60ca2086030c7b7e52e2c02e`, appels génériques et JCJC depuis 2010) : le CSV « projets » pèse 143 Mo ; le téléchargement a été coupé par le proxy (connexion réinitialisée) et l'API tabulaire de data.gouv ne sait pas agréger sur des noms de colonnes à points (`AAP.Edition`). À reprendre si un export agrégé ou plus léger est publié, ou si l'environnement autorise un téléchargement de cette taille.
- **ADEME** : le jeu data.gouv « Projets de recherche ADEME » liste des projets financés, pas des appels datés ; les appels à projets de l'ADEME vivent sur `agirpourlatransition.ademe.fr` (page HTML, sans jeu ouvert) : écartés. Les appels ADEME à fenêtre de dépôt connue sont repris par `aap_tee`.
- **Bpifrance** : aucun jeu officiel ouvert d'appels avec dates (voir 2.11) ; couvert à la marge par `aap_tee`.
- **France 2030** : pas de calendrier ouvert des appels sur data.gouv (seulement des listes de lauréats, ex. « Démonstrateurs ville durable », sans dates d'appel). Les actions France 2030 opérées par l'ANR sont dans `aap_anr_dgpie`.
- **Autres régions** : une recherche data.gouv (« aides région », « appels à projets », noms de régions, 14/12/2026) ne trouve de catalogue d'aides ou d'appels que pour l'Île-de-France et l'Occitanie ; PACA publie une base « aides-entreprises » de 2019 (`datasud.fr`, hôte hors liste, jeu figé), Bretagne, Hauts-de-France et Pays de la Loire des jeux thématiques ou anciens.
- **Documents publics des aides de la Région IdF** (jeu `65091df4fa7d73f0a374a47d`) : pièces jointes (règlements, dossiers), sans dates d'appel.

Actualités : rubrique « Appels à projets » du tableau de collecte : un état (appels ouverts et à venir par financeur) et, à la première semaine où un `aap_id` apparaît, un événement par financeur (comparé à la table `aap` de la version précédente, pour les sources déjà présentes ; aucun événement à la première collecte de la table). Réserve : l'`aap_id` d'IdF contient le mois d'ouverture, un changement de mois d'une même fiche apparaît donc comme une nouvelle édition.

### 8.12 Subventions attribuées par sept Régions, table `aides` (`subv_regions`, 15 décembre 2026)

Inventaire du 15/12/2026 (`docs/superpowers/plans/2026-12-15-aap-regions-inventaire.md`) : aucune autre Région qu'Île-de-France et Occitanie ne publie de catalogue d'appels daté ; sept publient leurs subventions attribuées (conventions, schéma SCDL) sur data.gouv.fr. Ces jeux ne déclarent pas le schéma `scdl/subventions` (donc absents de `scdl_subventions`). Collecteur `frstrat/collecte/sources/subv_regions.py`, réglages `collecte.sources.subv_regions` de `config/fr/settings.yaml` (liste des jeux et ressources). Signal seulement (dispositif, montant, date de convention), jamais un catalogue d'appels : il alimente les éditions déduites (`origine = deduite`, HF-66).

| Région (code) | Jeu data.gouv (id) et ressource | Accès | Libellé de dispositif | Lignes 2021+ (collecte 2026-S51) | Montant 2021+ | Licence |
|---|---|---|---|---|---|---|
| Bourgogne-Franche-Comté (27) | `676944516d3a92c2fb87d6f8`, CSV `2e4d9204-...` (6 128 lignes) | téléchargement direct `static.data.gouv.fr` ; repli tabular-api si la connexion est coupée | `dispositifAide` | 3 708 | 352,5 M EUR | non spécifiée |
| Bretagne (53) | `5d36f8119ce2e7204990b698`, CSV `f382371b-...` (46 139 lignes depuis 2021) | tabular-api, filtre `dateconvention` | `programme_libl` | 46 020 | 4 806,2 M EUR | Licence Ouverte 2.0 |
| Centre-Val de Loire (24) | un jeu par année : 2021 `645c31be...`, 2022 `65cffba7...`, 2023 `65cffba8...`, 2024 `6a1a28a0...`, 2025 `6aa88ccd...`, 2026 `6ac43cd1...` (ressources CSV dans la configuration) | tabular-api, sans filtre (500 à 1 100 lignes par jeu) ; **le jeu de l'année suivante est à ajouter chaque janvier** | aucun | 5 407 | 1 622,6 M EUR | Licence Ouverte 2.0 |
| Grand Est (44) | `6a033463c762c94feac14ad0`, CSV `3bee6dfa-...` (24 958 lignes) | tabular-api, filtre `annee` | aucun | 20 682 | 5 369,7 M EUR | non spécifiée sur data.gouv.fr (ressource renvoyant à la Licence Ouverte 2.0) |
| Hauts-de-France (32) | `6722c9b42be34c50ef20e0f1`, aide MOBI (artisans et commerçants), CSV `37d9e19a-...` (600 lignes) | tabular-api, sans filtre | constante « Aide MOBI » | 549 | 10,6 M EUR | non spécifiée |
| Hauts-de-France (32) | `68d67ca8dd55936e3c9c885b`, aide REHA (artisans et commerçants), classeur `REHA-2019-021226_montants.xlsx` (ressource `df026f1e-...`, 1 742 lignes) | téléchargement du classeur sur `sig.hautsdefrance.fr` (une requête par semaine ; `robots.txt` : 404, aucune restriction), lecture en flux des 4 colonnes utiles | constante « Aide REHA » | 1 572 (215, 276, 248, 307, 288, 238 pour 2021 à 2026) | 12,4 M EUR | non spécifiée |
| Normandie (28) | `6ad8036c081b381808921bc0`, CSV `2093a159-...` (19 998 lignes ; 10 747 depuis 2021) | tabular-api, filtre `annee` | `dispositifaide` | 10 579 | 2 262,1 M EUR | Licence Ouverte 2.0 |
| Pays de la Loire (52) | `6ad16bc12568072054a47a2f`, CSV `2b0da9ec-...` (46 226 lignes) | tabular-api, filtre `dateConvention` | `LIBELLE_AIDE` | 46 173 | 8 466,0 M EUR | Licence Ouverte 2.0 |

Lignes et montants : décompte du tableau `aides` publié (aide_id distincts, montants en euros nominaux, tous `montant_type` confondus). Répartition par année dans le rapport de la tâche et dans `results/fr/collecte/journal/2026-S51.md`. Les années 2026 sont partielles ; Pays de la Loire n'a aucune ligne avant 2022 ; Normandie a un creux en 2023 (292 lignes) et 5 516 lignes en 2025, tel que publié ; Grand Est : seules 2 lignes en 2026 (jeu à mise à jour annuelle).

Règles de correspondance : voir la docstring du collecteur (dates, montants, `idBeneficiaire` -> SIREN, RNA ou vide -> NA, `dispositif_source` = « Région <nom> », `dispositif_libelle` = libellé régional, `aide_id` = empreinte, fenêtre 2021+). Un rattachement `reg<code>:<slug>` est créé pour les libellés d'au moins 20 aides (245 dispositifs régionaux au 15/12/2026), le reste est dans `autre:subv_regions` (HF-65).

Accès : data.gouv coupe souvent les connexions (« connection reset ») : reprises exponentielles d'`eustrat.http`, puis trois reprises de page (15, 45, 90 s). L'API tabulaire accepte `page_size=200` (maximum vérifié ; la documentation indique 50 par défaut) et le paramètre `columns=` qui limite les colonnes renvoyées ; un filtre `<colonne>__greater=<valeur>` est inclusif. Environ 330 pages au total, soit une quinzaine de minutes à 1 requête par seconde. Seul hôte régional contacté : `sig.hautsdefrance.fr` (REHA, ajouté à la liste d'autorisation par le commanditaire le 15/12/2026) ; `data.bretagne.bzh`, `www.datanormandie.fr`, `data.paysdelaloire.fr`, `www.datagrandest.fr` et `data.centrevaldeloire.fr` ne le sont pas.

Colonnes jamais lues : `nomBeneficiaire` / `nombeneficiaire` / `TIERS ATTRIBUTAIRE - Nom`, `dossier_latitude`, `dossier_longitude`, `point_geo`, communes de bénéficiaires (liste blanche de colonnes dans le collecteur ; liste noire `INTERDITES` qui fait échouer toute sélection fautive ; test dédié). Le brut conservé dans `data/fr/raw/subv_regions/` ne contient que les colonnes utiles ; le CSV de Bourgogne-Franche-Comté, qui contient des noms, n'est jamais écrit sur disque.

Régions et jeux sans source utilisable : Auvergne-Rhône-Alpes, Nouvelle-Aquitaine, Corse et outre-mer (aucun jeu d'aides ou de subventions) ; PACA (catalogue figé de 2019, sans dates, sur `www.datasud.fr` hors liste) ; Hauts-de-France : MOBI (tabular-api) et REHA (classeur Excel) sont collectés ; ACB (`ACB_28042021.xlsx`, `ACB_01_01_2022-09_2024.xlsx` : commune de domicile, âge et puissance du véhicule, boîtier, aide par dossier, aucun SIRET ni date de convention), PERM et AREL visent des particuliers : non collectés (HF-70) ; Pays de la Loire « dispositifs économiques » (catalogue 2017). La seule voie nationale pour ces Régions serait Aides-territoires (§ 8.11), faute de jeton fourni.

Limites : un jeu qui échoue une semaine disparaît de cette version (alerte de perte de lignes au-delà de 20 %) ; les libellés de dispositif sont de saisie libre (Pays de la Loire : `LIBELLE_AIDE` mêle noms de dispositifs et de sites) ; les éditions déduites sont des vagues d'octroi, pas des appels (HF-66).

## 8.13 Historique allongé depuis 2016 (lots 1 à 3, 20 décembre 2026 ; HF-91 et HF-92, approuvées)

Objectif : mesurer la fiabilité des prévisions sur plus de deux origines. Collecte réelle du 20/12/2026 (version 2026-S51), mêmes règles que le reste de la plateforme (téléchargements et API documentés, robots.txt, 1 requête par seconde et par hôte, User-Agent `fr-strat`, reprises avec attente, aucun contournement de 401/403/429, aucune colonne de nom ni de contact, SIREN de personnes physiques masqués).

| Source | Années ajoutées | Lignes et montants après doublons (M EUR) | Licence |
|---|---|---|---|
| `subv_regions` (paramètre `annee_min: 2016`) | 2016 à 2020 | 2016 874 ; 2017 1 841 ; 2018 2 108 ; 2019 2 789 ; 2020 2 573 (puis 2021 3 389, 2022 4 668, 2023 4 737, 2024 4 265, 2025 3 985) ; 195 353 lignes au total | Licence Ouverte 2.0 ou non spécifiée selon la Région (voir 8.12) |
| `fts_fr` (classeurs FTS 2016 à 2026) | 2016 à 2020 | 2016 573 (1 137 lignes) ; 2017 723 ; 2018 934 ; 2019 1 200 (2 116 lignes) ; 2020 1 468 ; 2025 : classeur republié (1 781 lignes, 1 892) | réutilisation de la Commission européenne (décision 2011/833/UE) |
| `cordis_h2020` (nouvelle source, `cordis-h2020projects-csv.zip`) | 2016 à 2020 (+ queue 2021) | 4 252 lignes ; 2016 331 ; 2017 350 ; 2018 370 ; 2019 440 ; 2020 472 ; 2021 166 (queue de signatures, non complète) ; 1 184 lignes écartées (contribution absente) | réutilisation de la Commission européenne (CC BY 4.0) |
| Centre-Val de Loire (dans `subv_regions`) | 2018 à 2020 (jeux annuels `e4135b31...`, `d06c6936...`, `8cfbc4b0...`) | inclus ci-dessus | non spécifiée |

Décision robots.txt : H2020 suit la décision du 14 décembre 2026 (§ 8) : un seul téléchargement hebdomadaire de l'URL publiée comme accès aux données, aucune énumération. `cordis-h2020organizations-csv.zip` renvoie 404 : le rattachement des organisations passe par le fichier projets (même structure que Horizon Europe).

**Horizon 2020 et Horizon Europe.** Les deux programmes ne sont pas fusionnés. `config/fr/h2020_correspondance.yaml` propose, pour chaque schéma de financement H2020, une cible Horizon Europe avec une justification et un niveau (claire, partielle, aucune) et un statut. Le 28/12/2026, 19 lignes ont été approuvées (les 18 claires, rattachées à leur dispositif Horizon Europe, et SME-1, sans cible) ; les 19 lignes partielles restent proposées. Sans correspondance approuvée avec une cible, un schéma H2020 forme un dispositif distinct (`h2020:<schéma>`) et ne sert pas d'historique à Horizon Europe. Exemples : RIA, IA, CSA, MSCA-* et ERC-* ont une correspondance claire ; SME-2 vers EIC Accelerator est claire, SME (ancien instrument) partielle, SME-1 sans correspondance ; les entreprises communes (ECSEL, CS2, FCH2, IMI2, BBI, Shift2Rail, SESAR) sont partielles. Une série raccordée (dispositif alimenté par `cordis_h2020` et par une autre source) a une année complète si au moins une de ses sources la déclare complète. Les années de `cordis_h2020` antérieures à la première signature collectée plus la durée médiane des projets sont incomplètes (HF-106, proposée). Dans FTS, les lignes « Horizon 2020 » sont exclues comme Horizon Europe et Euratom.

**Sources sans historique plus ancien, et raison.** ADEME : le fichier publié commence en 2021. Fonds Vert : créé en 2023. Pays de la Loire : jeu publié depuis 2022. Centre-Val de Loire : aucun jeu pour 2016 et 2017. Bourgogne-Franche-Comté : années 2019, 2023 et 2024 seulement. Hauts-de-France : aides MOBI et REHA depuis 2019 et de faible montant. Minimis : année 2026 uniquement (hors panel). CORDIS Horizon Europe : le programme démarre en 2021 (2 projets, 9,4 M EUR, contre 799,8 M EUR en 2022). Les SCDL (`scdl_subventions`) couvraient déjà 2015 à 2025. Budget de l'État : PLF 2023 à 2027 inchangé.

**Ruptures de série.** Voir `frstrat/ruptures.py` et `config/fr/panel.yaml` (`ruptures`). Sauts de plus de ×3 repérés par source : `cordis_fr` 2022 (montée en charge), `cordis_h2020` 2022 (fin du programme), `scdl_subventions` 2017, 2020 et 2024. Rupture de périmètre FTS en 2021 : les programmes de 2014-2020 (Transport, Energy, Marco Polo, etc.) disparaissent au profit des programmes 2021-2027 ; ils sont versés dans le dispositif `autre:fts_fr` qui ne sert pas de série de prévision, tandis que les programmes de même nom (Erasmus+, LIFE, Creative Europe) continuent. Les régions montent en charge de façon inégale (Grand Est : 22 lignes en 2017, 3 521 en 2020 ; Normandie : 292 lignes en 2023 contre 1 000 à 2 200 avant). Seule l'année 2021 de CORDIS Horizon Europe est exclue de l'apprentissage (`annees_exclues`) ; les autres sauts restent dans l'apprentissage et sont signalés dans la Méthode du tableau stratégique.

**Qualité des données (lot 3).** `frstrat/collecte/qualite.py` et `config/fr/qualite.yaml` (seuils approuvés) calculent à chaque collecte, par source : fraîcheur selon le rythme de la source (continue, annuelle, figée), nombre de lignes et écart avec la version précédente, colonnes ajoutées ou retirées, part de montants nuls ou négatifs, doublons et montants aberrants, avec une santé verte, orange ou rouge et ses motifs. Le résultat est écrit dans le manifeste (`qualite`, `transitions_qualite`).

## 8.14 Nettoyage avant insertion, Sirene en masse et sources ajoutées (21 décembre 2026 ; HF-94 et HF-95, approuvées)

Collecte réelle de la version 2026-S51 (lancée le 21/12/2026, 1 086 987 lignes lues dans les sources d'aides). Mêmes règles que le reste de la plateforme : téléchargement ciblé (un export par jeu et par semaine, aucune exploration), 1 requête par seconde et par hôte, User-Agent `fr-strat`, aucun contournement d'un refus (401, 403, 429, captcha, authentification, défi JavaScript).

| Source | Années | Lignes (après nettoyage) | Montant (M EUR) | Nature du montant | Licence |
|---|---|---|---|---|---|
| `annexe_jaune` (annexe « Effort financier de l'État en faveur des associations », PLF, un fichier par exercice) | 2016 à 2021 et 2023 (2022 non publié) | 624 908 | 56 273 | attribué | Licence Ouverte 2.0 (PLF 2024 : non spécifiée) |
| `occitanie_subventions` (Région Occitanie, seuil de publication 23 000 EUR) | 2018 à 2025 | 64 541 | 7 107 | voté | Licence Ouverte 2.0 |
| `idf_associations` (Région Île-de-France, trois jeux successifs) | 2016, 2017, 2019 à 2025 (2018 absent) | 37 985 | 3 008 | versé | Licence Ouverte 2.0 |
| `idf_entreprises` (Région Île-de-France, jeu bêta figé) | 2016, 2017 | 3 701 | 1 269 | versé | Licence Ouverte 2.0 |
| `cdc_subventions` (Caisse des Dépôts, seuil 23 000 EUR) | 2014 à 2025 | 2 866 | 276 | attribué | Licence Ouverte 2.0 |
| `ademe_programmes_etat` (PIA, France 2030 ; subvention et avance remboursable en lignes séparées) | 2016 à 2026 | 6 359 | 6 665 (subventions 5 364 ; avances remboursables 1 301) | attribué | Licence Ouverte 2.0 (robots.txt de l'ADEME : même décision que `ademe`) |

Les lignes de l'ADEME programmes d'État déjà présentes dans `ademe` sont retirées par la déduplication entre sources (priorité `ademe`) ; aucun recouvrement avec `fonds_vert`. Les avances remboursables et les coûts totaux ne sont jamais additionnés dans les séries de prévision (`natures_exclues_series`).

**Sirene en masse (décision).** Le fichier StockUniteLegale au format Parquet (721 795 292 octets, 30,4 millions de lignes, jeu `5b7ffc618b4c4169d30727e0`, Licence Ouverte 2.0) est téléchargé une fois par mois (un seul flux, un seul GET), lu par groupes de lignes (8 colonnes, SIREN utiles seulement) ; seul l'extrait (`data/fr/cache/sirene_stock/`, 207 869 unités) est conservé ; sur `donnees-fr` n'en est publiée que la partie vérifiée « pas une personne physique » (§ 8.17), le fichier temporaire est supprimé ; en cas d'échec l'extrait précédent est gardé et la collecte continue. Les entrepreneurs individuels (catégorie juridique 1xxx) et les unités en diffusion partielle restent masqués. Le fichier StockEtablissement (2,2 Go) n'est pas téléchargé : la région reste fournie par la source API existante. Mesure (collecte du 21/12/2026) : SIREN « masque non vérifié » 40,7 % -> 5,7 % des lignes, « vérifié » 57,1 % -> 93,2 %, « masque personne physique » 2,2 % -> 1,1 % ; NAF manquant : ademe 5,4 % -> 0,7 %, cordis_fr 5,8 % -> 1,6 %, cordis_h2020 32,3 % -> 1,9 %, fonds_vert 1,2 % -> 0,9 %, fts_fr 51,5 % -> 46,8 %, minimis 0,3 % -> 0,1 %, scdl_subventions 62,8 % -> 61,3 %, subv_regions 53,5 % -> 5,5 %.

**Effet sur les prévisions (mêmes règles, rien réglé).** MASE moyen sur les 6 origines communes sans 2021 (avant nettoyage et nouvelles sources / sources ajoutées sans bornes de couverture / après bornes de couverture déclarées dans `panel.yaml`) : persistance 0,882 / 1,556 / 0,924 ; empilement 0,983 / 1,628 / 0,978 ; grille A causale 1,080 / 1,557 / 1,076 ; ridge contraint relatif 1,082 / 1,706 / 1,166 ; moyenne propre 1,225 / 1,718 / 1,309. Sur toutes les origines : persistance 1,077 / 1,559 / 1,032 ; empilement 1,121 / 1,561 / 0,998. Modèle retenu : persistance dans les trois cas (règle D3 inchangée, aucun modèle ne la bat strictement). Les prévisions ne s'améliorent donc pas de façon établie : la précision se dégrade légèrement sur 6 origines, s'améliore un peu sur toutes. Priorités 2027 : palier A de 4 à 14 dispositifs, palier B de 5 à 18, options « robustes » de 12 à 22 (dont 8 profils section × catégorie), top 10 2027 modifié (ademe_decarbonation_industrie premier). La cause de ce palier élargi n'a pas été analysée (nouveaux dispositifs, nouveaux montants) : il ne signifie pas une meilleure fiabilité.

**Hôtes indisponibles ou refusés (notés, collecte poursuivie)** : Kohesio, API de la Banque de France, data.europa.eu, aides-territoires, Bpifrance, files.data.gouv.fr, ainsi que plusieurs portails de collectivités du schéma SCDL (datarmor.cotesdarmor.fr, data.centrevaldeloire.fr, data.eurelien.fr, asnieres-sur-seine.fr : refus de l'accès réseau, ressource sautée et comptée). Annexe jaune 2022 : absente des jeux publiés ; Île-de-France 2018 : aucun jeu publié.

**Lots reportés en § 8.14, réalisés en § 8.15.** Les lots « subventions non déclarées au schéma SCDL » (source `scdl_hors_schema`, HF-98) et « séries de contexte longues » (sources `insee_bdm` et `eurostat_long`, HF-97) sont réalisés le 22 décembre 2026.

## 8.15 Séries économiques longues et subventions hors schéma SCDL (22 décembre 2026 ; HF-97 et HF-98, approuvées)

Collecte réelle de la version 2026-S52. Mêmes règles que le reste de la plateforme : 1 requête par seconde et par hôte, User-Agent `fr-strat`, téléchargement ciblé, aucun contournement d'un refus (401, 403, 429, captcha, authentification, défi JavaScript, API interne non documentée).

**Séries longues (table `contexte_long`).** Une ligne par série et par période, avec l'unité normalisée (euros courants, indice ou nombre ; le multiplicateur d'unité de la source est appliqué et conservé), la fréquence, la base et la rupture de base (comptes nationaux base 2014 puis 2020, signalée sur la série), l'état de l'observation, la date de publication estimée (période + délai prudent) et l'usage dans le modèle. INSEE BDM (API sans jeton) : 7 séries, 1 393 lignes (subventions des sociétés non financières et des administrations publiques depuis 1990, formation brute de capital fixe, production industrielle, climat des affaires mensuel depuis janvier 1990, défaillances par date de jugement, enquête d'investissement dans l'industrie arrêtée en 2020, collectée mais non utilisée). Eurostat : 4 séries, 113 lignes (`gov_10a_exp` D3 total, `gov_10a_main` D3PAY, `gba_nabsfin07` total, `prc_hicp_aind` CP00 en indice 2015 = 100). Licences : INSEE, Licence Ouverte 2.0 ou données publiques de l'INSEE ; Eurostat, réutilisation autorisée par la Commission européenne. Aucun identifiant de série n'est affiché dans les tableaux.

**Variante « contexte ».** `ridge_contraint_relatif_contexte` (statut expérience, HF-97) : voir `config/fr/forecast.yaml`, section `contexte_long`. Aucune valeur publiée après l'origine n'entre dans une variable (à l'origine T : information jusqu'au 31 décembre de T-1, délai de publication prudent par série, décalage d'au moins un an pour les séries annuelles ; test automatique de non-fuite dans `tests/fr/test_contexte_long_features.py`). MASE par candidat, 6 origines communes sans 2021 puis toutes origines (2019 à 2025), panel de la version 2026-S52 :

| Candidat | MASE 6 origines | MASE toutes origines |
|---|---|---|
| persistance (publiée, règle D3) | 1,019 | 1,095 |
| croissance_moyenne | 3,556 | 3,642 |
| moyenne_propre | 1,326 | 1,395 |
| grille_A_causale | 1,230 | 1,282 |
| ridge_contraint | 1,162 | 1,229 |
| gbm | 1,193 | 1,252 |
| ridge_contraint_pool | 1,145 | 1,216 |
| gbm_pool | 1,051 | 1,114 |
| ridge_contraint_relatif | 1,198 | 1,269 |
| gbm_relatif | 1,232 | 1,286 |
| empilement | 1,138 | 1,184 |
| ridge_contraint_relatif_nowcast | 1,186 | 1,252 |
| ridge_contraint_relatif_credits | 1,198 | 1,269 |
| ridge_contraint_relatif_contexte (nouveau) | 1,307 | 1,406 |

Le modèle publié ne change pas : la persistance reste publiée (règle D3 et HF-93 inchangées ; aucun réglage ajusté). La variante ne bat ni le modèle publié ni la référence naïve. Les chiffres de la version précédente (2026-S51, avant ces ajouts) étaient 0,924 pour la persistance et 1,166 pour `ridge_contraint_relatif` ; à panel de l'ancienne version la variante donne 1,208 contre 1,168 et 0,923 (essai de contrôle sans les deux ajouts de données ci-dessous, mêmes règles). La hausse de la MASE de la persistance entre S51 et S52 (0,924 à 1,019) vient de données ajoutées, pas d'un changement de règle : 0,923 à 0,988 par l'ajout de la série agrégée `autre:scdl_hors_schema`, puis 0,988 à 1,019 par la scission de l'annexe jaune en 106 programmes (HF-96), dont 123 évaluations supplémentaires. Ce sont des séries hors cible ou hors classement qui rendent la prévision moins précise en moyenne ; le choix du modèle n'en est pas modifié.

**Subventions hors schéma SCDL (`scdl_hors_schema`, HF-98).** Découverte par l'API documentée de data.gouv.fr sur 30 éditeurs d'une liste blanche (métropoles, villes, départements, Région Auvergne-Rhône-Alpes, ANCT, ministères), lecture par tabular-api.data.gouv.fr. Version 2026-S52 : 205 jeux trouvés, 60 retenus, 145 écartés. Motifs d'écart : colonnes essentielles non reconnues (45, dont des budgets exécutés par fonction sans bénéficiaire), aucune ligne exploitable (42, années antérieures à 2016 ou montants absents), aucune ressource CSV principale (20), licence non retenue (23 : non précisée 12, « autre - attribution » 9, « autre - domaine public » 2), déjà collectés par `scdl_subventions` (9), non lisible par tabular-api (6). Retenus : 26 jeux sous Licence Ouverte 2.0, 12 sous Licence Ouverte 1.0, 22 sous ODbL. Après nettoyage HF-94 : 330 865 lignes, 16 548 M EUR, 2016 à 2026 (2025 et 2026 partielles), nature « attribué » ; quarantaine : 4 643 montants nuls et 1 année hors plage ; 78 doublons exacts retirés ; 75 montants ronds au million et 9 montants extrêmes signalés, jamais supprimés ; 34 342 doublons probables signalés (santé de la source : rouge, 19,9 % de lignes en doublon probable, 7 % de montants nuls ou absents). Éditeurs : ANCT (politique de la ville, 212 267 lignes, 2 695 M EUR), Ville de Paris (61 441 lignes, 11 190 M EUR, annexe du compte administratif 2018 à 2024), Rennes Métropole (20 154 lignes, 403 M EUR), Ville de Marseille (12 761 lignes, 885 M EUR), Métropole d'Aix-Marseille-Provence (7 163 lignes, 531 M EUR), Ville de Nantes, Nantes Métropole, Département d'Ille-et-Vilaine, Toulouse Métropole, Bordeaux Métropole, Département de la Savoie, Clermont Auvergne Métropole, Département de la Haute-Garonne. 86 % des lignes n'ont pas de SIREN (association identifiée par son nom seulement) : le SIREN est alors masqué, la ligne est conservée dans les montants. La liste complète des jeux retenus et écartés, avec le motif, est dans `results/fr/collecte/decouverte_scdl_hors_schema.json` (identifiant de jeu, titre, éditeur, licence ; aucun nom de bénéficiaire).

## 8.16 Nettoyage renforcé et France 2030 (22 décembre 2026 ; HF-99 à HF-102, approuvées)

Collecte 2026-S52 refaite en entier (toutes les sources ont répondu ; 1 446 083 lignes lues, 9 194 en quarantaine,
4 351 doublons retirés, 58 846 doublons probables signalés et conservés, 58 532 SIREN typés par Sirene).

- **HF-99, étalement** : les montants des projets CORDIS (Horizon Europe et H2020) sont répartis sur leur période au
  prorata des jours, jamais avant l'année de signature ; les comptes d'aides et de bénéficiaires restent à la signature.
- **HF-100, republications** : une même aide (champs identiques, SIREN vérifié, objet renseigné) publiée dans
  plusieurs ressources d'un même jeu n'est gardée qu'une fois.
- **HF-101, première année publiée** : les années antérieures à la première publication d'une source ne sont plus
  lues comme des années sans aides.
- **HF-102, France 2030** : lignes France 2030 et PIA du jeu ADEME « Programmes d'État » rattachées à
  `france_2030_ademe` et `pia_ademe` ; crédits du programme 424 (PLF, LFI) et vue dédiée dans Strat-Fr. Couverture
  partielle : Bpifrance, ANR et Banque des Territoires ne publient pas leurs aides France 2030 ligne à ligne ; la
  liste des lauréats « Démonstrateurs ville durable » n'est pas collectée.

Mesure au test glissant (MASE moyen sur les 6 origines du choix, 2021 exclue, HF-93 ; modèle publié : persistance) :

| Variante | MASE persistance (6 origines) | MASE persistance (7 origines) | Empilement | Variante crédits |
|---|---|---|---|---|
| Version précédente (2026-S52 partielle) | 1,019 | n/d | n/d | n/d |
| Tout appliqué | 0,968 | 1,052 | 1,132 | 1,349 |
| Sans étalement (HF-99) | 0,969 | 1,053 | 1,095 | 1,144 |
| Sans HF-101 | 0,968 | 1,052 | 1,132 | 1,349 |
| Sans les deux | 0,969 | 1,053 | 1,095 | 1,144 |

Lecture : le gain sur le modèle publié (1,019 vers 0,968) vient de la collecte refaite (republications retirées,
typage, sources complètes), pas de l'étalement ni de HF-101, sans effet mesurable sur la persistance. L'étalement
dégrade les modèles d'apprentissage (empilement 1,095 vers 1,132 ; variante crédits 1,144 vers 1,349) ; la cause
n'est pas établie. Les règles sont décidées sur le principe (représenter le
montant de chaque année), pas sur ce score ; elles ont été approuvées par l'utilisateur le 24/12/2026.

## 8.17 Publication sur `donnees-fr` sans aucune donnée sur une personne physique (23 décembre 2026, correctif)

Le dépôt est public. Jusqu'au 22 décembre 2026, la branche `donnees-fr` publiait, en plus des tables consolidées masquées :
les fichiers des aides par source (`collecte/<version>/aides/*.parquet`), écrits AVANT le masquage ; le cache de l'API Sirene
complet ; l'extrait complet du stock Sirene. Ces fichiers contenaient des SIREN de personnes physiques (9 892 distincts dans les
fichiers par source, 6 718 dans le cache, 9 852 dans l'extrait, dont 779 en diffusion partielle) et le texte libre « objet »
des lignes masquées ; aucun nom. Correctif :

- les fichiers par source sont masqués par la même fonction que la table consolidée (`masque.apply`) avant d'être écrits dans
  la version ; une source reprise repart de ces fichiers masqués ;
- le cache et l'extrait Sirene publiés ne gardent que les SIREN vérifiés « pas une personne physique » (API et stock) ;
- contrôle bloquant avant chaque publication (`python -m frstrat.collecte.garde_publication`) : un SIREN réel non vérifié dans
  n'importe quel Parquet du dossier préparé arrête la publication ;
- le stock Sirene est lu avant l'API ; les personnes physiques qu'il désigne ne sont plus envoyées à l'API (masquées dans tous
  les cas). Dans une session neuve, l'extrait restauré n'ayant plus les personnes physiques, le stock est retéléchargé si plus
  de 500 SIREN demandés y manquent par rapport au dernier téléchargement.

La branche a été republiée le 23 décembre 2026 (commit orphelin unique, contrôle passé). Les commits remplacés ne sont plus
référencés par le dépôt, mais GitHub peut les garder accessibles par leur identifiant tant qu'ils ne sont pas purgés ; leur
suppression définitive se demande au support GitHub (« remove cached data »).

## 8.18 Budget de l'État 2015-2020 (23 décembre 2026 ; HF-103, approuvée)

Jeux ajoutés à `budget_etat` (data.economie.gouv.fr et static.data.gouv.fr, ressources listées sur data.gouv.fr, une requête par
fichier, téléchargement ciblé) : LFI 2016 (avec LFI 2015 et PLF 2016) et LFI 2017 (avec PLF 2017), CSV budget général par action et
titre ; PLF 2018 et PLF 2019, CSV budget général par destination ; LFI 2018, CSV action × catégorie × titre (budget général
retenu) ; LFI 2019, export JSON par programme ; PLF 2020 et LFI 2020, CSV crédits par action. Les exports JSON des autres jeux
sont vides : seules les pièces jointes portent les données. Totaux CP du budget général : 396 Md€ (LFI 2015) à 479 Md€ (LFI 2020) ;
raccord vérifié avec 2021 (programme 172 : 6,94 Md€ en LFI 2020, 7,16 Md€ en LFI 2021).

Le changement de colonnes de la source, voulu, est déclaré par son empreinte dans `collecte.colonnes_acceptees` ; tout autre
changement continue d'arrêter la source. Effet mesuré : nul sur le modèle publié et sur la variante crédits (voir HF-103).

Incident du 23/12/2026 : la collecte du seul budget de l'État a reconstruit la table des entreprises depuis le cache de l'API
Sirene sans l'extrait du stock ; 13 SIREN que l'API dit « société » mais que le stock classe personne physique y sont restés.
Le contrôle avant publication les a signalés ; une publication faite à la main sans ce contrôle bloquant les a exposés environ deux
minutes (commit c8f32b8d, remplacé par 2d240980 ; aucune ligne d'aide ne les portait, aucun nom). Correction : l'extrait local
du stock fait foi à chaque collecte, même sans Sirene ; test de non-régression ajouté. La publication manuelle passe désormais
toujours par `garde_publication` et s'arrête s'il échoue.

## 9. Budget de l'État (PLF 2027 et LFI 2021 à 2026) : source `budget_etat`

Ajoutée le 17 décembre 2026. Collecteur `frstrat/collecte/sources/budget_etat.py`, table `budget_etat` (colonnes : annee, etape `plf`/`lfi`, perimetre, mission, programme_code, programme_libelle, action, operateur, ae, cp, jeu, source_url, licence, publie_le). Hôte unique : `data.economie.gouv.fr` (jeux et pièces jointes), métadonnées de licence et de date sur `www.data.gouv.fr/api/1/`. Un jeu par ligne ci-dessous ; 1 requête par seconde et par hôte, User-Agent `fr-strat`, reprises avec attente sur erreur réseau, aucun contournement de 401/403/429.

| Jeu (clé) | Étape et années | Périmètre | Licence |
|---|---|---|---|
| `lfi2021` : LFI 2021, crédits AE/CP (pièce jointe CSV) | LFI 2021 | crédits par programme et action, AE et CP | Licence Ouverte 2.0 |
| `lfi2022` : LFI 2022 détaillée (pièce jointe CSV) | LFI 2022 | idem | Licence Ouverte 2.0 |
| `lfi2023` : crédits votés LFI 2023 par destination et nature | LFI 2023 (PLF + amendements) | idem | Licence Ouverte 2.0 |
| `plf2024`, `plf2025` : dépenses selon destination et nature | PLF 2024, PLF 2025 | idem | `plf2024` : non spécifiée (data.gouv.fr et data.economie.gouv.fr) ; `plf2025` : Licence Ouverte 2.0 |
| `bv2024`, `bv2025`, `bv2026` : budget vert | LFI N-1 et PLF N (2023-2024, 2024-2025, 2025-2026) | crédits de paiement seulement, lignes « Crédits budgétaires » : périmètre plus étroit | Licence Ouverte 2.0 |
| `operateurs2027` : PLF 2027, PAP Opérateurs, subventions LFI N-1 et PLF N (publié le 09/11/2026) | LFI 2026 et PLF 2027 | subventions de l'État aux opérateurs, par programme (288 lignes, 68 programmes) | Licence Ouverte 2.0 |

Étape : le PLF 2027 est déposé (jeu publié le 09/11/2026) ; aucun jeu « LFI 2027 » n'est publié au 17/12/2026 (veille hebdomadaire, indicateur `budget_etat.jeux_lfi_2027_publies`). La promulgation de la LFI 2027 n'est donc pas vérifiable ici.

Limites, vérifiées par recherche dans les catalogues : il n'existe pas en données ouvertes accessibles de jeu des crédits par programme pour le PLF 2027, ni pour la LFI 2026 (hors budget vert), ni pour la LFI 2024 et 2025 (hors budget vert, CP seulement). La variation PLF 2027 contre LFI 2026 n'est donc calculable que sur le périmètre « subventions aux opérateurs » (proxy, HF-87/HF-88) ; on ne compare jamais deux périmètres différents. Les programmes sans opérateur subventionné (par exemple le programme 380, Fonds vert) n'ont pas de variation PLF 2027 (valeur manquante, jamais zéro). Programme nouveau en PLF 2027 (386 Forêt) : variation non définie.

Actualités PLF 2027 : `www.budget.gouv.fr` est protégé par un défi JavaScript (Incapsula) dès `robots.txt` ; `/rss.xml` renvoie 403 et la page de flux renvoie le défi : aucun flux consultable sans contournement, rien n'est contourné. Légifrance est protégé par un défi Cloudflare ; `www.economie.gouv.fr` est refusé par le proxy. Les actualités PLF 2027 de la plateforme sont donc dérivées des jeux ouverts (date de publication, variations de crédits, changements d'une semaine à l'autre), rubrique « Budget ».

## 10. Aides de Bpifrance (i-Nov) et fonds européens des Régions (28 décembre 2026 ; HF-107, approuvée le 30/12/2026)

Demande : intégrer les aides Bpifrance, les aides FEDER et celles des Régions. Les subventions régionales sont déjà couvertes (`subv_regions`, `occitanie_subventions`, `idf_*`, SCDL). Cette section ajoute deux sources d'aides.

| Source | Jeu et accès | Licence | Lignes lues / gardées | Règle |
|---|---|---|---|---|
| `inov_laureats` | data.enseignementsup-recherche.gouv.fr, `fr-esr-laureats-concours-i-nov`, export JSON avec `select=` (nom d'entreprise non demandé) | Licence Ouverte 2.0 | 753 / 705 (48 sans montant de subvention, dont 45 de 2018) | subvention ; année de publication des résultats (2018 à 2025) ; dispositif `i_nov` |
| `fonds_ue_regions`, Île-de-France 2014-2020 | data.iledefrance.fr, `gestion-des-fonds-europeens-liste-des-operations` (modifié en décembre 2022) | Licence Ouverte 2.0 | 1 121 | coût total éligible x taux UE (fraction) |
| `fonds_ue_regions`, Île-de-France 2021-2027 | data.iledefrance.fr, `gestion-des-fonds-europeens-en-ile-de-france-liste-des-operations-2021-2027` (data.gouv 6a321c3c6d45c8b114467379, juin 2026) | Licence Ouverte 2.0 | 207 | coût total x taux UE (pourcent) |
| `fonds_ue_regions`, Bretagne | data.gouv 622fd789cb48ee52c9927462, tabular-api ressource 88c6bc8f (données mises à jour le 24/03/2025) | Licence Ouverte 2.0 | 1 344 (8 sans taux lisible) | coût total x taux UE |
| `fonds_ue_regions`, Normandie 2021-2027 | data.gouv 6a9a8313a850fcd699b349b8, tabular-api ressource c57b91be | Licence Ouverte 2.0 | 613 | montant UE explicite |
| `fonds_ue_regions`, Pays de la Loire 2014-2020 | data.gouv 5b4cd62bb595080a07d496c9, tabular-api ressource 595f1dad | ODbL (acceptée par l'utilisateur le 28/12/2026) | 904 (1 sans montant) | montant UE explicite ; SIRET de la liste |

**Ajout du 29/12/2026 : listes publiées sur les sites des Régions.** Aucune licence n'est indiquée : réutilisation au titre des informations publiques (CRPA L321-1 et L322-1 : mention de la source et de la date de dernière mise à jour, sans altération ni dénaturation du sens) ; attributions dans `frstrat/collecte/LICENCE_DONNEES.md`. `robots.txt` lu sur chaque hôte avant tout accès ; seuls les fichiers ci-dessous sont demandés.

| Liste (jeu) | Fichier | Mise à jour annoncée | Lignes | Part UE | Règle |
|---|---|---|---|---|---|
| Centre-Val de Loire 2021-2027 (`centre_val_de_loire`) | europeocentre-valdeloire.eu, ZIP contenant un XLSX (`liste-des-operations-publicite-po-feder-fse-2021-2027.zip`) | 31/12/2023 | 102 | 87,9 M€ | part UE explicite (« UE € ») |
| Occitanie 2021-2027 (`occitanie_2021_2027`) | europe-en-occitanie.eu, XLSX | septembre 2026 | 941 | 525,1 M€ | **calculée** : coût total x taux UE (la liste n'a pas de part UE) |
| Occitanie 2014-2020, Pyrénées (`occitanie_poi_2014_2020`) | idem, XLSX | juillet 2025 | 58 | 25,0 M€ | part UE explicite ; opérations aussi en Nouvelle-Aquitaine, rattachées à l'Occitanie |
| Occitanie 2014-2020, Languedoc-Roussillon (`occitanie_polr_2014_2020`) | idem, XLSX | juillet 2025 | 1 445 | 574,8 M€ | part UE explicite |
| Occitanie 2014-2020, Midi-Pyrénées et Garonne (`occitanie_pompg_2014_2020`) | idem, XLSX | juillet 2025 | 1 296 | 608,9 M€ | part UE explicite ; ligne finale de total écartée |
| Guyane 2021-2027, FEDER (`guyane_feder`) | europe-guyane.fr, CSV (cp850) | octobre 2024 | 49 | 4,1 M€ | part UE explicite |
| Guyane 2021-2027, FSE+ (`guyane_fse`) | europe-guyane.fr, CSV (UTF-8) | octobre 2024 | 8 | 3,6 M€ | part UE explicite |

Ces listes sont des listes d'opérations programmées (aucune colonne d'état) et ne publient aucun SIRET : identification par le nom (HF-107). Les colonnes de résumé ne sont pas reprises.

**ODbL.** Attribution exigée : « Région des Pays de la Loire, ODbL ». La base dérivée publiée sur `donnees-fr` qui comporte ces lignes est diffusée sous ODbL.

Toutes les requêtes : 1 par seconde et par hôte, User-Agent `fr-strat`, API documentées seulement. Aucun brut des listes n'est gardé sur disque (il contiendrait les noms des bénéficiaires). `objectif` reste vide. Nature du montant : `contribution_ue` (fonds) et `attribue` (i-Nov). La période de chaque opération alimente l'étalement HF-99. Les programmations 2014-2020 et 2021-2027 ne sont pas strictement comparables (périmètres, taux, fonds : FTJ et FSE+ nouveaux, REACT-EU temporaire) : la rupture est signalée, aucun ajustement.

**Identification.** SIRET de la liste quand elle le donne (Pays de la Loire) ; sinon nom exact et unique dans l'API Recherche d'entreprises (voir HF-107). Cache local `data/fr/cache/noms_ue/` : personnes morales identifiées seulement ; jamais publié (`garde_publication` bloque toute présence, test dédié). Les échecs d'identification sont gardés sans aucun nom (paragraphe suivant).

**Cache des échecs (HF-111, approuvée le 30/12/2026).** Sans lui, chaque bénéficiaire non identifié était redemandé à chaque exécution. Le dossier local `data/fr/cache/noms_ue/` garde désormais, pour chaque échec, l'empreinte HMAC-SHA256 à clé du nom normalisé et des départements attendus (la requête elle-même ne porte que le nom), avec la date et le motif (« aucun résultat », y compris hors des départements attendus ; « ambigu » ; « personne physique présumée »). Aucun nom n'y figure. La clé (32 octets aléatoires, `cle_empreinte`, droits 0600) est créée au premier usage, n'est ni affichée ni publiée ; perdue, elle est recréée et l'ancien cache est supprimé. Une entrée vaut 90 jours, puis la requête est refaite (le répertoire Sirene évolue). Les erreurs réseau, 429, 5xx et les requêtes refusées ne sont pas gardées. La règle d'identification (HF-107) est inchangée : à réponses égales de l'API, la sortie est la même, seule la durée change. Le cache est propre à la machine : dans un conteneur neuf, il est reconstruit à la première exécution. Réglage : `cache_echecs_noms` dans `config/fr/settings.yaml`.

**Complétude** (`panel.yaml`) : `complete` 2024 pour les deux sources ; dispositifs de Normandie observés à partir de 2021, des Pays de la Loire jusqu'en 2021, du Centre-Val de Loire de 2021 à 2022 (liste au 31/12/2023), de Guyane de 2021 à 2023 (octobre 2024). Convention : dernière année entière = année précédant la mise à jour de la liste. L'Occitanie (septembre 2026) suit la borne commune.

**Mesure (collecte 2026-S53, première passe du 28/12/2026).** 4 179 opérations gardées, part UE 2 162 M€ ; i-Nov 705 aides, 518 M€. SIREN vérifié (part des lignes / du montant) : Île-de-France 31 % / 28 %, Normandie 47 % / 52 %, Bretagne 46 % / 49 %, Pays de la Loire 100 % / 100 % (SIRET publié). Recouvrements (même SIREN et même année, montant à 10 % près) : fonds européens avec `subv_regions`, SCDL et `idf_*` 287 opérations ; i-Nov avec minimis aucun, avec les autres sources 13. Le dédoublonnage existant retire 86 lignes de `fonds_ue_regions` et 3 d'i-Nov ; des doubles comptes partiels (part UE et subvention régionale publiées séparément, montants différents) restent possibles. Les dispositifs nouveaux (`ue:*`, `i_nov`) ont 2024 pour dernière année complète : ils entrent dans le test glissant et la pertinence, mais ne sont ni prévus ni classés tant que leur année de base (2025) n'est pas complète.

**Mesure (collecte 2026-S53, après ajout des listes du 29/12/2026).** `fonds_ue_regions` : 8 078 opérations après nettoyage (3 991 M€), 7 848 (3 891 M€) après le dédoublonnage existant entre sources (230 retirées, dont 144 en Occitanie) ; aucune ligne écartée dans les nouvelles listes. Ce même dédoublonnage retire aussi 30 lignes d'`occitanie_subventions` (10,5 M€) et 1 d'`annexe_jaune` (0,3 M€), désormais doublées par une opération européenne. SIREN vérifié (part des lignes / du montant, avant dédoublonnage) : Occitanie 44 % / 66 %, Guyane 51 % / 53 %, Centre-Val de Loire 16 % / 6 % (opérations portées pour l'essentiel par un même bénéficiaire sans correspondance exacte de nom). Recouvrements avec `subv_regions`, `occitanie_subventions`, SCDL et `idf_*` (même SIREN, même année) : 540 opérations à 10 % près (179 M€), 280 à 1 % près (104 M€) ; des doubles comptes partiels restent possibles.

### Sources écartées

| Source | Motif |
|---|---|
| `data.bpifrance.fr` | ne répond pas (502) |
| Kohesio (base européenne des projets) | API interne non documentée |
| Innov'up Leader PIA (data.iledefrance.fr, `entreprises-laureates-innovup-leader-pia`, 144 lignes) | aucun champ ni métadonnée documentée ne donne l'année d'attribution : l'aide ne peut pas être placée dans le temps |
| Auvergne-Rhône-Alpes (liste des opérations 2021-2027, europeenauvergnerhonealpes.fr, `/media/369/download`) | `robots.txt` interdit `/media/` : non téléchargée |
| La Réunion | 403 : non contourné |
| europe-en-france.gouv.fr | défi anti-robot : non utilisé |
| Guyane, liste FEAMPA | hors périmètre |
| i-LAB et i-PhD | données de personnes physiques, sans montant |
| Hauts-de-France, liste FEDER 2019 | licence non précisée et 403 |
| Autres Régions | pas de liste exploitable sur les hôtes autorisés |

## 11. Protection des données : noms de personnes dans les textes libres (HF-108, approuvée le 30/12/2026)

Le texte libre `objectif` est conservé pour les bénéficiaires vérifiés personnes morales, mais il cite parfois une personne (dirigeant d'un établissement, dotation portant un nom). `masque.apply` remplace donc « civilité + nom » par « [nom masqué] » sur toutes les lignes ; le `titre` des appels à projets reçoit le même traitement. Pour des dossiers de version déjà écrits, sans réseau :

    python -m frstrat.collecte.masquer_versions data/fr/collecte/AAAA-SNN [...]

La commande ne réécrit que les fichiers changés, puis contrôle qu'il ne reste aucune occurrence du motif (code de sortie 1 sinon). Limites : voir HF-108. Ce masquage réduit le risque, il ne garantit pas qu'aucun nom ne figure dans un texte libre.

## 12. Étude de causalité (HF-109, approuvée le 30/12/2026) : usage des données déjà collectées

Aucune source nouvelle. L'étude lit les tables `aap`, `contexte_long` (séries mensuelles), `budget_etat` et le panel. Limites des données d'appels : les jeux ANR (investissements d'avenir) et Occitanie n'ont pas de date d'ouverture ; la majorité des dates de `aap_tee` sont des 1er janvier (dates imputées), retirées de l'étude mensuelle. Voir `CAUSALITE.md`.

## Décisions demandées au commanditaire

1. **Fiabilité sur 2026.** 2026 n'est pas complète. Options : (a) mesurer la fiabilité sur la validation croisée par famille de dispositifs (2023-2025) ; (b) attendre mi-2027 et publier 2026 plus tard. **Recommandation : (a)**, avec l'interface qui indique « fiabilité mesurée par validation croisée ».
2. **TAM.** Options : (a) export manuel par une personne du commanditaire, par écran, pour la France et les années 2022 à 2026 (aides ≥ 100 k€ (seuil réglementaire non vérifié par sonde, HF-04)) ; (b) demande écrite à `COMP-TAM-SUPPORT@ec.europa.eu` ; (c) abandon du TAM, avec perte de la visibilité sur les grosses aides de Bpifrance, des régions et de l'État. **Recommandation : (b), puis (a) si la réponse tarde ; (c) uniquement si aucune des deux n'aboutit.**
3. **Bpifrance.** Options : (a) accepter de ne le voir qu'au travers du TAM, de France 2030 et du minimis ; (b) fournir un fichier ou un accès interne. **Recommandation : (a) pour la v1, en l'écrivant dans l'interface.**
4. **Périmètre entreprise.** Options : (a) entreprises seulement (SIREN de personnes morales hors collectivités et associations) ; (b) tous bénéficiaires, avec un indicateur de type. **Recommandation : (b) pour la table des aides, (a) pour les profils de ciblage** (HF-01).
5. **Réglementation.** Options : (a) `config/fr/reglementation.yaml` tenu à la main (événement, date, URL officielle, citation) ; (b) compte PISTE pour l'API Légifrance (délai et gestion de compte). **Recommandation : (a).**
6. **Budget manquant.** Options : (a) travailler avec PLF 2023-2025 et PAP opérateurs 2026-2027, en notant les trous ; (b) saisir à la main les crédits de 2022 et 2026 pour les programmes suivis. **Recommandation : (a) d'abord ; (b) seulement pour les programmes qui dominent les prévisions.**
7. **Source de jointure Sirene.** Options : (a) API Recherche d'entreprises à 1 requête/s avec cache (environ 14 h pour 50 000 SIREN) ; (b) fichier Sirene en masse (hors liste d'hôtes à ce jour). **Recommandation : (a), et demander l'ajout éventuel de l'hôte du fichier Sirene si le volume dépasse 50 000.**
8. **Registre de minimis.** Une seule année (2026), mais seule trace des petites aides. Options : (a) l'inclure en contexte et pour le ciblage, sans l'utiliser comme cible de prévision ; (b) l'exclure. **Recommandation : (a).**

## 13. Identifiants de ligne `aide_id` (HF-112, proposée)

`aide_id` = `<source>:<empreinte>` de la clé métier de la source (colonne `index` pour `minimis`). Il ne dépend pas de l'ordre des lignes du fichier : quand plusieurs lignes ont la même clé, elles sont départagées par leur contenu (colonnes lues de la source) ; les lignes strictement identiques sont numérotées `-2`, `-3`. Pour les fonds européens des Régions, la clé est la région, le fonds, l'année, les dates de début et de fin et le montant : les listes ne sont pas conservées (elles contiennent les noms des bénéficiaires) et l'identifiant se recalcule ainsi à partir de la table publiée seule.

Reprise des versions déjà écrites (sans réseau, idempotente) : `python -m frstrat.collecte.reprise_aide_id --brut data/fr/raw --correspondance DOSSIER_HORS_PUBLICATION data/fr/collecte/2026-S52 data/fr/collecte/2026-S53`. Seuls `aide_id` et `doublons` sont réécrits. La table de correspondance ancien -> nouveau n'est pas publiée. Le manifeste ne porte aucune empreinte des fichiers écrits.

