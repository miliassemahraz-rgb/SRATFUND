# Design

Système visuel du tableau de bord eu-strat, relevé dans le code (eustrat/app/ui.py, .streamlit/config.toml) le
3 décembre 2026. Monde établi par la maquette validée ; à modifier ici et dans ces deux fichiers ensemble.

## Principe

La paire de preuves (citation de la Commission face à la citation de l'appel, verdict au milieu) est l'élément
central ; tout le reste est sobre. Un résultat absent ou provisoire s'affiche en bloc pointillé « en attente », avec
ce qui le débloquera.

## Couleurs (clair / sombre)

| Rôle | Clair | Sombre | Usage |
|---|---|---|---|
| paper | #F6F7F9 | #12161F | fond |
| surface | #FFFFFF | #1A202B | blocs de citation |
| ink | #1B2333 | #E6E9EF | texte |
| muted | #5A6275 | #9AA3B5 | texte secondaire, cases vides |
| rule | #D5D9E2 | #2C3445 | filets |
| journal | #1F3A93 | #8FA6E8 | accent unique : liens, sélection, côté Commission |
| linked | #2E7D5B | #6CC49A | verdict « décliné » (toujours écrit en toutes lettres) |
| partial | #9A6512 | #E0A84A | verdict « partiellement décliné » |
| orphan | #6B5F92 | #B2A6DA | appel orphelin |

Intensité : rampe séquentielle bleu Journal officiel à une teinte (RAMP_LIGHT / RAMP_DARK dans pages.py), étapes
propres au mode sombre ; texte inversé au-delà de 45 % du maximum.

## Typographie

Instrument Sans pour l'interface et les données (chiffres tabulaires) ; Source Serif 4 pour les titres, la phrase
d'ouverture et les citations. Séparateur de milliers : espace fine insécable.

## Composants

En-tête (titre et intro), phrase d'ouverture chiffrée, bloc « en attente », frise J0-J5, méta (paires libellé/valeur),
paire de preuves, tableau de lecture (.es-table), matrices Altair cliquables (cases arrondies 4 px, séparées de 2 px).
Rayon 4 px partout, aucune ombre, pas de cartes de chiffres clés.
