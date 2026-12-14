# fr-strat J0 : note de faisabilité des sources françaises

Version 0.1, 14 décembre 2026. Vérifications faites le 14 décembre 2026 par requêtes réelles ; chaque chiffre vient d'un script de `phase0_fr/` (nommé entre parenthèses). Les fichiers bruts sont dans `data/fr/raw/` (ignoré par git). Inspiré de `docs/SOURCES.md` d'eu-strat.

## Synthèse

1. **Utilisable aujourd'hui, avec SIREN** : ADEME (41 345 aides, 2021 à 2026, 99,3 % de SIRET), Fonds Vert (2023-2025, SIREN/SIRET), CORDIS (participants français privés, 2022-2026), registre de minimis (2026 seulement, 28 259 aides). Les jointures vers la base Sirene (API Recherche d'entreprises) fonctionnent : 30 SIREN sur 30 retrouvés pour chacune des trois sources testées, sur de petits échantillons de 30 (le taux réel peut être un peu plus bas), mais 8 des 30 bénéficiaires du registre de minimis sont des entrepreneurs individuels (personnes physiques) à masquer.
2. **Le TAM n'a pas pu être collecté** : le site est une application web à session, la recherche par formulaire n'a pas abouti avec un client HTTP simple et aucun export direct n'a été trouvé. Je n'ai pas automatisé de navigateur. Sans TAM, les grosses aides (≥ 100 k€) de Bpifrance, des régions et de l'État ne sont pas visibles. C'est le trou principal.
3. **Bpifrance : aucune liste ouverte de lauréats trouvée** (le site data.bpifrance.fr n'a pas répondu à travers le proxy ; data.gouv ne contient que des indicateurs). France 2030 : une seule liste partielle (Caisse des Dépôts, « démonstrateurs ville durable »).
4. **Le budget par programme est partiel** : PLF 2023 à 2025 par programme et par action, exécution (RAP) 2024 et 2025 sous forme d'indicateurs de performance, budget vert PLF 2026 ; il manque la LFI 2022 en données et les crédits PLF/LFI 2026 par programme. Le CIR ne publie en ouvert que des listes d'experts agréés, pas les montants.
5. **2026 n'est pas une année complète** pour la plupart des sources (ADEME : 3 497 aides contre 6 747 en 2025 ; TAM : délai de publication ; minimis : démarre en 2026). Conséquence : la fiabilité des prévisions ne peut pas être publiée sur 2026 ; je propose la validation croisée par famille de dispositifs (décision 1).
6. **Conséquence pour les prévisions** : jeux historiques de 3 à 4 années par dispositif (2022 ou 2023 à 2025) ; les prévisions 2027-2029 seront à bandes larges et marquées « non testé » pour les dispositifs récents. L'Eurostat, l'INSEE et la Banque de France donnent le contexte macro sans difficulté.

## 1. Tableau des sources

| # | Source | Accès | Format | Années couvertes | Licence | Mise à jour |
|---|---|---|---|---|---|---|
| 1 | TAM (aides d'État) | `webgate.ec.europa.eu/competition/transparency/public`, sans clé, application web à session | HTML ; export non trouvé | non mesuré | non vérifiée | non mesurée |
| 2 | ADEME, aides financières | data.gouv `640afdff7a07961cdc232d19` ; CSV direct `data.ademe.fr/data-fair/api/v1/datasets/les-aides-financieres-de-l'ademe/convert` | CSV, 11,6 Mo | conventions 2021-01-22 à 2026-12-11 | Licence Ouverte 2.0 | quotidienne (maj du 13/12/2026) |
| 2b | Fonds Vert, projets subventionnés | data.gouv `66a215a463a9da4fb801b8cf` ; un CSV par année sur `static.data.gouv.fr` | CSV (+ XLSX) | 2023, 2024, 2025 (couverture déclarée 2023-01-01 à 2025-12-31) | Licence Ouverte 2.0 | annuelle (fichier 2025 du 22/06/2026) |
| 2c | Registre public des aides de minimis | data.gouv `6970b7d98239ebec02a4c6df` ; CSV `data.economie.gouv.fr/.../aides_minimis/exports/csv` | CSV, 4,8 Mo | octrois du 01/01/2026 au 10/12/2026 | non précisée sur data.gouv (« notspecified ») | quotidienne |
| 3 | CORDIS Horizon Europe | `cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip`, sans clé | ZIP de CSV, 38,6 Mo | signatures 2021 (20 projets) à 2026-11-20 | réutilisation Commission, attribution | mensuelle |
| 4 | Budget de l'État | data.economie.gouv.fr (Opendatasoft, API ouverte) ; `budget.gouv.fr` bloqué (défi JavaScript) | JSON/CSV par jeu | voir § 6 | Licence Ouverte 2.0 (jeux consultés) | variable |
| 5 | CIR / CII | data.enseignementsup-recherche.gouv.fr | JSON/CSV | listes d'agréments ; R&D des entreprises 2024 | Licence Ouverte 2.0 | voir § 7 |
| 6 | France Relance | data.economie.gouv.fr `france-relance-donnees-agregees`, `plan-de-relance-tableau-de-bord` | JSON/CSV | jusqu'en 2021-2022 | Licence Ouverte 2.0 | figé (2021) |
| 7 | Contexte | Eurostat (API), INSEE BDM (API, sans jeton), Banque de France Webstat | JSON / SDMX XML | jusqu'en 2025 (annuel), 2026-11 (mensuel) | libres | mensuelle à annuelle |
| 8 | Recherche d'entreprises | `recherche-entreprises.api.gouv.fr/search?q=<SIREN>`, sans clé | JSON | état courant (pas d'historique) | Licence Ouverte 2.0 (données Sirene) | continue |
| 9 | Bpifrance | `data.bpifrance.fr` : pas de réponse à travers le proxy ; data.gouv : indicateurs seulement | — | — | — | — |
| 10 | Réglementation | Légifrance : défi anti-robot (HTTP 403) ; PISTE sur compte | — | — | — | — |
| 11 | Aides-territoires | `aides-territoires.beta.gouv.fr/api` : 401 « JWT Token not found » | JSON | — | — | — |

## 2. Résultats par source

### 2.1 TAM (State Aid Transparency) — non collecté (`probe_tam.py`, `probe_tam5.py`, `probe_tam7.py`, `probe_tam8.py`, `probe_tam9.py`)

- Page d'accueil : écran de choix de langue, puis formulaire HTML `publicSearchForm` (POST `/public/search`, jeton CSRF). Champs vus : pays, régions d'autorité, titre et numéro de cas de la mesure, bénéficiaire (identifiant, nom, type), région, secteur d'activité, instrument, objectif, montant nominal, **élément d'aide** (équivalent-subvention), date d'octroi, autorité, entité mandatée, intermédiaire financier, Covid-19. Les champs voulus (identifiant national, NACE, taille, région, montant, instrument, objectif, date, autorité) existent donc ; la base juridique n'a pas été vue.
- Le serveur dépose un cookie de répartition de charge mal formé (`domain=;`) que `requests` ignore. En le conservant à la main (comportement normal d'un navigateur), la page de résultats `/public/search/results` s'ouvre mais affiche « Cannot be null » : la recherche « France » n'est pas retenue en session. La route `/public/search/export` répond en JSON d'erreur (« Can not save user data because of errors »).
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

Dernière signature : 2026-11-20. SIREN dérivé du numéro de TVA (`vatNumber` renseigné à 98,1 %, format `FRkk<SIREN>` valide à 99,8 %) ; PME renseigné à 99,9 %. La baisse de 2022 à 2025 reflète les cohortes d'appels (première vague de signatures en 2022), pas forcément un recul de la participation française. Le programme Horizon Europe n'a pas d'équivalent avant 2021 dans ce fichier (H2020 hors périmètre).

### 2.6 Budget de l'État (`probe_budget.py`, `probe_budget2.py`, `probe_budget3.py`, `probe_datagouv.py`)

Voir § 6 (matrice). `www.budget.gouv.fr` répond par un défi JavaScript (Incapsula) : non utilisé, rien contourné.

### 2.7 CIR / CII (`probe_cir.py`, `probe_cir2.py`)

Le MESR publie en ouvert : listes d'experts, d'organismes et de bureaux de style agréés CIR (31 092 lignes, maj 02/12/2026), CII (5 031), CICo (417), ainsi que « Les moyens consacrés à la R&D par les entreprises » (342 lignes, dernière année 2024, statut « Définitif »). **Aucun jeu de montants de CIR/CII par année ou par taille d'entreprise trouvé** ; ces chiffres figurent dans les rapports (annexes budgétaires, dépense fiscale) hors données ouvertes. Pour le CIR comme dispositif, la seule piste ouverte est la dépense fiscale du PLF (jeu `plf-2024-vm-tome-2_depenses-fiscales`, 468 lignes, PLF 2024).

### 2.8 France Relance (`probe_cir.py`)

`france-relance-donnees-agregees` : 199 835 enregistrements, dernière mise à jour 2021-09-06 ; `plan-de-relance-tableau-de-bord` : 155 enregistrements, 2021-07-01. Données figées, agrégées par région/département (pas de bénéficiaire). Utilisables comme contexte 2020-2021, pas comme historique 2022-2026.

### 2.9 Contexte (`probe_contexte.py`, `probe_contexte2.py`)

- Eurostat (geo=FR) : `nama_10_gdp` jusqu'à 2025 (maj 09/12/2026), `sts_inpr_a` jusqu'à 2025, `irt_lt_mcby_a` jusqu'à 2025, `rd_e_gerdtot` jusqu'à 2025. `nrg_pc_205` : semestriel, dimensions `siec`, `nrg_cons`, `tax`, `currency`, `unit` (jusqu'à 2026-S1, maj 19/10/2026) ; mon filtre initial était faux, la requête filtrée définitive reste à écrire en Task 2.
- INSEE BDM : `api.insee.fr/series/BDM/V1/data/SERIES_BDM/<idbank>` répond **sans jeton** (HTTP 200, SDMX XML). Série 001565530 « Indicateur du climat des affaires, tous secteurs » : dernière valeur 2026-11 = 94,6 ; 62 observations entre 2022-01 et 2026-11. **Défaillances d'entreprises : identifiant de série non retrouvé en J0** (le catalogue des flux n'a pas fourni de libellé « défaillances »). Le téléchargement CSV de `www.insee.fr` a échoué (erreurs de proxy).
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

- `data.bpifrance.fr` : hôte autorisé mais aucune réponse (erreurs de proxy après reprises). data.gouv, recherche « Bpifrance » : 4 jeux dont aucun n'est une liste de lauréats (véhicules à faibles émissions, rapport de la Cour des comptes 2017). Bpifrance n'est donc visible qu'au travers du TAM (aides ≥ 100 k€), de France 2030 et du registre de minimis.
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
| ADEME | **2024** (2025 probablement presque complète, à confirmer) | 2026 : 3 497 aides contre 6 747 en 2025 ; instantané unique, donc le retard de publication ne peut pas être mesuré directement. À mesurer par comparaison de deux instantanés (Task 2). |
| Fonds Vert | **2025** | fichier 2025 publié le 22/06/2026 ; le fichier 2026 n'existe pas encore |
| Minimis | aucune (2026 incomplète : décembre 212 lignes)  | un an d'historique seulement |
| CORDIS | 2025 ; 2026 en cours (signatures jusqu'au 20/11/2026) | mise à jour mensuelle |
| TAM | non mesurée | — |
| Eurostat | 2025 (annuel) | — |
| INSEE climat des affaires | 2026-11 | mensuel |
| MESR R&D entreprises | 2024 | — |
| Budget | PLF 2025 (crédits par programme) ; exécution RAP 2025 | voir § 6 |

## 5. Matrice dispositif × année (aides par année d'octroi)

« n » = nombre de lignes, « — » = source absente cette année. Les dispositifs sont ceux que j'ai pu mesurer en J0 (pas de décomposition par `dispositifAide` encore).

| Source / famille | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| ADEME toutes aides | 8 210 | 6 461 | 8 549 | 6 747 | 3 497 (incomplète) |
| Fonds Vert | — | 10 782 | 8 868 | 5 590 | — |
| CORDIS PRC français | 1 424 | 1 146 | 854 | 536 | 762 (en cours) |
| Minimis | — | — | — | — | 28 259 (partielle) |
| TAM | non collecté | | | | |
| Bpifrance | aucune source ouverte | | | | |

Conséquence : au mieux 3 années complètes par dispositif (2023-2025) et 4 pour l'ADEME et CORDIS ; 2022 absent pour le Fonds Vert (créé en 2023).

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

## Décisions demandées au commanditaire

1. **Fiabilité sur 2026.** 2026 n'est pas complète. Options : (a) mesurer la fiabilité sur la validation croisée par famille de dispositifs (2023-2025) ; (b) attendre mi-2027 et publier 2026 plus tard. **Recommandation : (a)**, avec l'interface qui indique « fiabilité mesurée par validation croisée ».
2. **TAM.** Options : (a) export manuel par une personne du commanditaire, par écran, pour la France et les années 2022 à 2026 (aides ≥ 100 k€) ; (b) demande écrite à `COMP-TAM-SUPPORT@ec.europa.eu` ; (c) abandon du TAM, avec perte de la visibilité sur les grosses aides de Bpifrance, des régions et de l'État. **Recommandation : (b), puis (a) si la réponse tarde ; (c) uniquement si aucune des deux n'aboutit.**
3. **Bpifrance.** Options : (a) accepter de ne le voir qu'au travers du TAM, de France 2030 et du minimis ; (b) fournir un fichier ou un accès interne. **Recommandation : (a) pour la v1, en l'écrivant dans l'interface.**
4. **Périmètre entreprise.** Options : (a) entreprises seulement (SIREN de personnes morales hors collectivités et associations) ; (b) tous bénéficiaires, avec un indicateur de type. **Recommandation : (b) pour la table des aides, (a) pour les profils de ciblage** (HF-01).
5. **Réglementation.** Options : (a) `config/fr/reglementation.yaml` tenu à la main (événement, date, URL officielle, citation) ; (b) compte PISTE pour l'API Légifrance (délai et gestion de compte). **Recommandation : (a).**
6. **Budget manquant.** Options : (a) travailler avec PLF 2023-2025 et PAP opérateurs 2026-2027, en notant les trous ; (b) saisir à la main les crédits de 2022 et 2026 pour les programmes suivis. **Recommandation : (a) d'abord ; (b) seulement pour les programmes qui dominent les prévisions.**
7. **Source de jointure Sirene.** Options : (a) API Recherche d'entreprises à 1 requête/s avec cache (environ 14 h pour 50 000 SIREN) ; (b) fichier Sirene en masse (hors liste d'hôtes à ce jour). **Recommandation : (a), et demander l'ajout éventuel de l'hôte du fichier Sirene si le volume dépasse 50 000.**
8. **Registre de minimis.** Une seule année (2026), mais seule trace des petites aides. Options : (a) l'inclure en contexte et pour le ciblage, sans l'utiliser comme cible de prévision ; (b) l'exclure. **Recommandation : (a).**
