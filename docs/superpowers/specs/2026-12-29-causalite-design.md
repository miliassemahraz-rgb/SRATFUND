# Module causalité : effet d'une annonce phare de la Commission sur le budget des appels

Statut : proposée le 29/12/2026, approuvée le 29/12/2026 (« Approuver la spec »). Planification opus niveau moyen, développement Sonnet niveau moyen
(consigne de l'utilisateur).

## 1. Intention

Le site et la note disent « un score n'établit pas de lien de cause à effet ». Le commanditaire demande d'essayer
d'établir ces liens. Le but (lecture de Claude, non contredite) est d'anticiper pour les clients du cabinet : si
l'entrée d'une priorité dans un document phare de la Commission fait monter le budget de ses appels un ou deux ans
plus tard, cette entrée devient un signal d'avance utilisable dans les prévisions.

Le module estime cet effet avec une méthode causale sous hypothèses explicites, le teste, et ne l'utilise dans les
prévisions que s'il est démontré selon un seuil fixé à l'avance (§ 6). « Pas d'effet démontrable » est un résultat
légitime et doit être publié comme tel.

## 2. Décisions de l'utilisateur (29/12/2026)

- « Oui, lance la spécification du module causalité ».
- Mesure de l'argent : « Appels publiés (Recommandé) ».
- Définition de l'annonce : « Entrée document phare (Recommandé) ».
- Usage : « Signal pour les prévisions » : si l'effet est démontré, il entre comme variable dans le modèle de
  prévision ; la version validée doit alors être revalidée avant publication.
- Méthode : « Par vague (Recommandé) » (Callaway et Sant'Anna, contre les priorités pas encore entrées).
- Après relecture : « Minimum 5 témoins (Recommandé) », « Doit battre C (Recommandé) » (remplace la retenue
  directe du choix « Signal pour les prévisions »), « Ajouter les deux (Recommandé) » (programmes de travail 2020
  et 2021).

## 3. Buts, non-buts, anti-buts

Buts :
- un effet moyen par délai (année d'entrée, +1 an, +2 ans), avec intervalle et tests de validité ;
- une décision écrite « démontré / non démontré » selon § 6, traçable (identifiants de run, empreintes) ;
- si démontré : une variante de C qui intègre l'effet, mesurée sur le passé, retenue sous réserve de revalidation ;
- une note et un onglet du site qui expliquent le résultat en mots simples.

Non-buts :
- expliquer pourquoi la Commission choisit ses priorités ;
- un effet par priorité (trop peu de données) ; seuls les effets moyens par vague et par délai sont publiés ;
- les aides signées (trois ans seulement) ;
- les annonces de simples communications (toutes les priorités sont citées chaque année : pas d'« avant »).

Anti-buts (échec même si le code tourne) :
- présenter une corrélation comme une cause, ou un effet non démontré comme un signal ;
- réutiliser des données du futur dans le test sur le passé (fuite) ;
- choisir le seuil, les délais ou les contrôles après avoir vu les résultats ;
- écrire « hausse » ou « baisse » pour une priorité (hors noms de mesures) ; publier un total de montants prévus ;
  nommer une entreprise.

## 4. Données et constat

- **Résultat (budget).** y_it = log1p(B_it / 1e6), où B_it est le budget pondéré des appels « déclinés » ouverts
  l'année t et rattachés à la priorité i (`models.target(t)`, mêmes liens et pondération que C). Années 2021 à
  2026. 2027 est exclu (appels programmés partiellement connus : couverture 24 %). Les années sans appel valent 0.
- **Annonces.** Engagements rattachés aux priorités, corpus v1 et historique
  (`results/taxonomy/v1/commitments_assigned.parquet` et `.../historique/commitments_assigned.parquet`), lignes
  avec `priority_id` renseigné et sans `exclusion_reason`, dédoublonnées par `commitment_id`.
- **Compléter le corpus (étape préalable).** Les programmes de travail de la Commission 2020 (COM(2020) 37,
  29/01/2020) et 2021 (COM(2020) 690, 19/10/2020) manquent. Les télécharger depuis publications.europa.eu (source
  déjà utilisée, mêmes limites de débit), puis extraire et rattacher leurs engagements avec la même méthode, le même
  modèle et la même version de consigne que l'historique, dans l'historique figé (ajout traçable, sans modifier
  les lignes existantes). Les références CELEX exactes sont vérifiées à l'étape de données ; une référence
  introuvable est signalée, pas remplacée.
- **Document phare** = `doc_type` ∈ {`programme_de_travail`, `orientations_politiques`}.
- **Année d'entrée** E_i = année civile de la date du premier document phare qui cite la priorité i (un programme de
  travail de l'année N publié en octobre N−1 compte en N−1 : choix de Claude, la date du texte fait foi).
- Constat du 29/12/2026 sur 117 priorités, avant l'ajout des programmes 2020 et 2021 (les vagues seront
  recalculées après l'ajout) : entrée en 2019 : 51 ; 2021 : 30 ; 2022 : 9 ; 2023 : 10 ; 2024 : 10 ;
  2025 : 5 ; jamais : 2. Toute annonce confondue, les 117 priorités sont citées dès 2019 ou 2021, d'où le choix du
  document phare.

## 5. Méthode (Callaway et Sant'Anna, écrite en numpy/pandas, sans nouvelle dépendance)

- **Vagues traitées** g ∈ {2022, 2023, 2024, 2025} (effectif publié depuis les données, voir la note du 29/12/2026). Les vagues 2019, 2020 et 2021 n'ont pas d'année
  « avant » dans la série : elles ne sont ni traitées ni témoins.
- **Témoins** pour la vague g et l'année t : priorités jamais entrées et priorités pas encore entrées à t
  (E_j > max(t, g−1)).
- **Minimum de témoins** : une case ATT(g, t) avec moins de 5 priorités témoins est « non estimable » et n'entre
  dans aucune agrégation. Un délai sans case estimable est publié « non estimable ». Si l'effet moyen après n'a
  aucune case estimable, la décision est « effet non démontré (données insuffisantes) ».
- **Effet vague-année** ATT(g, t) = [moyenne des traités (y_t − y_{g−1})] − [moyenne des témoins (y_t − y_{g−1})],
  pour t de 2021 à 2026, t ≠ g−1. Non pondéré par le budget (chaque priorité compte pour un).
- **Agrégation par délai** e = t − g, moyenne des ATT(g, g+e) pondérée par le nombre de priorités de chaque vague.
  Délais publiés : e ∈ {−3, −2, −1 (avant), 0, 1, 2}. Effet moyen après : moyenne de e = 0, 1, 2 pondérée par les
  effectifs disponibles.
- **Intervalles** : rééchantillonnage des priorités avec remise (en gardant leur vague), 999 tirages, graine 20261229,
  intervalle à 95 % par percentiles.
- **Contrôle** : régression classique à effets fixes priorité et année avec indicatrices de délai, publiée à côté
  avec la mention « contrôle : peut être biaisé avec des entrées échelonnées ».

## 6. Seuil « effet démontré » (fixé avant tout calcul)

L'effet est **démontré** si les trois conditions tiennent :
1. **Tendances avant** : aucun intervalle à 95 % des délais e = −3, −2 n'exclut 0, et la moyenne des délais
   e ∈ {−3, −2} (le délai −1 vaut 0 par construction et n'entre pas dans cette moyenne ; choix de Claude) est inférieure en valeur absolue à la moitié de l'effet moyen après.
2. **Effet après** : l'intervalle à 95 % de l'effet moyen après exclut 0.
3. **Placebos** : 999 tirages où les années d'entrée des priorités traitées sont permutées au hasard entre
   priorités (vagues conservées en effectif, graine 20261229) ; part des tirages où |effet moyen après placebo| ≥
   |effet observé| inférieure à 5 %.

Sinon : « effet non démontré », avec la condition qui échoue. Aucun réglage après coup ; tout écart est une
hypothèse nouvelle à faire valider.

## 7. Signal pour les prévisions (seulement si démontré)

- **Variante C+causal** : pour une prévision de l'année T+1, ĝ_i = C_i + Δθ_e, avec e = (T+1) − E_i et
  Δθ_e = θ_e − θ_{e−1} (θ_{−1} = 0) : θ_e est un écart de niveau cumulé depuis g−1, C une croissance d'un an, donc
  seul l'incrément de l'année s'ajoute (choix de Claude). Δθ_e = 0 hors de e ∈ {0, 1, 2}, pour les vagues 2019,
  2020 et 2021 et pour les priorités jamais entrées. Unités : écart de log1p(budget/1e6), les mêmes que C. Risque connu de
  double compte (C contient déjà les appels programmés de T+1, par où l'effet peut passer) : c'est le test sur le
  passé qui tranche, et la note le dit.
- **Horizon** : la variante ne s'applique qu'à l'horizon 2027-2028 ; l'horizon 2028-2034 reste celui de C (choix de
  Claude).
- **Test sur le passé** : mêmes plis et mêmes mesures que J7 (corrélation de rang de la croissance, top 20 des
  hausses, tendance exacte). À chaque pli de cible Y, θ est réestimé sur les seules données disponibles avant Y
  (entrées datées < Y, budgets ≤ Y−1). Un pli où aucune vague n'a d'année avant et d'année après est marqué « non
  estimable » et la variante y vaut C.
- **Décision** (choix « Doit battre C ») : la règle est écrite sur disque avant tout calcul, comme `adoption_rule`
  de J7. La variante n'est retenue que si l'effet est démontré (§ 6) **et** qu'elle bat le modèle retenu en moyenne
  sur les plis estimables, sans recul de plus de 0,02 sur la corrélation de rang 2026. Alors elle devient
  `modele_retenu`, et `VALIDATED` est invalidé : rien n'est publié comme validé avant la revalidation du
  commanditaire. Sinon l'effet (démontré ou non) est publié comme résultat d'étude et le modèle retenu ne change
  pas. Si un autre modèle que C est retenu un jour, la variante s'applique à lui (modèle retenu + Δθ ; choix de
  Claude).
- Limite connue, écrite dans la note : pour 2027, seules les priorités entrées en 2025 (délai 2) ou 2026 (délai 1)
  reçoivent le signal ; aucune entrée nouvelle en 2026 au 29/12/2026, donc seules les priorités de la vague 2025 sont concernées (effectif publié depuis les données).

## 8. Sorties

- `results/forecast/<version>/causalite.json` : années d'entrée par priorité (avec doc_id, date, URL du premier
  document phare), ATT(g, t), effets par délai et intervalles, effet moyen après, tests § 6 et décision, contrôle
  effets fixes, placebos (distribution résumée), run_id, empreintes des entrées.
- `results/forecast/<version>/causalite_delais.csv` (délai, effet, bas, haut, priorités traitées).
- Si démontré : colonnes de la variante dans `forecast.parquet` et `backtest.json` mis à jour par le pipeline existant.
- CLI `forecast-causalite --version 2026-12`.
- Note de prévision : section « Effet des annonces phares » ; tableau de bord et export : une feuille ou un bloc
  « Causalité » ; site : un onglet « Causalité » (graphique effet par délai avec intervalles, phrase-constat,
  décision, limites).
- docs/HYPOTHESES.md : H-38 décrivant tout ce qui précède.

## 9. Mentions et règles

- Mention à côté de chaque résultat : « estimation causale sous hypothèses (tendances parallèles, pas d'autre
  changement simultané propre aux priorités entrées) ; fiabilité non vérifiée par des humains ».
- La mention existante « un score n'établit pas de lien de cause à effet » reste sur les scores de C. Si la variante
  est retenue, la phrase du site devient : « Le score de position n'établit pas de lien de cause à effet ; seul
  l'effet des annonces phares (onglet Causalité) est estimé de façon causale, sous hypothèses. »
- Traçabilité : chaque année d'entrée cite le document (doc_id, date, URL). Aucune donnée de personne physique.
- Termes de position H-35 ; jamais « hausse » ou « baisse » pour une priorité hors noms de mesures.

## 10. Approches considérées

1. **Par vague contre les pas encore entrées (retenue).** Robuste aux entrées échelonnées, donne le délai.
   Intervalles larges (peu de priorités traitées, 6 années).
2. **Régression classique à effets fixes.** Simple, mais biaisée avec des entrées échelonnées (comparaisons entre
   priorités déjà entrées) : gardée en contrôle seulement.
3. **Contrôle synthétique par priorité.** Trop peu d'années avant l'entrée (1 à 3) : écartée.

## 11. Laissé au constructeur

Découpage en fichiers (proposé : `eustrat/forecast/causalite.py`), forme exacte du JSON, libellés de l'onglet du
site, rendu du graphique, organisation des tests. Les valeurs fixées ici (délais, graine, 999 tirages, seuils,
définitions) ne se changent pas sans validation.

## Note de correction (29/12/2026, après l'ajout des programmes de travail 2020 et 2021)

Les effectifs « 34 priorités » écrits avant l'ajout (§ 4 : « les vagues seront recalculées après l'ajout ») ne valent
plus. Sur le corpus complété (lecture des années d'entrée seulement, aucun budget lu, aucune estimation) : 2019 : 51,
2020 : 40, 2021 : 6, 2022 : 4, 2023 : 5, 2024 : 7, 2025 : 3, jamais : 1, soit 19 priorités traitées (vagues 2022 à
2025). Les textes de la règle et des limites ne portent plus d'effectif codé en dur : l'effectif réel est publié depuis
les données (clé `vagues` de `causalite.json`). La vague 2020, née de l'ajout, n'a pas d'année « avant » : ni traitée
ni témoin, comme 2019 et 2021. Le seuil (§ 6), la méthode (§ 5) et la règle d'adoption (§ 7) sont inchangés.
Conséquence prévisible, sans changement de règle : une seule priorité jamais entrée, donc peu de cases atteignent
5 témoins ; un résultat « effet non démontré (données insuffisantes) » ou des délais « non estimables » sont possibles.
