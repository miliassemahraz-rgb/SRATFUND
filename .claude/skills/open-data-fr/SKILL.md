---
name: open-data-fr
description: Trouver et exploiter les données ouvertes françaises et européennes utiles à la prévision des aides publiques (fr-strat, dépôt SRATFUND) — data.gouv.fr, portails Opendatasoft (data.economie.gouv.fr, enseignementsup-recherche), ADEME data-fair, INSEE BDM, Eurostat, API Recherche d'entreprises (Sirene), CORDIS, Banque de France Webstat ; licences, délais de publication, années complètes, sources fermées connues (TAM, Bpifrance, Légifrance, Aides-territoires, budget.gouv). À utiliser dès qu'on cherche une donnée publique pour la plateforme (« y a-t-il un jeu ouvert sur… », « trouve les lauréats de… », « ajoute un indicateur macro », « quelle série INSEE pour… », « le budget du programme 192 »), avant d'écrire un collecteur ou de conclure qu'une donnée n'existe pas.
---

# Open data pour fr-strat

La plateforme prévoit quels dispositifs, domaines et types d'entreprises seront financés. Elle a besoin
de trois familles de données ouvertes : **aides attribuées avec bénéficiaire** (cible des modèles),
**profil des bénéficiaires** (Sirene, pour le ciblage), **contexte** (macro, budget, réglementation).
Ce skill dit où chercher, comment interroger, et ce qui a déjà été essayé sans succès — pour ne pas
refaire une sonde vaine ni conclure trop vite qu'une donnée manque.

Points d'entrée détaillés et exemples de requêtes : `references/sources.md`. Inventaire mesuré
(volumes, années, taux de SIREN) : `frstrat/docs/SOURCES.md`.

## Démarche

1. **Chercher d'abord sur data.gouv.fr** (catalogue national, moissonne la plupart des portails) :
   `GET https://www.data.gouv.fr/api/1/datasets/?q=<mots>&page_size=20` ; puis le jeu
   `/api/1/datasets/<id>/` donne les `resources` (URL, format, date de dernière modification).
   Préférer la ressource CSV/Parquet la plus récente du producteur officiel.
2. **Si le jeu vit sur un portail Opendatasoft** (data.economie.gouv.fr, data.enseignementsup-recherche,
   webstat.banque-france.fr) : API explore v2.1, export complet par
   `/api/explore/v2.1/catalog/datasets/<id>/exports/csv|json` (pas de pagination à gérer, pas de
   plafond de 100 lignes comme sur `/records`).
3. **Vérifier avant d'adopter** : licence (Licence Ouverte 2.0 / ODbL / réutilisation Commission),
   identifiant bénéficiaire présent (SIREN/SIRET/TVA → SIREN), années couvertes et **dernière année
   complète** (comparer les volumes annuels : une année à moitié pleine fausse la prévision),
   fréquence de mise à jour, et si le fichier est un instantané (pas d'historique des états).
4. **Consigner** la source dans `frstrat/docs/SOURCES.md` puis l'implémenter avec le skill
   `collecte-pipeline-donnees` (acquisition : `collecte-web-scraping`).

## Ce qui ne marche pas (ne pas refaire, ne pas contourner)

| Source | État constaté (déc. 2026) | Voie légitime |
|---|---|---|
| TAM (aides d'État ≥ seuil) | application à session, pas d'export | demande à COMP-TAM-SUPPORT@ec.europa.eu ou export manuel déposé dans `data/fr/depot/tam/` |
| Bpifrance lauréats | `data.bpifrance.fr` ne répond pas ; aucune liste sur data.gouv | via TAM, France 2030, de minimis ; ou fichier fourni |
| Légifrance | 403 anti-robot | `config/fr/reglementation.yaml` tenu à la main ; API PISTE sur compte |
| Aides-territoires | 401 (jeton JWT) | jeton demandé au service, saisi via `request_credential` |
| budget.gouv.fr | défi JavaScript | jeux PLF sur data.economie.gouv.fr |
| Portails Opendatasoft (`Disallow: /api/` dans robots.txt) | pas un refus de réutilisation : robots.txt régit l'exploration | téléchargement ciblé de l'URL officielle du jeu (export, API explore documentée), 1 exécution/semaine, 1 requête/s, sans parcours de pages ; décision du 14/12/2026 (`SOURCES.md`) |
| CIR/CII montants | pas de données ouvertes | dépense fiscale PLF (contexte seulement) |

Un hôte absent de la liste du proxy (« Host not in allowlist ») n'est pas une source fermée : demander
son ajout à l'environnement `sratfund-fr`.

## Lire les données correctement

- **Montants** : distinguer nominal, engagé, versé et équivalent-subvention (`montant_type`). Ne pas
  additionner un prêt nominal et une subvention.
- **Années** : année d'octroi / de convention / de signature selon la source ; le Fonds Vert n'a pas de
  date (année = fichier). Le noter dans la docstring du collecteur.
- **SIREN** : depuis SIRET (9 premiers chiffres), depuis TVA intracommunautaire `FRkk<SIREN>`. Les
  personnes physiques (entrepreneurs individuels, nature juridique 1xxx) sont masquées en aval.
- **NAF/NACE** : `F.43.12` (de minimis) → `43.12` ; la section (lettre) vient de Sirene
  (`section_activite_principale`).
- **Délais de publication** : de minimis ~37 jours, Fonds Vert ~6 mois après l'année, ADEME
  quotidien mais année en cours incomplète, CORDIS mensuel, INSEE BDM mois m publié en m.
- **Instantanés** : ADEME et CORDIS ne gardent pas l'état passé ; un test « au 31/12/2024 » filtre par
  date sans savoir ce qui était publié alors (fuite possible) — à signaler comme limite.

## Idées de sources à explorer (non sondées)

Listes FEDER/FSE régionales (data.gouv, couverture partielle), France 2030 (Caisse des Dépôts, SGPI),
Banque de France Webstat (crédit aux entreprises), BODACC (API Opendatasoft, agrégée : source `bodacc`), base Sirene en
fichier (data.gouv) si le volume de SIREN dépasse ce que l'API à 1 requête/s permet.
