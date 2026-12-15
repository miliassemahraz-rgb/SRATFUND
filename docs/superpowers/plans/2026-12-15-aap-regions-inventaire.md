# Inventaire des sources ouvertes d'aides et d'appels à projets, autres régions (phase 1)

Date de l'inventaire : 15 décembre 2026. Aucun code de collecteur, aucun commit. Inventaire fait par l'API data.gouv.fr (`organizations?q=`, `datasets?organization=<id>&q=`, `datasets/<id>/`) et par le proxy `tabular-api.data.gouv.fr` (`/api/resources/<rid>/profile/` puis `/data/?page_size=2` ou 3). Le réseau a coupé la plupart des requêtes (« connection reset ») : chaque requête a été reprise avec attente croissante, une requête à la fois par fil, `User-Agent` « fr-strat (collecte open data) ». Aucun hôte régional n'a été sondé ; aucun refus 401/403/429 n'a été rencontré.

## Conclusion

**Aucune autre région ne publie, sur data.gouv.fr, de catalogue d'aides ou d'appels à projets daté comparable à ceux d'Île-de-France et d'Occitanie.** Les seuls jeux « catalogue » trouvés sont figés et sans dates : Provence-Alpes-Côte d'Azur (2019, 500 lignes) et Pays de la Loire (2017, mis à jour 2020). Sept régions publient des **subventions attribuées** au format SCDL (Bretagne, Centre-Val de Loire, Normandie, Pays de la Loire, Grand Est, Bourgogne-Franche-Comté, et partiellement Hauts-de-France par aides nominales) ; ce sont des signaux (quel dispositif, quel montant, quelle date de convention), pas des appels. Huit n'ont rien (Auvergne-Rhône-Alpes, Nouvelle-Aquitaine, Corse et les cinq outre-mer) ; PACA n'a qu'un catalogue figé de 2019.

**Aucun nouvel hôte n'est nécessaire pour les jeux utiles** : tous les CSV candidats sont lisibles via `tabular-api.data.gouv.fr` (hôte déjà autorisé), y compris ceux qui vivent sur `datanormandie.fr`, `datagrandest.fr`, `datasud.fr`, `sig.hautsdefrance.fr` et les portails Opendatasoft de Bretagne, Centre-Val de Loire et Pays de la Loire. Seul le jeu « dispositifs économiques » des Pays de la Loire (catalogue 2017, périmé) n'a pas répondu via tabular-api.

## Tableau récapitulatif

| Région (code) | Meilleur jeu trouvé | Verdict |
|---|---|---|
| Auvergne-Rhône-Alpes (84) | aucun (organisation « Région Auvergne-Rhône-Alpes », 2 178 jeux, quasi tous géographiques) | aucune source ouverte trouvée |
| Bourgogne-Franche-Comté (27) | `676944516d3a92c2fb87d6f8` conventions de subvention (SCDL), 6 128 lignes | subventions attribuées seulement |
| Bretagne (53) | `5d36f8119ce2e7204990b698` « Les subventions attribuées depuis 2014 » (SCDL), 104 855 lignes | subventions attribuées seulement |
| Centre-Val de Loire (24) | `6ac43cd161804ea9f7601dc1` et 8 autres années (2018 à 2026), SCDL | subventions attribuées seulement |
| Corse (94) | aucun (organisation « Collectivité de Corse », 105 jeux ; seule une statistique d'aide au logement de 2014) | aucune source ouverte trouvée |
| Grand Est (44) | `6a033463c762c94feac14ad0` conventions de subvention (SCDL), 24 958 lignes | subventions attribuées seulement |
| Hauts-de-France (32) | aides nominales par dispositif (MOBI, REHA, PERM, AREL, ACB) sur `sig.hautsdefrance.fr`, pas de catalogue | subventions attribuées seulement (partielles, par dispositif) |
| Normandie (28) | `6ad8036c081b381808921bc0` « Subventions de la Région Normandie (2016 à 2025) », 19 998 lignes | subventions attribuées seulement |
| Nouvelle-Aquitaine (75) | aucun (organisation « REGION NOUVELLE AQUITAINE » : un seul jeu, « AGEC ») | aucune source ouverte trouvée |
| Pays de la Loire (52) | `6ad16bc12568072054a47a2f` subventions (SCDL), 46 226 lignes ; `5b4cd6bea3a7297210e1c370` dispositifs économiques (catalogue 2017, sans dates) | subventions attribuées seulement (catalogue périmé en complément) |
| Provence-Alpes-Côte d'Azur (93) | `668d09dba847603d391cbe96` « Aides aux entreprises en PACA » (catalogue figé de 2019, 500 lignes, sans dates) | subventions attribuées : aucun jeu SCDL trouvé ; catalogue figé 2019 inutilisable pour 2027 : aucune source ouverte utilisable |
| Guadeloupe (01), Martinique (02), Guyane (03), La Réunion (04), Mayotte (06) | aucun jeu d'aides ou de subventions de la collectivité | aucune source ouverte trouvée |

## Détail par région

Colonnes des tableaux : « tabular-api » = `GET https://tabular-api.data.gouv.fr/api/resources/<rid>/profile/` répond 200 (essai du 15/12/2026). Les lignes sont celles du profil tabulaire. « Personnes » = colonnes à ne jamais lire.

### Auvergne-Rhône-Alpes (84)

- Organisation data.gouv « Région Auvergne-Rhône-Alpes » (`60784425bed18cfaefe5e653`, 2 178 jeux).
- Recherches `aides`, `appel`, `dispositif`, `soutien` dans l'organisation : aucun résultat ; `subvention` : requête échouée à trois reprises (réseau), non confirmée. Recherches globales par nom de région : aucun jeu d'aides.
- Verdict : **aucune source ouverte trouvée** (à rechercher sur le portail régional, non listé sur data.gouv ; hôte inconnu, pas sondé).

### Bourgogne-Franche-Comté (27)

| Champ | Valeur |
|---|---|
| Jeu | `676944516d3a92c2fb87d6f8` « Données essentielles des conventions de subvention de la Région Bourgogne-Franche-Comté » |
| Producteur, licence, mise à jour | Région Bourgogne-Franche-Comté ; non spécifiée (`notspecified`) ; 14/01/2025 |
| Ressource | `2e4d9204-6b0f-4750-a399-ec4f43534752`, `donnes-convention-subventions.csv` (1,1 Mo), `https://static.data.gouv.fr/resources/donnees-essentielles-des-conventions-de-subvention-de-la-region-bourgogne-fr…` |
| Hôte | `static.data.gouv.fr` (déjà autorisé) |
| tabular-api | oui (profil 200) |
| Lignes | 6 128 |
| Colonnes utiles | `objet`, `nature`, `montant`, `dateConvention`, `dispositifAide`, `pourcentageSubvention`, `idBeneficiaire` (SIRET ou RNA), `referenceDecision`, `datesPeriodeVersement`, `notificationUE` |
| Personnes | `nomBeneficiaire` (peut contenir des personnes physiques) à ne jamais lire |
| Pas de | date d'ouverture ou de clôture, thèmes, bénéficiaires visés, budget d'enveloppe |
| Verdict | **subventions attribuées seulement** |

Autres jeux de l'organisation (38 jeux) : « Covid-19, principales mesures pour les entrepreneurs » (`5f031c6bd6fb8e809dd06003`, 2020), sans dates d'appel exploitables. Aucun catalogue d'aides.

### Bretagne (53)

| Champ | Valeur |
|---|---|
| Jeu | `5d36f8119ce2e7204990b698` « Les subventions attribuées depuis 2014 » |
| Producteur, licence, mise à jour | Région Bretagne ; Licence Ouverte 2.0 ; 13/12/2026 |
| Ressource | `f382371b-…` (CSV, nom `subventions_attribuees_scdl0.csv`), `https://data.bretagne.bzh/api/explore/v2.1/catalog/datasets/subventions_attribuees_scdl0/exports/csv?use_labels=true` ; miroir `breizh.opendatasoft.com` |
| Hôte | `data.bretagne.bzh` (Opendatasoft ; hôte à autoriser seulement si tabular-api ne suffit pas) |
| tabular-api | oui (profil 200 et lecture de 3 lignes 200) |
| Lignes | 104 855 |
| Colonnes utiles | `dateconvention`, `montant`, `objet`, `nature`, `programme_code`, `programme_libl`, `programme_axe`, `idBeneficiaire`, `tiers_categorie`, `tiers_commune_insee`, `dossier_epci_libl`, `pourcentageSubvention`, `idRAE` |
| Personnes | `nomBeneficiaire` ; coordonnées `dossier_latitude`, `dossier_longitude`, `point_geo` (localisation de dossiers) à ne jamais lire |
| Verdict | **subventions attribuées seulement** (beaucoup de lignes : à agréger côté tabular-api plutôt que paginer ; page de 50 lignes maximum selon la documentation, non vérifié ici : 105 000 lignes feraient 2 100 requêtes, contraire à la règle « le moins de requêtes possible ») |

Autres jeux : « Aides aux entreprises dans le cadre de l'épidémie de COVID-19 en Bretagne » (`5eb0adadc43c60fcf7fe1b9e`, Licence Ouverte 2.0, 68 lignes agrégées par dispositif, département et section NAF : montants du Fonds de solidarité, sans dates) ; « Appels à projets maisons éclusières » (`684004172f9592aab088e14c`, 2017, un appel isolé) ; « État d'avancement des appels à projets recyclage friches » (`68cbc40cdf952493fcc0bc8c`, DREAL, pas la Région). Aucun catalogue d'aides ni d'appels de la Région.

### Centre-Val de Loire (24)

| Champ | Valeur |
|---|---|
| Jeux | un jeu par année : 2018 `5c4ae9be9ce2e71b15275b85`, 2019 `5ff3ae4f0d49440e995d201e`, 2020 `6244ef7dfc371b3d1deb4ce2`, 2021 `645c31bec2c4cf0d86f10162`, 2022 `65cffba78b7cdce91d102127`, 2023 `65cffba8114c3b30f5102127`, 2024 `6a1a28a0172687136ee21b3f`, 2025 `6aa88ccd706b7869e6ba1279`, 2026 `6ac43cd161804ea9f7601dc1` : « Conventions de subventions attribuées par la Région Centre-Val de Loire AAAA » |
| Producteur, licence, mise à jour | Région Centre-Val de Loire ; Licence Ouverte 2.0 ; 2026 mis à jour le 11/12/2026, 2025 le 14/09/2026, 2024 le 16/09/2026 |
| Ressource (2026) | `7367a7de-7844-41a7-994f-13429121a81f` (CSV), `https://data.centrevaldeloire.fr/api/explore/v2.1/catalog/datasets/conventions-de-subventions-attribuees-par-la-region-centre-val-de-loire-2026/exports/csv` ; JSON et Parquet aussi |
| Hôte | `data.centrevaldeloire.fr` (Opendatasoft) |
| tabular-api | oui pour 2026 (profil 200) ; autres années non testées une à une |
| Lignes | 537 (2026, année en cours) ; autres années non mesurées |
| Colonnes utiles | `nature`, `objet` (nom avec espace final), `montant` (idem), `DateConvention`, `idBeneficiaire`, `referenceDecision`, `pourcentageSubvention`, `conditionsVersement`, `DatePeriodedVersement`, `notificationUE`, `idRAE` |
| Personnes | `nomBeneficiaire` à ne jamais lire |
| Verdict | **subventions attribuées seulement** (neuf jeux d'une année chacun : un collecteur devrait lister les ids ; les noms de colonnes ont des espaces finaux) |

Aucune recherche (`aide`, `dispositif`, `appel`) n'a trouvé de catalogue d'aides (une recherche `aide` a échoué au réseau, relancée par `dispositif` sans résultat).

### Corse (94)

- Organisation « Collectivité de Corse » (`537d58eea3a72973a2dc026c`, 105 jeux).
- Recherches `appel`, `subvention` : aucun résultat ; `aide` : une statistique de 2014 sur l'aide au logement (`53807faba3a7297e4d35d717`) sans lien avec les aides aux entreprises ; `dispositif` : échec réseau.
- Verdict : **aucune source ouverte trouvée.**

### Grand Est (44)

| Champ | Valeur |
|---|---|
| Jeu | `6a033463c762c94feac14ad0` « Données essentielles des conventions de subvention Région Grand Est » |
| Producteur, licence, mise à jour | Région Grand Est ; non spécifiée (la ressource `be426854-…` est un lien vers la Licence Ouverte Etalab 2.0, à vérifier) ; 20/10/2026 (CSV le 18/06/2026) |
| Ressource | `3bee6dfa-9df2-402a-a7bf-2477b11a86f8`, `subvention_region_grandest.csv`, `https://www.datagrandest.fr/geonetwork/srv/api/records/f9f20850-ab92-42ee-b188-e4eb76bd0b26/attachments/subvention_region_grandest.csv` |
| Hôte | `www.datagrandest.fr` (GeoNetwork) |
| tabular-api | oui (profil 200) |
| Lignes | 24 958 |
| Colonnes utiles | `annee`, `objet`, `nature`, `montant`, `dateconvention`, `idbeneficiaire`, `referencedecision`, `pourcentagesubvention`, `conditionsversement`, `datesperiodeversement`, `notificationue`, `idrae` |
| Personnes | `nombeneficiaire` à ne jamais lire |
| Verdict | **subventions attribuées seulement** |

Jeux anciens : « Liste des aides votées (favorables) pour les années 2012 à 2014 » (`56051a7988ee38595b5b59ee`, 2015, un jeu vide de ressource) : périmé. Recherche `appel` dans l'organisation : échec réseau, non confirmée.

### Hauts-de-France (32)

- Organisation « Région Hauts-de-France » (`5df935d8634f414e69469492`, 357 jeux). Licence : `notspecified` partout.
- Jeux d'aides **accordées** par dispositif, fichiers CSV ou Excel sur `sig.hautsdefrance.fr/ext/opendata/Economie/` : « Aide MOBI accordée… » (`6722c9b42be34c50ef20e0f1`, CSV de 600 lignes, mis à jour 12/09/2025, tabular-api oui, colonnes `Naf`, `SIRET`, `Commune`, `Code Insee`, `Montant Total Accorde`, `Date Validation Decision`, `Coût Prévisionnel Total HT`), « Aide REHA… depuis 2019 » (`68d67ca8dd55936e3c9c885b`, deux classeurs Excel de 2026, non testés), « Aide au permis de conduire (PERM) » (`6712f6f02432948efa2feb10`), « Aide à la rénovation énergétique des logements privés (AREL) » (`667005ba13503ed936c4be2e`), « Aide à la conversion au bioéthanol (ACB) » (`667005c113503ed936c4be3b`), « Unités de méthanisation financées par des aides européennes » (`6a8f7e3b3f9cd680dd06cfb5`), « Subventions européennes au titre des PO FEDER (mars 2019) » (`5e166f7706e3e76950ce8d4b`, 2019).
- Aucun catalogue des aides régionales, aucun appel à projets daté (la recherche `appel` ne renvoie que des appellations d'origine).
- Personnes : MOBI porte `TIERS ATTRIBUTAIRE - Nom` (artisans et commerçants, souvent des entrepreneurs individuels) : à ne jamais lire ; AREL et PERM visent des particuliers (hors périmètre).
- Hôte : `sig.hautsdefrance.fr` (non autorisé ; inutile si tabular-api répond, vrai pour MOBI, non testé pour les autres).
- Verdict : **subventions attribuées seulement** (jeux partiels par dispositif, signal faible).

### Normandie (28)

| Champ | Valeur |
|---|---|
| Jeu | `6ad8036c081b381808921bc0` « Subventions de la Région Normandie (2016 à 2025) » |
| Producteur, licence, mise à jour | Région Normandie ; Licence Ouverte 2.0 ; 15/10/2026 |
| Ressource | `2093a159-a697-4aa6-8fef-da9963743971`, `subventions_2016_2025.csv`, `https://www.datanormandie.fr/sites/default/files/dataset/ed4/a76f5-ca24-4be5-ac95-5c51cc6fe5cf/subventions_2016_2025.csv` |
| Hôte | `www.datanormandie.fr` (Drupal) |
| tabular-api | oui (profil 200) |
| Lignes | 19 998 |
| Colonnes utiles | `annee`, `objet`, `nature`, `montant`, `dateconvention`, `dispositifaide` (rattache la subvention à un dispositif), `idbeneficiaire`, `typetiers`, `datedecisiontri`, `nombreversements`, `localisationcodeinsee`, `pourcentagesubvention`, `referencedecision` |
| Personnes | `nombeneficiaire` à ne jamais lire |
| Verdict | **subventions attribuées seulement** (le jeu qui porte le meilleur libellé de dispositif) |

Autre jeu : « Organismes délégataires des aides à la pierre en Normandie » (DREAL, sans intérêt). Recherches `dispositif`, `aide` dans l'organisation : aucun catalogue.

### Nouvelle-Aquitaine (75)

- L'organisation « REGION NOUVELLE AQUITAINE » (`685a70a4ab6fabbfa27bbbea`) n'a qu'un jeu : « AGEC » (déclaration d'achats de réemploi, 30/06/2026). Les autres organisations « Nouvelle-Aquitaine » sont l'ARS, Atmo, une agence de biodiversité, un GIP, Nouvelle-Aquitaine Mobilités (transport). Aucun jeu d'aides ni de subventions.
- La Région a probablement son propre portail (non listé sur data.gouv, pas sondé).
- Verdict : **aucune source ouverte trouvée.**

### Pays de la Loire (52)

| Champ | Subventions attribuées | Dispositifs économiques (catalogue) |
|---|---|---|
| Jeu | `6ad16bc12568072054a47a2f` « Subventions de la Région des Pays de la Loire » | `5b4cd6bea3a7297210e1c370` « Aides aux entreprises de la Région des Pays de la Loire, 2017 » (jeu portail `234400034_040-002_dispositifs-economiques-de-la-region-des-pays-de-la-loire`) |
| Licence, mise à jour | Licence Ouverte 2.0 ; 15/10/2026 | ODbL (`odc-odbl`) ; 24/08/2020 (ressources du 05/02/2018 et 24/08/2020) |
| Ressource | `2b0da9ec-4986-4afe-9755-b54647ff7061` (CSV), `https://data.paysdelaloire.fr/api/explore/v2.1/catalog/datasets/subventions-de-la-region-des-pays-de-la-loire/exports/csv?use_labels=true` | `d19667cf-cb97-4862-8f71-bfd3286fd522` (CSV), `https://data.paysdelaloire.fr/api/explore/v2.1/catalog/datasets/234400034_040-002_dispositifs-economiques-de-la-region-des-pays-de-la-loire/exports/csv` |
| Hôte | `data.paysdelaloire.fr` (Opendatasoft) | `data.paysdelaloire.fr` |
| tabular-api | oui (profil 200) | non (profil 404 ; lecture de lignes : erreur 503 de base, deux essais ; l'autre ressource `11851692-…` sur `Data.paysdelaloire.fr/explore/…` : non confirmé) |
| Lignes | 46 226 | non mesuré |
| Colonnes utiles | `CODE_DOSSIER`, `LIBELLE_AIDE` (nom du dispositif), `LIBELLE_PROGRAMME`, `LIBELLE_OPERATION`, `dateConvention`, `MANDAT_VALEUR`, `referenceDecision`, `TGEN_Siret (Numéro)`, `NATURE_TIERS`, `GESTIONNAIRE` ; le montant n'est pas dans la liste du profil, à vérifier | non lues (échec) |
| Personnes | `nomBeneficiaire` à ne jamais lire | non évaluées |
| Verdict | **subventions attribuées seulement** | catalogue figé de 2017 à 2020, probablement sans dates d'appel : non utilisable pour 2027 |

Autres jeux : « Aides Régionales aux Économies d'Énergie pour les Particuliers (AREEP) » (`61aea61f94a238849d4ed799`, particuliers, hors périmètre).

### Provence-Alpes-Côte d'Azur (93)

| Champ | Valeur |
|---|---|
| Jeu | `668d09dba847603d391cbe96` « Aides aux entreprises en Provence-Alpes-Côte d'Azur » |
| Producteur, licence, mise à jour | Région Provence-Alpes-Côte-d'Azur (`534fffa8a3a7292c64a780d2`) ; Licence Ouverte 2.0 ; 11/02/2019 |
| Ressource | `804e57ef-13e6-4c98-a754-69d116d74ee5`, `AIDES-ENTREPRISES-COMPLET-REGION-SUD-REF.csv`, `https://www.datasud.fr/fr/dataset/datasets/3479/resource/3763/download/` |
| Hôte | `www.datasud.fr` (hors liste) |
| tabular-api | oui (profil et lecture de 2 lignes en 200) |
| Lignes | 500 |
| Colonnes | ` ID`, ` Nom`, ` Montant`, ` Financeur`, ` Objectifs`, ` Conditions`, ` Bénéficiaire`, ` Opérations éligibles` (noms précédés d'une espace) |
| Pas de | date d'ouverture, de clôture, thèmes, budget d'enveloppe |
| Personnes | aucune colonne de personne |
| Verdict | catalogue figé de 2019, mêlant aides de l'État, des collectivités et fiscales (par ex. exonérations ZFU) : **inutilisable comme catalogue AAP** ; aucun jeu de subventions attribuées trouvé (recherches `appel`, `subvention` vides ; seul jeu voisin : « Aides à la création et à la production cinématographique, archives », hors périmètre) |

### Guadeloupe (01), Martinique (02), Guyane (03), La Réunion (04), Mayotte (06)

| Territoire | Organisations trouvées | Aides, appels ou subventions |
|---|---|---|
| Guadeloupe | « Conseil régional de Guadeloupe » (`62320e1d3f0d2a802a49bce1`) : 0 jeu | aucun |
| Martinique | « Collectivité Territoriale de Martinique » (`5b3101ae88ee3837d4d0059b`) : 0 jeu ; « Martinique Transport » : 6 jeux (transport) | aucun |
| Guyane | « Collectivité Territoriale de Guyane » (`642436645cf9fb7c90276ae0`) : 166 jeux ; recherches `appel`, `subvention` et `aide` : aucun résultat | aucun |
| La Réunion | « Région Réunion » (`5ce68c7a8b4c414cd557fff1`) : 5 jeux (GTFS des Cars jaunes, achats de réemploi) ; « Conseil départemental de La Réunion » : 2 jeux | aucun |
| Mayotte | aucune organisation de la collectivité trouvée (seule une MDPH) ; une recherche « Conseil départemental de Mayotte » a échoué au réseau | aucun |

Verdict pour les cinq : **aucune source ouverte trouvée** sur data.gouv.fr (les portails propres de ces collectivités, s'ils existent, n'ont pas été sondés).

## Points de méthode et limites

- **Recherche data.gouv** : la recherche plein texte renvoie rien dès que la requête combine plusieurs mots (« aides appels à projets Région X »). Les requêtes courtes (un mot) filtrées par organisation ont fonctionné. Plusieurs recherches ont échoué malgré cinq reprises (réseau) : elles sont marquées « non confirmée » ci-dessus. Les jeux qui ne portent pas l'organisation de la Région (ex. dépôt par un opérateur, un GIP ou une agence) n'ont pas pu être exclus.
- **tabular-api** : testé par `/profile/` (en-têtes et nombre de lignes) sur 12 ressources : 11 en 200 ; PdL « dispositifs économiques » en 404/503. La taille de page maximale de l'API n'a pas été vérifiée (la documentation indique 50). Pour les gros jeux SCDL (Bretagne, Pays de la Loire, Grand Est), la voie raisonnable est une agrégation côté API (`__groupby`, `__sum`, `__count`), à vérifier lors de la phase 2, plutôt qu'un parcours page à page.
- **Signal SCDL** : toutes les tables de subventions partagent le schéma SCDL « conventions de subvention » (`objet`, `nature`, `montant`, `dateConvention` ou `dateconvention`, `idBeneficiaire`, `nomBeneficiaire`, `referenceDecision`, `pourcentageSubvention`, …). Elles ne contiennent ni date d'ouverture ni date de clôture : elles ne peuvent servir qu'à `origine = deduite` (vagues d'octroi, comme `frstrat/aap_deduites.py`) et non à la table `aap` en mode `catalogue`. Seuls Normandie (`dispositifaide`), Pays de la Loire (`LIBELLE_AIDE`), Bourgogne-Franche-Comté (`dispositifAide`) et Bretagne (`programme_libl`) portent un libellé de dispositif.
- **Licences** : Centre-Val de Loire, Normandie, Bretagne, Pays de la Loire (subventions) : Licence Ouverte 2.0 ; Bourgogne-Franche-Comté, Grand Est, Hauts-de-France : `notspecified` sur data.gouv (à noter dans `SOURCES.md` comme limite, d'après la règle du skill `collecte-web-scraping`).
- **Personnes physiques** : `nomBeneficiaire` / `nombeneficiaire` est présent dans tous les jeux SCDL et peut désigner des entrepreneurs individuels ou des associations représentées par une personne ; il ne doit jamais être lu. Le SIRET (`idBeneficiaire`) suffit pour la jointure Sirene, mais un SIRET d'entrepreneur individuel reste à masquer en aval (`frstrat/collecte/masque.py`). Les coordonnées de dossiers de Bretagne (latitude, longitude, commune du bénéficiaire) ne doivent pas non plus être lues.
- **Robots.txt** : non lu pour les hôtes régionaux (non sondés). Les ressources servies par `static.data.gouv.fr` suivent la « Décision robots.txt » du 14/12/2026 (téléchargement ciblé). La voie tabular-api évite de poser la question pour les portails régionaux.

## Hôtes à autoriser

**Aucun hôte n'est nécessaire** pour lire les jeux de subventions attribuées retenus (Bretagne, Centre-Val de Loire, Normandie, Pays de la Loire, Grand Est, Bourgogne-Franche-Comté) et le catalogue figé de PACA : `tabular-api.data.gouv.fr` et `www.data.gouv.fr` (déjà autorisés) suffisent.

Hôtes qui ne serviraient que si tabular-api est abandonné ou si l'on veut le brut d'origine (tous « hôte à autoriser », aucun n'a été sondé, pas de refus de proxy constaté) :

- `data.bretagne.bzh` (Bretagne ; miroir `breizh.opendatasoft.com`)
- `data.centrevaldeloire.fr` (Centre-Val de Loire)
- `www.datanormandie.fr` (Normandie)
- `data.paysdelaloire.fr` (Pays de la Loire ; seul hôte qui apporterait quelque chose de plus, car le catalogue « dispositifs économiques » 2017 n'a pas répondu via tabular-api)
- `www.datagrandest.fr` (Grand Est)
- `www.datasud.fr` (PACA)
- `sig.hautsdefrance.fr` (Hauts-de-France, jeux MOBI et REHA)

## Recommandations pour la phase 2

1. Ne pas créer de collecteurs `aap_<région>` en mode `catalogue` : aucune source ne le permet.
2. Si l'on veut un signal régional, un collecteur unique `subventions_regions` (origine `deduite`) lirait via tabular-api, avec agrégation par dispositif et par année, les jeux de Normandie, Pays de la Loire, Bourgogne-Franche-Comté, Bretagne et Centre-Val de Loire (les seuls à porter un dispositif ou un programme), sans lire les noms de bénéficiaires.
3. Pour les régions sans source (Auvergne-Rhône-Alpes, Nouvelle-Aquitaine, Corse, outre-mer, PACA actuelle) : demande d'un jeton Aides-territoires (`request_credential`), seule source nationale couvrant leurs aides avec dates (voir `SOURCES.md` § 8.11).
