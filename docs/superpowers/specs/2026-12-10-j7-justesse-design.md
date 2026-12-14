# J7 et J8 : des résultats plus justes (spec de conception)

Rédigé le 10/12/2026 sur la branche j6 (HEAD 125d34dd). Approuvée par l'utilisateur le 13/12/2026. Document de planification : aucun code modifié, aucun
backtest lancé. Les chiffres viennent de `results/forecast/backtest.json`, `results/forecast/2026-12/meta.json` et
`forecast.parquet`, ainsi que de calculs pandas en lecture seule faits le 10/12/2026 sur les liens Q1 v1 et
historiques, avec `signals._weighted`, `signals.signals` et `models.growth`. Un score n'établit pas de cause.

## 1. Intention

Demande de l'utilisateur : « améliorer le fonctionnement opérationnel de la plateforme, de façon à avoir des
résultats plus justes ». Il a choisi « les deux, modèle d'abord ». J7 traite donc le modèle et J8 la fiabilité
mensuelle.

**Buts.**
- J7 : faire que la position d'une priorité ne dépende plus du calendrier de publication des appels hors Horizon
  Europe. Le modèle C lit aujourd'hui « aucun appel connu » comme une baisse.
- J8 : obtenir une vraie exécution mensuelle validée, avec une alerte qui ne dépend pas de l'accès au dépôt.

**Non-buts.**
- Pas de nouvelle source de signaux politiques.
- Pas de refonte de la taxonomie, de Q1 ou de Q2.
- Pas de prévision 2028-2034.
- Pas de total des montants prévus.

**Anti-buts.**
- Pas de réglage fin sur 4 plis de réglage et 1 pli de mesure, soit environ 60 priorités par pli. Tout paramètre
  est fixé avant le calcul ou mesuré à asof, jamais appris pour maximiser un score.
- Pas de variable connue seulement après asof : un programme de travail modifié après asof ne compte pas, et un
  budget annuel publié au Journal officiel après le 31/12 non plus.
- Pas de seuil choisi en regardant le pli 2025.

## 2. Diagnostic chiffré

### 2.1 Le pli perdu (cible 2025) relève surtout d'Horizon Europe

Au 31/12/2024, aucun programme de travail couvrant 2025 n'était adopté, sauf pour le Fonds pour l'innovation :
- Horizon Europe 2025 a été adopté le 14/05/2025 ;
- Europe numérique 2025-2027 le 28/03/2025 ;
- LIFE 2025-2027 le 15/04/2025 ;
- le FED 2025 le 29/01/2025 (`config/forecast_indicators.yaml`).

Par programme, la couverture du pli était donc de 0 partout, sauf pour le Fonds pour l'innovation (3,11 Md€ connus
pour 2,37 Md€ d'aides sur douze mois). Le tableau suivant découpe le pli ; la colonne C donne la corrélation de rang
de C, la colonne RM celle du retour vers la moyenne.

| Cible | Groupe de priorités | n | C | RM | Part tombée à 0 |
|---|---|---|---|---|---|
| 2023 | avec appels connus | 52 | 0,70 | 0,31 | – |
| 2023 | sans appel connu | 25 | 0,36 | 0,43 | 72 % |
| 2024 | avec appels connus | 45 | 0,99 | 0,13 | – |
| 2024 | sans appel connu | 22 | 0,70 | 0,19 | 86 % |
| 2025 | avec appels connus | 6 | 0,94 | 0,54 | – |
| 2025 | sans appel connu | 50 | 0,50 | 0,56 | **8 %** |

Lecture : l'absence d'appels connus annonce une chute seulement quand le programme de travail de l'année suivante
est adopté. En 2025, il ne l'était pas, et C perd face au retour vers la moyenne (0,43 contre 0,57 sur l'ensemble
du pli). Découpage par programme dominant en 2025 :
- priorités à plus de 50 % Horizon : C 0,58 contre RM 0,65 ;
- autres priorités : C 0,22 contre RM 0,51.

### 2.2 Ce qui est connu à asof pour chaque programme hors Horizon

| Programme | Aides déclinées par an, 2021→2026 (M€) | Mois d'ouverture | Ce qui est connu au 31/12/o | En production (05/12/2026) |
|---|---|---|---|---|
| Europe numérique | 299, 277, 135, 169, 294, 126 | dispersés (36 % en novembre) | programme de travail couvrant o+1 adopté seulement pour o = 2021 et 2023 | programme de travail 2025-2027 adopté, date de décision non vérifiée ; aucun appel 2027 publié ; couverture 0 % |
| LIFE | 312, 227, 225, 327, 312, 302 | avril 66 %, mai 15 % | programme pluriannuel adopté (2021-2024), sauf au 31/12/2024 | programme 2025-2027 adopté ; appels 2027 attendus vers avril 2027 ; couverture 0 % |
| FED | 410, 229, 1 327, 541, 505, 413 | février, septembre, octobre | programme de travail annuel adopté de janvier à mars de o+1 (jamais connu au 31/12, sauf le FED 2026, adopté le 17/12/2025) | FED 2027 non adopté ; couverture 0 % |
| EDIP | –, –, –, –, –, 667 | avril, juin, octobre 2026 | aucun historique | aucun programme de travail dans la configuration ; couverture 0 % |
| Fonds pour l'innovation | 955, 1 817, 2 728, 2 371, 3 112, – | novembre et décembre (90 %) | date de lancement de l'appel (IF23, IF24) | pas d'aide dans les 12 derniers mois |

Variabilité d'une année à l'autre (aides de o+1 / aides de o) :

| Programme | Plage |
|---|---|
| LIFE | 0,73 à 1,45 |
| Europe numérique | 0,43 à 1,74 |
| FED | 0,41 à 5,79 |
| Horizon Europe | 0,81 à 1,28 |

### 2.3 En production

- Couverture : 23,9 %, soit 1,70 Md€ connus pour 7,11 Md€ d'aides.
- Horizon : 30 %. Le portail publie 197 appels 2027 à venir, pour 4,39 Md€ bruts, contre 12,97 Md€ bruts ouverts en
  2026.
- Hors Horizon : 1,51 Md€ d'aides sur douze mois (Europe numérique 129, FED 413, EDIP 667, LIFE 302 M€), et 0 appel
  connu.
- Priorités financées : 72. Pour 16 d'entre elles, plus de la moitié des aides vient d'un programme hors Horizon ;
  10 de ces 16 n'ont aucun appel publié.
- 21 priorités financées n'ont aucun appel publié, et C les classe vers le bas.

**Asymétrie entre le test et la production.** Dans les plis, un programme de travail adopté rend connus tous les
appels de o+1, repris tels que réalisés (H-32). La couverture par programme y vaut donc 0 ou au moins 0,7. En
production, seuls les appels déjà publiés sur le portail comptent. Europe numérique et LIFE ont leur programme de
travail adopté, mais une couverture de 0. Horizon a une couverture partielle (0,30), une valeur jamais vue dans les
plis.

### 2.4 Sources et interdits

| Information | État | Accès |
|---|---|---|
| Appels réalisés, appels à venir du portail F&T | collectés | autorisé |
| Dates d'adoption des programmes de travail | dans `forecast_indicators.yaml` | plusieurs sources sur digital-strategy et defence-industry-space, domaines interdits : à ne pas rouvrir |
| Texte des programmes de travail (sujets et montants indicatifs) | non collecté | PDF sur `ec.europa.eu/info/funding-tenders/.../wp-call/` (hôte autorisé, à vérifier un par un) ; `cinea.ec.europa.eu` absent de la liste des hôtes. Risque : le portail ne garde souvent que la version modifiée la plus récente, ce qui ferait fuir de l'information. |
| Budget annuel de l'UE par programme | non collecté | EUR-Lex bloqué (vérification JavaScript) ; CELLAR possible ; publication au Journal officiel après le 31/12, donc seul le projet de juin ou le vote de novembre est utilisable |
| Plafonds du CFP 2028-2034 (`data/processed/mff`) | collectés | hors sujet pour o+1 |
| Archives des appels à venir publiés mois par mois | inexistantes | à constituer (J8) |

## 3. Approches

### (a) Compléter le numérateur avec les programmes de travail

**Principe.** Extraire des programmes de travail adoptés à asof les sujets et montants indicatifs de o+1, puis les
classer avec Q1.

**Coût.** Une dizaine de PDF historiques, une extraction par Haiku et un passage Q1.

**Risque de fuite.** Élevé : il faut la version adoptée au plus tard à asof, et le portail sert souvent la version
modifiée. Pour rester cohérent, il faudrait aussi remplacer « tel que réalisé » par « tel qu'annoncé » dans tous
les plis.

**Effet sur 2025.** Nul : rien n'était adopté au 31/12/2024.

**Ce que verrait l'utilisateur.** LIFE et Europe numérique 2027 couverts. Pour LIFE, le montant n'est que par
sous-programme, pas par priorité.

### (b) Modèle par programme avec repli sous un seuil

**Principe.** Pour un programme dont la couverture est sous un seuil s, les priorités qu'il finance prennent la
référence naïve. Au-dessus, elles prennent C.

**Coût.** Faible.

**Risque de fuite.** Nul, car la couverture se mesure à asof.

**Défaut.** Dans les plis, la couverture vaut 0 ou au moins 0,7. Tout seuil entre les deux donne donc le même
backtest, mais décide à lui seul du sort d'Horizon en production (0,30). Le seuil serait un choix arbitraire, sans
aucun moyen de le valider.

### (c) Mélange pondéré par la couverture (recommandé, sous le nom R)

**Principe.** Rien n'est appris : on mélange C et la référence naïve, en pesant par la couverture mesurée à asof.

**Formule de R.**
1. κ_p = min(1, appels connus_p / aides des douze mois_p), déjà calculé par `next_year_coverage`.
2. Montant attendu : Â_i = appels connus_i + Σ_p (1 − κ_p) · aides_ip. La part non couverte est supposée stable.
3. κ_i = Σ_p s_ip · κ_p, où s_ip est la part des aides actuelles de la priorité i qui vient du programme p.
4. Score : g_i = [log1p(Â_i) − log1p(aides_i)] + (1 − κ_i) · RM_i, avec RM_i = −croissance de o−1 à o, ou 0 si
   o−1 n'a pas de données (pli 2021).

**Propriétés.**
- κ = 1 partout : R = C.
- κ = 0 partout : R ordonne comme RM, puisque le premier terme vaut 0.
- Couverture partielle (Horizon en production) : les appels connus sont complétés par la part non couverte, sans
  seuil.

**Risque de fuite.** Nul : κ, les parts et RM sont connus à asof.

**Effet attendu sur 2025.** Proche de RM sur les 50 priorités sans appel connu, et C sur les 6 priorités du Fonds
pour l'innovation. Ce n'est pas une promesse : R n'a pas été calculé.

**Autres plis.** Changement surtout pour les priorités FED, dont la couverture est toujours 0 au 31/12 : C les lit
aujourd'hui comme en baisse.

**Ce que verrait l'utilisateur.** Une position partiellement estimée par la tendance passée, et non plus « moins
bien placée (appels non publiés) ».

### (d) Calibrage conforme des fourchettes, par pli

**Principe.** Quantiles 10/90 des erreurs, hors pli, par tranche de κ_i (au moins 0,5, ou moins).

**Effet.** Aucun sur le classement ; des fourchettes plus honnêtes pour les priorités mal couvertes.

**Limite.** Environ 250 erreurs au total, et l'hypothèse que les années sont échangeables est fragile. La règle
H-34 (6) reste en vigueur : la fourchette n'est pas citée comme indicateur.

**Statut.** Complément optionnel de R, pas une alternative.

### Recommandation

Recommandation : **R**, approche (c) appliquée programme par programme, éventuellement avec (d).
- R ne demande ni collecte, ni seuil, ni réglage.
- Il corrige l'erreur constatée : un programme non publié est lu comme une baisse.
- Il redevient exactement C là où C est fiable.

Report de (a) : sans effet sur le pli perdu, et risqué faute de versions datées des programmes de travail.

## 4. Protocole de validation

**Candidats et références.**
- Candidats : C (actuel) et R, avec la variante R-stab, où la partie non couverte prend la stabilité au lieu de RM,
  pour montrer ce que RM apporte.
- Références : inchangées (stabilité, prolongement, retour vers la moyenne).
- Mesures : inchangées (corrélation de rang de la croissance, précision du top 20 des hausses, tendance exacte).

**Ordre des opérations.** La règle d'adoption est écrite dans `backtest.json`, avec horodatage, avant tout calcul de
R (même pratique que H-32 et H-33).

**Plis.** R n'apprend rien, il est donc évalué hors pli sur les cibles 2022 à 2025. Pour la cible 2022, RM n'existe
pas (repli sur la stabilité), et la comparaison se fait avec C seulement.

**Critère d'adoption : toutes les conditions suivantes.**
1. Moyenne des plis de réglage : R strictement supérieur à C en corrélation de rang, et au moins égal sur les deux
   autres mesures.
2. Non-régression par pli : aucune mesure de R inférieure de plus de 0,02 à celle de C, quel que soit le pli.
3. Mesure 2026 : la règle d'affichage H-32/H-33 est passée, et aucune mesure n'est inférieure de plus de 0,02 à
   celle de C (0,932, 0,850, 0,880). Avec 90 % de couverture en 2026, on attend R ≈ C.
4. Couverture et performance de R par pli publiées à côté de celles de C.

**Mention obligatoire.** « test exploratoire : le pli 2025 était connu quand R a été conçu ».

**Validation prospective.** Les prévisions 2026-12 de C et de R sont figées avec leur empreinte. Elles seront
comparées sur la cible 2027, lisible vers janvier 2028.

**Si R ne bat pas C.** On garde C et on corrige seulement l'affichage. Une priorité dont κ_i est inférieur à 0,5
reçoit la position « non classée : programme sans appels publiés pour l'an prochain » au lieu de « moins bien
placée ». Elle est exclue du top 20 affiché.

## 5. Effets sur les sorties

**Page Streamlit « Prévisions » et tableau de bord.**
- Nouvelle colonne « Couverture de l'an prochain des programmes financeurs » (κ_i). Précision du 14/12/2026 : elle
  s'appelait « part de l'an prochain déjà publiée », libellé inexact (κ_i est la couverture des programmes qui financent
  la priorité, pondérée par ses parts, et non la part publiée de la priorité) ; renommée, aucun calcul ne change.
- Si κ_i < 0,5 : mention « position estimée en partie par la tendance passée ».
- Le libellé NOT_PUBLISHED disparaît si R est retenu.
- Le graphe de fiabilité montre C et R par pli.

**Note stratégique.**
- Faits tracés : κ par programme et comparaison R/C.
- Contrôle lexical inchangé ; aucun total prévu.

**Export (Excel/CSV).** Colonnes `couverture_priorite`, `part_reference_naive` et `modele` (C ou R) ;
`coverage_lines` est réécrit par programme.

**Plateforme web.** Aucune n'existe dans le dépôt (Streamlit local, exports dans `results/exports/`). La destination
est à préciser (voir la question 3).

**Hypothèses à ouvrir.**
- H-36 : définition de R, sources de κ, règle d'adoption, mention exploratoire.
- H-37 : asymétrie entre le test (« tel que réalisé ») et la production (« publié sur le portail »), limite connue
  et non corrigée par R.
- H-38 : contrôles et alertes J8.
- H-39 : export vers la plateforme web.

## 6. J8 : fiabilité mensuelle (liste courte)

1. **Valider J5 par une vraie exécution**, le 02/01/2027 (H-26). Préalables :
   - accès en écriture au dépôt pour la session planifiée, puisque C-14 a montré des push refusés en HTTP 403 ;
   - test des limites d'usage de H-31.

   Critère : code de sortie 0, version publiée, état poussé, journal complet.
2. **Alerte indépendante du dépôt.**
   - Une seconde tâche planifiée, 2 h 30 après la première, vérifie un marqueur de fin.
   - Si le marqueur manque, elle envoie une notification push. Cela couvre l'arrêt brutal sans trace de C-14.
   - Le relais écrit une ligne à chaque attente sur limite d'usage.
3. **Contrôles de complétude avant publication.**
   - Projets collectés comparés aux projets annoncés par programme (cas Europe numérique : 898 sur 907).
   - Volume à au moins 80 % du mois précédent (existe).
   - κ par programme comparé au mois précédent.
   - Une baisse sans cause datée bloque la publication.
4. **Contrôles de fraîcheur.** Date de la dernière ouverture d'appel, date d'observation des appels à venir, âge de
   chaque source, affichés et bloquants au-delà d'un seuil.
5. **Archive mensuelle des appels à venir** (`calls_programmed`) sur la branche `etat`. Elle constitue l'historique
   daté qui manque pour mesurer l'asymétrie H-37 et, plus tard, pour valider (a).
6. **Export CSV vers la plateforme web à chaque version**, avec empreinte, après les contrôles 3 et 4 seulement.

## 7. Décisions de l'utilisateur (10 et 11/12/2026)

**D1. Approche : R, mélange selon la couverture** (choix « R : mélange selon couverture »). Protocole de la section 4
inchangé. Si R échoue au critère d'adoption, on garde C et on applique seulement la correction d'affichage décrite à la
fin de la section 4.

**D2. Référence pour la part non couverte : retour vers la moyenne** (choix « Retour vers la moyenne »). R-stab
(stabilité à la place du retour vers la moyenne) est calculée et publiée à côté de R dans `backtest.json`, la note et
la page, avec la mention « test exploratoire : le pli 2025 était connu quand R a été conçu ».

**D3. Alerte J8 : notification sur téléphone** (choix « Notification sur téléphone »). Hors périmètre J7 ; reprise
dans la spec J8.

**D4. Défaut des cibles J6, corrigé dans J7** (choix « Corriger dans J7 »).
- Constat du 10/12/2026 : 24 priorités du groupe « sans aide ni appel programmé » (absentes des prévisions) sont
  classées dans le quadrant « priorité d'action » de la matrice types d'entreprises. Elles portent 50 des 141 liens
  « priorité d'action » du réseau publié, ce qui gonfle les comptes de cibles par type.
- Correction : une priorité sans aide actuelle ni appel programmé ne peut pas être « priorité d'action ». Elle sort
  du quadrant et reste visible à part, avec le libellé « hors prévision ».
- Test : un test qui échoue avant la correction (une priorité sans aide ni appel classée « priorité d'action ») puis
  passe.
- Comptes de cibles par type recalculés, publiés avec la note et la plateforme web (jeux `cibles` et `reseau`).
- Nouvelle entrée H-36 dans docs/HYPOTHESES.md.

**Agents.** Planification et relecture finale sur opus ; développement sur sonnet, effort moyen. Seul l'orchestrateur
fait les commits.

## 8. Précisions apportées par le plan (13/12/2026, choix de l'orchestrateur)

- Numérotation : H-37 étant prise par le lissage, l'asymétrie entre test et production entre dans H-36 (3). Les hypothèses
  J8 seront renumérotées H-38 et suivantes.
- `backtest.json` est réécrit dans tous les cas (règle, R, R-stab) : son empreinte change même si C est gardé, et la
  revalidation (`VALIDATED`) est prévue dans les deux cas.
- « Top 20 affiché » s'entend de tous les classements affichés (tableau de bord, page, note) : une priorité non classée
  en sort, avec un rang vide et une liste à part.
- « Non classée » : toute priorité financée dont κ_i < 0,5, quelle que soit sa position (H-36).
- Formule : log1p en M€ (/1e6), pour que κ = 1 donne exactement R = C ; κ_p = 1 par convention pour un programme sans
  aides sur douze mois (sans effet sur le résultat).
- Matrice (D4) : les médianes sont recalculées sans les priorités hors prévision ; l'accessibilité reste calculée sur
  toutes les lignes.
- R n'est jugé que contre C, modèle retenu par H-33.
- Le module lissage (H-37) est relancé après J7, pour que ses empreintes et la colonne « position selon C » suivent le
  modèle publié.

## 9. Amendement du 13/12/2026 (décision de l'utilisateur)

Ce paragraphe remplace la règle « si R échoue, une priorité financée dont κ_i < 0,5 est non classée » du § 4 et la
précision « non classée » du § 8 (ligne « Non classée : toute priorité financée dont κ_i < 0,5 », H-36). La règle
publiée dans `backtest.json` (`regle_adoption_R.si_echec`, `seuil_couverture_non_classee`), écrite avant le calcul de
R, n'est volontairement pas réécrite : elle reste le témoignage de la règle d'origine.

Constat chiffré (exécution réelle de la tâche 9, R non adopté, C gardé) : avec la règle « non classée si κ_i < 0,5 »,
les 72 priorités financées étaient toutes non classées (144 lignes sur deux horizons). La couverture de production,
au 13/12/2026 (date de l'exécution, `meta.json` : `couverture_annee_suivante.production`), est de 0,237 au global ;
seul Horizon Europe a des appels publiés pour l'an prochain (part 0,301) ; DIGITAL, EDF, EDIP et LIFE sont à 0.
Les cibles « priorité d'action » passaient de 141 à 29 (seules les « nouvelles priorités programmées » restaient
classées).

Raison : la fiabilité de C a été mesurée avec une couverture partielle de l'an suivant, et non complète. Valeurs lues
en lecture seule (part globale de l'année suivante déjà publiée à la date de l'information) :
- mesure 2026 (corrélation de rang de C : 0,932) : part 0,606 (`results/forecast/backtest.json`,
  `mesure_2026.couverture_annee_suivante.part`) ;
- plis de validation (cibles 2022 à 2025) : 0,759 ; 0,549 ; 0,915 ; 0,384 (`backtest.json`,
  `plis.<année>.couverture_annee_suivante.part`, repris dans `results/forecast/2026-12/meta.json`,
  `couverture_annee_suivante.plis[].part`) ;
- production au 13/12/2026 : 0,237 (`meta.json`, `couverture_annee_suivante.production.part`).
La couverture de production n'est donc pas équivalente à celle de la mesure 2026 : elle est plus faible que celle de
tous les plis testés (minimum 0,384, cible 2025). Le pli 2025 (0,384) montre une corrélation de rang de C plus basse
(0,434) : la fiabilité de C diminue quand la couverture est faible. Écarter toutes les priorités financées reste
toutefois plus sévère que de les classer en signalant la fragilité : l'utilisateur a choisi de classer avec remarque.

Nouvelle règle (modèle C ; le chemin R est inchangé) :

1. Plus aucune priorité n'est « non classée » : la colonne `non_classee` reste publiée (compatibilité des lecteurs) et
   vaut `False` partout ; le rang, la position et les classements sont ceux de C. La constante `NON_CLASSEE` n'est plus
   produite.
2. Une priorité financée dont κ_i < 0,5 (strict ; NaN ou valeur absente : jamais) garde sa position de C (y compris
   `NOT_PUBLISHED`, H-35, inchangé) et porte la remarque `REMARQUE_COUVERTURE_C` = « programmes financeurs : appels de
   l'an prochain en majorité non publiés » (libellé précisé le 14/12/2026). Une priorité dont la position est déjà
   `NOT_PUBLISHED` ne porte pas cette remarque (pas de double mention). Sous R, la remarque reste `MENTION_TENDANCE`.
3. Les colonnes « Couverture de l'an prochain des programmes financeurs » et « Remarque » restent affichées (page, tableau équivalent
   du graphe 5 du tableau de bord, export). Les sections et tuiles « Non classées » n'apparaissent que si une version
   en contient.
4. La note ne décrit plus la position « non classée » ; elle donne, en fait tracé `{court|moyen}_n_remarque_couverture`
   (source `forecast.parquet`), le nombre de priorités classées qui portent la remarque de couverture. Le contrôle
   lexical est inchangé.
5. Matrice (D4) : une priorité n'est plus « hors prévision » du seul fait de `non_classee` ; ne le sont que celles du
   groupe « sans aide ni appel programmé ».

### Décision du 14/12/2026 : « garder, mention renforcée »

La justification initiale de l'amendement, selon laquelle la couverture de production serait « équivalente » à celle de
la mesure 2026, était inexacte : production 0,237 contre 0,606 pour la mesure 2026 et 0,759 / 0,549 / 0,915 / 0,384
pour les plis (`meta.json`, `couverture_annee_suivante`, `sous_tous_les_plis` vrai). La couverture de production est
sous tous les cas testés, donc la fiabilité mesurée (corrélation de rang de C : 0,932 en 2026) ne s'applique pas
directement aux classements publiés.

Décision de l'utilisateur : garder le classement (toutes les priorités restent classées, avec la remarque de couverture
par priorité), avec une mention renforcée. La ligne, construite par `coverage.below_all_folds_line(cm)` (chiffres lus
de `meta.json`, aucun en dur, vide si `sous_tous_les_plis` est faux), dit : couverture de production, minimum des plis,
corrélation de rang de C à la mesure, et que les classements sont à lire comme fragiles. Elle figure : dans la section
de couverture (page, tableau de bord, export), juste au-dessus des tableaux classés de priorités (page ; tableau de bord,
en gras), en tête de la feuille « Prévisions priorités » de l'export (cellule A1, en-tête des colonnes en ligne 2 ; les
CSV restent sans cette ligne), et dans la note, en faits tracés (`cov_part`, `cov_min_plis`, `cov_pli_2026_c`), en
section de fiabilité et au début de la section des classements. La consigne au modèle de langue change (version de
prompt).

### Corrections du 14/12/2026 (relecture finale)

La colonne anciennement « Part de l'an prochain déjà publiée » affichait κ_i, la couverture des programmes financeurs
pondérée par les parts de la priorité, et non la part publiée de la priorité elle-même ; elle contredisait la position
de 17 lignes. Elle est renommée « Couverture de l'an prochain des programmes financeurs » (page, tableau de bord,
export) et la remarque de couverture devient « programmes financeurs : appels de l'an prochain en majorité non
publiés ». Aucun calcul ne change. La légende « Hors prévision » ne parle de priorités non classées que si une version
en contient.
