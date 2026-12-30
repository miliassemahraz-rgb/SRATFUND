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
- Listes des opérations cofinancées par les fonds européens publiées par les Régions sur leurs sites, sans licence
  indiquée : réutilisation des informations publiques (code des relations entre le public et l'administration, articles
  L321-1 et L322-1 : mention de la source et de la date de dernière mise à jour, sans altération ni dénaturation du sens).
  - Région Centre-Val de Loire (europeocentre-valdeloire.eu), liste des opérations FEDER-FSE+ 2021-2027, mise à jour du
    31/12/2023.
  - Région Occitanie (europe-en-occitanie.eu), liste des opérations programmées FEDER-FSE+ 2021-2027, mise à jour de
    septembre 2026 ; listes 2014-2020 (Pyrénées, Languedoc-Roussillon, Midi-Pyrénées et Garonne), mise à jour de
    juillet 2025.
  - Région Guyane (europe-guyane.fr), bénéficiaires FEDER et FSE+ 2021-2027, mise à jour d'octobre 2024.
  Les données sont extraites de ces listes et transformées (part de l'Union calculée pour l'Occitanie 2021-2027 : coût
  total multiplié par le taux de cofinancement ; fonds normalisé ; SIREN identifié quand il n'y a aucune ambiguïté) ;
  aucune de ces transformations n'engage les Régions.
- Autres producteurs : la liste complète des sources, avec leurs licences, figure dans `frstrat/docs/SOURCES.md`.

## Données personnelles

Aucune donnée sur une personne physique n'est publiée volontairement :

- un SIREN n'est conservé que s'il est vérifié comme celui d'une personne morale ;
- les noms des bénéficiaires ne sont pas conservés dans les données ; pour ne pas répéter les recherches, un cache local, jamais
  publié, garde le nom des seules personnes morales identifiées et, pour les recherches sans succès, une empreinte à clé sans
  nom, valable 90 jours (règle HF-111, approuvée le 30/12/2026) ;
- dans les textes libres, une civilité suivie d'un nom est remplacée par « [nom masqué] » (règle HF-108).

Un contrôle bloquant (`frstrat/collecte/garde_publication.py`) vérifie les SIREN avant chaque publication.
