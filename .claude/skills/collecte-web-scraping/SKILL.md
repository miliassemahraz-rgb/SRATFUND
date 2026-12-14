---
name: collecte-web-scraping
description: Acquisition respectueuse de données sur le web pour l'outil de collecte fr-strat (dépôt SRATFUND) — choisir entre API, fichier en masse et page HTML, sonder une nouvelle source, télécharger avec débit limité, extraire un tableau HTML, réagir à un 401/403/429/captcha/défi JavaScript sans le contourner. À utiliser dès qu'il faut récupérer des données d'un site ou d'une API pour fr-strat ou eu-strat (« scraper », « récupérer les lauréats de… », « ajouter une source », « télécharger le fichier de… », « la source X ne répond plus », « sonder »), même si le mot scraping n'est pas prononcé, et avant d'écrire tout code qui fait une requête réseau dans frstrat/.
---

# Collecte web respectueuse (fr-strat)

Cet outil alimente une plateforme de prévision des aides publiques. Ses données doivent pouvoir être
republiées sans risque juridique et être reproductibles d'une semaine à l'autre. Les règles ci-dessous
viennent de ce que la phase J0 a réellement rencontré (`frstrat/docs/SOURCES.md`) ; elles servent ces
deux buts, pas la seule prudence.

## 1. Choisir le canal, dans cet ordre

1. **Fichier publié en masse** (CSV, ZIP, Parquet) référencé sur data.gouv.fr ou un portail officiel :
   une requête, un instantané complet, une empreinte sha256 stable. C'est le cas d'ADEME, du Fonds Vert,
   du de minimis, de CORDIS.
2. **API ouverte documentée** (data.gouv, Opendatasoft, data-fair, INSEE BDM, Eurostat,
   Recherche d'entreprises). Voir le skill `open-data-fr` pour les points d'entrée.
3. **Page HTML statique**, seulement si aucun des deux précédents n'existe et que la page est publique,
   sans session ni script. Extraire avec `pandas.read_html` ou BeautifulSoup + lxml, sélecteurs ancrés
   sur des libellés stables (en-têtes de colonnes, `id`), jamais sur des positions.
4. **Rien d'autre.** Pas de navigateur automatisé, pas de rejeu de session, pas de formulaire avec jeton
   CSRF, pas d'API interne non documentée trouvée dans le JavaScript. Le TAM l'a montré : une application
   à session donne des résultats instables même quand on la fait marcher, et l'export n'est pas à nous.
   La bonne voie est une demande au service (export, jeton, convention) — rédiger le courriel pour
   l'utilisateur plutôt que de forcer.

## 2. Avant la première requête

- Lire les CGU / la licence du jeu. Licence Ouverte 2.0, ODbL ou réutilisation Commission : OK avec
  attribution. Licence absente (« notspecified ») : collecter, mais le noter dans `SOURCES.md` et dans le
  manifeste comme limite.
- Lire `robots.txt` du site HTML ciblé (`scripts/sonde.py` le fait). Un `Disallow` sur le chemin = on
  ne collecte pas ce chemin.
- Vérifier que l'hôte est dans la liste d'autorisation du proxy de l'environnement `sratfund-fr`. Une
  réponse « Host not in allowlist » / `[agent-proxy]` n'est pas un refus du site : demander l'ajout de
  l'hôte à l'utilisateur (outil `update_environment`), ne pas passer par un miroir non officiel.

## 3. Faire la requête

Toujours via `eustrat.http.fetch` / `fetch_json` (ou `frstrat.collecte.sources._common.download`, qui
l'enveloppe et journalise l'entrée) :

- 1 requête par seconde et par hôte (`config/fr/settings.yaml`, `http.min_interval_seconds`) ;
- User-Agent honnête `fr-strat-collecte/0.1 (open data reuse)` — ne jamais imiter un navigateur ;
- reprises exponentielles sur erreurs réseau et 429/5xx, en respectant `Retry-After` ;
- corps brut conservé (`save_to=`) dans `data/fr/raw/…` et `sha256` enregistré : on peut toujours
  rejouer `parse` hors ligne et prouver d'où vient un chiffre.

Ne pas augmenter le débit pour « gagner du temps » : Sirene à 1/s prend des heures, c'est pourquoi le
cache incrémental existe (`max_par_semaine`). Paginer une API : petites pages, arrêt sur page vide,
plafond de pages explicite.

## 4. Quand le site dit non

| Réponse | Sens | Conduite |
|---|---|---|
| 401, « JWT Token not found » | accès sur compte | s'arrêter ; proposer de demander un jeton (outil `request_credential`), jamais dans le chat |
| 403 « Just a moment », défi JavaScript, captcha | protection anti-robot | s'arrêter ; noter dans SOURCES.md ; chercher la même donnée sur data.gouv ou une API |
| 429 persistant | limite de débit | `eustrat.http` réessaie ; s'il échoue, la semaine est « partielle » et la version précédente est reprise |
| page de connexion, cookie de session obligatoire | application privée | s'arrêter |
| timeout / connexion réinitialisée | réseau | reprises ; sinon échec propre de la source |

`SourceError` remonte au collecteur ; `run.hebdo` marque la source en échec, reprend la dernière version
valide et ouvre une alerte. Ne pas avaler l'erreur dans le collecteur.

## 5. Minimiser ce qu'on garde

Ne télécharger et ne conserver que les colonnes utiles à la prévision et au ciblage. Aucune donnée de
personne physique (nom d'entrepreneur individuel, adresse) ne doit atteindre une table publiée : le
masquage fail-safe de `frstrat/collecte/masque.py` s'en charge, mais un collecteur ne doit pas créer de
colonne de nom. Voir le skill `collecte-pipeline-donnees`.

## 6. Détecter que la source a changé

`_common.raw_columns` lit l'en-tête brut avant tout traitement ; `controles.compare` alerte si les
colonnes changent ou si la source perd plus de 20 % de lignes. Pour une page HTML, vérifier en plus dans
`parse` que les libellés attendus sont présents et lever `SchemaError` sinon : mieux vaut une semaine
partielle qu'un tableau silencieusement décalé.

## 7. Sonder une nouvelle source

```bash
.venv/bin/python .claude/skills/collecte-web-scraping/scripts/sonde.py "<url>" [--html]
```

Le script lit `robots.txt`, fait une seule requête via `eustrat.http.fetch`, enregistre le brut dans
`data/fr/raw/sondes/`, affiche statut, type, taille, sha256, en-têtes de limite de débit et, pour un CSV,
les colonnes et les premières lignes ; pour du HTML (`--html`), les tableaux détectés. Garder une trace
de la sonde dans `phase0_fr/` si la source est retenue, puis documenter la ligne de `SOURCES.md`
(accès, format, années, clés, licence, délai de publication).

## Liste de contrôle

- [ ] canal le plus haut possible (fichier > API > HTML) ; rien de contourné
- [ ] licence et robots.txt lus, notés dans `SOURCES.md`
- [ ] requêtes via `eustrat.http` (débit, UA, reprises), brut + sha256 conservés
- [ ] erreurs d'accès remontées en `SourceError`, pas masquées
- [ ] colonnes minimales, pas de données de personnes physiques
- [ ] contrôle de format dans `parse` (colonnes / libellés attendus)
- [ ] fixture de test enregistrée depuis un vrai brut (voir `collecte-pipeline-donnees`)
