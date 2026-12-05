# J6 — Refonte du modèle de croissance (design court)

Date : 5/12/2026. Statut : approuvé par l’utilisateur le 5/12/2026.

## Pourquoi
Le test sur le passé de J6 (info au 31/12/2023, réglage 2025, mesure 2026) montre que le classement des
priorités par montant tient (rang 0,57) mais reflète surtout leur taille, et que la croissance prévue ne bat
pas le hasard (corrélation −0,18, tendance exacte 19 % contre 25 % au hasard). L'utilisateur n'a pas validé J6
et a choisi : « Références + validation glissante ».

## Objectifs
- Prévoir directement la croissance des aides par priorité, et la comparer à des prévisions naïves.
- Régler et choisir le modèle sur quatre années (2022 à 2025), pas une seule.
- Garder 2026 pour la seule mesure finale, avec une règle d'affichage fixée avant de la lire.

## Non-objectifs
- Pas de nouvelle source de données, pas de changement de la taxonomie ni de Q1/Q2.
- Pas de prévision par domaine (option non retenue).

## Anti-objectif
Afficher une tendance qui ne bat pas les références naïves.

## Approches considérées
1. **Références + validation glissante** (retenue par l'utilisateur).
2. Prévision par domaine (moins de bruit, perte du détail).
3. Les deux (plus long).

## Design
- **Plis glissants, un an d'avance.** Pour chaque année d'origine o, l'information est arrêtée au 31/12/o. La
  cible est la croissance des aides déclinées de o à o+1 : `log1p(y[o+1]/1e6) − log1p(y[o]/1e6)`. Elle est
  mesurée sur les priorités financées en o.
  - Réglage : o = 2021, 2022, 2023, 2024 (cibles 2022 à 2025).
  - Mesure finale : o = 2025, cible 2026.
  - Pourquoi un an d'avance : la prévision de production part du 31/12/2026 pour 2027.
- **Références naïves** :
  - (a) stabilité : croissance nulle, ce qui revient au hasard pour un classement ;
  - (b) prolongement : la croissance de o−1 à o continue ;
  - (c) retour vers la moyenne : l'opposé de la croissance de o−1 à o.
  - Elles sont calculées sur les mêmes plis.
- **Modèles** :
  - A : grille de poids des familles de signaux, réglée sur la croissance ;
  - B : régression Ridge sur la croissance, avec en plus la croissance passée (o−1 → o) comme variable, pour
    qu'elle puisse apprendre le retour vers la moyenne ;
  - A+B : moyenne des rangs.
  - Le choix se fait sur la moyenne des quatre plis de réglage : corrélation de rang de la croissance, puis
    précision du top 20 des hausses en cas d'égalité.
- **Règle d'affichage**, écrite dans `backtest.json` avant la lecture de 2026. Les étiquettes de tendance et
  les montants prévus ne s'affichent que si le modèle retenu bat, sur 2026, les trois références sur les trois
  mesures :
  - corrélation de rang de la croissance ;
  - précision du top 20 des hausses ;
  - tendance exacte, qui doit en outre dépasser 25 %.
- **Si la règle échoue** :
  - la page, la note et l'export masquent les tendances et les montants prévus, et le disent ;
  - restent visibles le classement par aides actuelles, les appels programmés en 2027, les enveloppes
    2028-2034, les segments et la matrice ;
  - l'axe « perspective » de la matrice devient alors « aides actuelles et programmées ».
- **Moyen terme 2028-2034** : il suit la même règle, puisque c'est le même modèle.
- **Traçabilité** :
  - nouvelle hypothèse H-32 (plis, références, règle) ;
  - les métriques de chaque pli et des références sont écrites dans `backtest.json` ;
  - l'encadré « Lire avant d'utiliser » montre le modèle face aux références.

## Laissé au constructeur
- La structure du code et le nommage.
- La forme du message quand les tendances sont masquées.
- Comment l'ancien `backtest.json` (asof 2023) est archivé, pour la traçabilité.
