# J6 — Tableau de bord des prévisions (design court)

Date : 5/12/2026. Statut : approuvé par l'utilisateur le 5/12/2026 (« Dans l'outil », liste de 7 graphes approuvée).

## Pourquoi
L'utilisateur veut voir les prévisions J6 « sous forme de plusieurs graphes, comme un tableau de bord », dans
l'outil (application Streamlit), et non comme une page figée : il suit chaque version mensuelle.

## Objectifs
Un onglet « Tableau de bord », premier onglet de la page « Prévisions et stratégie » ; le contenu actuel de la
page passe dans un second onglet « Détail », inchangé. Horizon 2027-2028, version publiée (results/CURRENT).
Sept éléments, dans cet ordre :
1. Chiffres clés : priorités financées en hausse, stables, en baisse (dont « appels de l'an prochain non
   publiés »), nouvelles priorités programmées. Des comptes de priorités, jamais une somme de montants.
2. Fiabilité : part de l'année suivante déjà connue par pli (cibles 2022 à 2026) et en production (24 %),
   avec la corrélation de rang de C par pli ; la barre de production est distinguée ; l'avertissement de
   couverture est affiché sous le graphe.
3. Modèle retenu face aux références naïves sur la mesure 2026 (3 mesures), avec la mention exploratoire.
4. Tendances par domaine : barres empilées hausse / stable / baisse / baisse sans appel publié.
5. Les 15 premières priorités financées : aides actuelles et aides prévues, priorité par priorité.
6. Par programme : aides des 12 derniers mois et appels connus pour l'année suivante.
7. Types d'entreprises à cibler : nombre de priorités en quadrant « priorité d'action » par segment de type
   (PME, non-PME, nouvel entrant, habitué, UE-13, UE-15 ; pays exclus de ce graphe).

## Contraintes
- Aucun total des montants prévus (H-34) ; aucun nom d'entreprise ; mention « un score n'établit pas de lien
  de cause à effet ; fiabilité non vérifiée par des humains » visible dans l'onglet.
- Si `tendances_affichees` est faux : les éléments 1, 4 et 5 ne montrent ni tendance ni montant prévu (comptes
  et aides actuelles seulement, avec le message existant) ; 2, 3, 6, 7 restent.
- Graphes Altair, palette de l'application (ui.t, modes clair et sombre) ; méthode du skill dataviz : une
  seule échelle par graphe, tendances en palette divergente avec milieu gris, palette validée par
  `validate_palette.js`, info-bulles, légende dès 2 séries, tableau équivalent disponible.
- Toutes les valeurs viennent des fichiers publiés (forecast.parquet, opportunities.parquet, meta.json) ;
  aucun chiffre écrit en dur.

## Laissé au constructeur
Nommage, structure du module, formes exactes (barres horizontales, haltères, etc.) dans le respect du skill.
