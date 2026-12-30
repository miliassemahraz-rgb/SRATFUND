---
name: collecte-pipeline-donnees
description: Pipeline de données de l'outil de collecte hebdomadaire fr-strat (frstrat/collecte dans le dépôt SRATFUND) — ajouter ou modifier une source, écrire un collecteur (parse pur + collect), normaliser au schéma, identifiants stables, déduplication, masquage des personnes physiques, contrôles qualité, versions hebdomadaires AAAA-Sss, manifeste, reprise en cas d'échec, journal des nouveautés, lecture par la plateforme (lecture.load), publication sur la branche donnees-fr. À utiliser pour tout travail sur frstrat/collecte, scripts/hebdo_fr.sh, la tâche planifiée du lundi, ou quand une collecte échoue, perd des lignes, change de colonnes, ou que la plateforme a besoin d'une nouvelle donnée (« ajoute la source X », « la collecte a planté », « il manque une table », « relance la semaine »).
---

# Pipeline de collecte fr-strat

Le pipeline transforme des sources publiques hétérogènes en tables stables que la plateforme de
prévision lit par une seule porte (`lecture.load`). Trois promesses le structurent : **reproductible**
(même semaine relancée = même version), **dégradable** (une source en échec n'arrête pas les autres),
**sûr** (aucune personne physique publiée). Chaque règle ci-dessous protège l'une d'elles.

Lire d'abord `frstrat/collecte/README.md` (vue d'ensemble) et `frstrat/schema.py` (colonnes et types).
Pour l'acquisition elle-même (canal, débit, refus d'accès), suivre le skill `collecte-web-scraping` ;
pour trouver un jeu ouvert et son point d'entrée, le skill `open-data-fr`.

## Flux

```
collect(run, raw_dir) ─► parse(raw) pur ─► schema.validate ─► run.hebdo :
  concat par table ─► dedup (aides) ─► sirene (cache incrémental) ─► masque (fail-safe)
  ─► controles.compare (colonnes, -20 % lignes) ─► data/fr/collecte/<AAAA-Sss>/*.parquet + manifest.json
  ─► LATEST ─► journal (nouvelles aides par aide_id) ─► scripts/hebdo_fr.sh : branche donnees-fr + journal commité
```

Tables : `aides`, `entreprises`, `contexte`, `budget` (colonnes dans `frstrat/schema.py`).

## Ajouter une source : contrat du module

Fichier `frstrat/collecte/sources/<nom>.py`, sur le modèle de `minimis.py` (CSV) ou `insee.py` (XML) :

- docstring en tête qui **écrit les règles de correspondance** : quelle colonne source donne `annee`,
  `montant_eur`, `montant_type`, `siren`, `dispositif_source`, `naf`… et ce qui est écarté. C'est la
  référence quand un chiffre surprend.
- `NAME = "<nom>"` (clé de `config/fr/settings.yaml` → `collecte.sources.<nom>`, avec `enabled` et `url`).
- `parse(raw: bytes, source_url, sha256) -> DataFrame` **pure** (pas de réseau, pas d'horloge, pas de
  disque) : c'est ce qui rend la semaine rejouable depuis le brut et testable par fixture.
- `collect(run, raw_dir)` : `c.download(...)` (journalise url, sha256, colonnes brutes), puis `parse`,
  puis `c.report_dropped`.
- l'enregistrer dans `run.default_collectors()`.

Helpers de `sources/_common.py` à réutiliser plutôt que réécrire :

| Helper | Pourquoi |
|---|---|
| `siren_from(v)` | SIREN 9 chiffres depuis SIREN, SIRET ou `123456789.0` ; sinon None |
| `identifier_lignes(df, source, parts)` | pose `aide_id` = hash de la clé métier `parts`, lignes de même clé départagées par leur contenu, jamais par leur rang (HF-112) ; **après concaténation de tous les fichiers** (sinon collisions entre fichiers, leçon TAM) |
| `keep_valid_amounts(df)` | écarte montant absent, négatif ou infini, et les compte |
| `finish(df, dropped)` | `schema.validate` + `attrs['dropped']` |
| `raw_columns(bytes)` | en-tête brut lu avant traitement, pour détecter un changement de format |

Si la source a un identifiant natif unique, l'utiliser (`minimis:<index>`) ; sinon `identifier_lignes` sur des
colonnes stables (jamais un numéro de ligne, jamais une colonne qui change à chaque export).

## Règles qui ne se négocient pas

1. **Confidentialité (fail-safe).** Le SIREN n'est gardé que si Sirene confirme explicitement une
   personne morale ; sinon `siren="masque"` et les champs libres (objet, dispositif_source) vidés,
   `siren_statut` ∈ `verifie | masque_personne_physique | masque_non_verifie`. Un collecteur ne crée
   jamais de colonne de nom de bénéficiaire. S'il sait qu'un bénéficiaire est une personne physique
   (forme juridique « entrepreneur individuel »…), il pose `beneficiaire_type = "personne_physique"`, que `masque.py` respecte.
2. **Échouer bruyamment, dégrader proprement.** Format inattendu → `SchemaError`/`SourceError` levée
   dans `parse`/`collect`. `run.hebdo` reprend alors la dernière version valide de la source
   (`reprise_de` dans le manifeste), marque la semaine « partielle » et ouvre une alerte. Ne jamais
   renvoyer un DataFrame vide « pour que ça passe ».
3. **Versions.** Version = semaine ISO `AAAA-Sss` (`run.version_of`). Une version publiée ne se modifie
   pas à la main ; on relance `python -m frstrat.collecte` pour la semaine.
4. **Contrôles.** `controles.compare` alerte sur changement de colonnes (empreinte `colonnes_sha`) et
   perte de plus de 20 % de lignes par rapport à la version précédente. Une baisse réelle (fin d'un
   dispositif) se constate puis se documente ; on ne relève pas le seuil pour faire taire l'alerte.
5. **Une seule porte de lecture.** La plateforme lit `lecture.load(table, version=None)` (et
   `lecture.sync()` si `data/` est vide). Aucun module de prévision ne lit `data/fr/raw` ni un Parquet
   par chemin.
6. **Données hors git de travail.** `data/` est ignoré ; les données vivent sur la branche orpheline
   `donnees-fr` (commit unique, `--force-with-lease`), le journal (`results/fr/collecte/journal/`) est
   commité sur la branche de travail.

## Tester (TDD)

1. Enregistrer un **vrai** brut réduit (quelques dizaines de lignes, cas limites compris : montant
   vide, SIRET à 14 chiffres, personne physique) dans `tests/fr/fixtures/<nom>.<ext>`. Pas de données
   personnelles réelles dans une fixture : remplacer noms et identifiants de personnes physiques.
2. Écrire d'abord les tests dans `tests/fr/test_collecte_sources.py` : colonnes au schéma, `aide_id`
   uniques et stables d'un appel à l'autre, montants et années attendus, lignes écartées comptées.
3. `.venv/bin/python -m pytest -q tests/fr` doit rester vert (aucun test réseau).
4. Essai réel : `.venv/bin/python -m frstrat.collecte --sources <nom>` puis
   `lecture.manifest()` (statut, lignes, alertes).

## Exploitation

- Hebdomadaire : `bash scripts/hebdo_fr.sh` (tâche planifiée du lundi, environnement `sratfund-fr`).
  `FR_SIRENE_MAX` borne les nouveaux SIREN interrogés (1 requête/s).
- Relancer une source : `python -m frstrat.collecte --sources ademe,minimis` (les autres sont reprises
  avec le statut `non_demandee`).
- Après une exécution, résumer pour l'utilisateur : statut de la semaine, sources en échec ou reprises,
  alertes, nombre de nouvelles aides et montant (journal `results/fr/collecte/journal/<version>.md`).

## Liste de contrôle d'une nouvelle source

- [ ] ligne ajoutée dans `frstrat/docs/SOURCES.md` (accès, licence, années, clés, délai)
- [ ] réglage dans `config/fr/settings.yaml`, module enregistré dans `default_collectors`
- [ ] docstring de correspondance, `parse` pur, ids stables après concaténation
- [ ] fixture réelle anonymisée + tests verts
- [ ] masquage vérifié (aucun SIREN non vérifié en clair dans la sortie)
- [ ] essai réel, manifeste sans alerte inattendue, README mis à jour
