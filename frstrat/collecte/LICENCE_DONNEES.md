# Licence des données publiées (branche `donnees-fr`)

Cette branche contient la base de données des aides publiques collectées par fr-strat. Elle est construite à partir
de jeux de données ouverts, listés avec leur producteur et leur licence dans `frstrat/docs/SOURCES.md`, sur la branche
de travail `claude/fr-strat`.

## Licence de la base dérivée

Depuis la version 2026-S53, la base contient des lignes issues du jeu « Europe - Opérations en Pays de la Loire |
FEDER - FSE » (Région des Pays de la Loire), diffusé sous licence ODbL 1.0
(Open Database License, https://opendatacommons.org/licenses/odbl/1-0/).

La base dérivée publiée ici est donc diffusée **sous licence ODbL 1.0**, dans son ensemble. Toute réutilisation doit :

- citer les producteurs des données (voir « Attribution » ci-dessous) ;
- diffuser sous la même licence ODbL toute base de données dérivée qui est rendue publique ;
- laisser la base accessible si elle est modifiée et redistribuée.

Les jeux sous Licence Ouverte 2.0 (Etalab) sont compatibles avec l'ODbL. Ils restent réutilisables séparément, sous
Licence Ouverte, depuis leur source d'origine.

## Attribution

- Région des Pays de la Loire, ODbL : « Europe - Opérations en Pays de la Loire | FEDER - FSE ».
- Autres producteurs : la liste complète des sources, avec leurs licences, figure dans `frstrat/docs/SOURCES.md`.

## Données personnelles

Aucune donnée sur une personne physique n'est publiée volontairement :

- un SIREN n'est conservé que s'il est vérifié comme celui d'une personne morale ;
- les noms des bénéficiaires ne sont pas conservés ;
- dans les textes libres, une civilité suivie d'un nom est remplacée par « [nom masqué] » (règle HF-108).

Un contrôle bloquant (`frstrat/collecte/garde_publication.py`) vérifie les SIREN avant chaque publication.
