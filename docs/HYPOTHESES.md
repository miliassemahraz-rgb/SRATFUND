# Registre des hypothèses

Statuts : **proposée** (en attente du commanditaire), **validée**, **rejetée**, **constatée** (fait vérifié en phase 0).

| ID | Hypothèse | Statut | Origine / justification |
|---|---|---|---|
| H-01 | Sources traitées en anglais ; interface et rapports en français. | validée (3/12/2026) | Cahier des charges § 2 [À VALIDER]. Toutes les sources testées existent en anglais. |
| H-02 | Les montants par entreprise viennent de CORDIS / F&T (contribution UE par participant) ; FTS sert au contrôle 2024-2025. | validée (3/12/2026) | FTS 2026 indisponible avant fin 2027 (SOURCES § 8, B1). |
| H-03 | « Entreprise » = participant de type d'activité `PRC` dans CORDIS / F&T, identifié par son PIC. | validée (3/12/2026) | Le champ FTS « Private Companies » inclut 35 à 44 % de non lucratifs (SOURCES § 4). |
| H-04 | « Toute l'UE » = entreprises établies dans l'un des 27 États membres (pays du participant). Royaume-Uni, pays associés et pays tiers exclus et comptés comme exclusions. | validée (3/12/2026) | Cahier des charges § 2. |
| H-05 | L'unité d'analyse est l'entité juridique (PIC). Pas de regroupement par groupe ou maison mère. | validée (3/12/2026) | Bases d'entreprises hors périmètre (cahier des charges § 2). |
| H-06 | Les appels ouverts en 2023 sont collectés et analysés comme groupe témoin, en plus de 2024-2026. | validée (3/12/2026) | 24 % des projets signés en 2024-2026 viennent d'appels 2022-2023 (SOURCES § 6). |
| H-07 | EDIP inclus via les topics `EDF-EDIP-*`. EDIRPA (`EDF-EDIRPA-*`) inclus aussi, comme instrument défense de la même famille. | validée (3/12/2026) | Les deux sont publiés sous le code programme EDF. |
| H-08 | Corpus politique limité aux textes de la Commission : orientations politiques 2024-2029, lettres de mission, discours sur l'état de l'Union, programmes de travail 2024 à 2027, communications d'orientation. Textes du Conseil et du Parlement exclus. | validée (3/12/2026) | Le périmètre porte sur les priorités de la Commission ; Conseil et Parlement bloquent la collecte (SOURCES § 1). |
| H-09 | La liste des documents du corpus est établie une fois, figée et versionnée (URL + empreinte SHA-256), puis complétée par la salle de presse pour les nouveaux discours. | validée (3/12/2026) | Pages d'index de la Commission inaccessibles en automatique. |
| H-10 | Les lignes FTS sans numéro de projet (marchés publics surtout) sont exclues et comptées avec leur motif. | validée (3/12/2026) | SOURCES § 2. |
| H-11 | Les étiquettes de la Commission (`policyPriorities`, `crossCuttingPriorities`, `destination`, `mission`) servent de contrôle de cohérence, jamais d'entrée du matching. | validée (3/12/2026) | Garder la taxonomie extraite des textes indépendante (cahier des charges § 2, « généralité »). |
| H-12 | Lettres de mission non intégrées : la Commission bloque l'accès programmé à ses pages d'index (HTTP 429), et contourner ce blocage (navigateur automatisé) enfreindrait les conditions d'usage. Elles seront ajoutées dès que leurs URL de PDF sont fournies (`config/corpus_fixed.yaml`). Leur contenu est en grande partie repris dans les orientations politiques et les programmes de travail. | proposée |
| H-13 | Règle d'inclusion des communications : toute communication COM 2024-2026 est incluse, sauf documents de routine exclus avec leur raison (rapports annuels ou périodiques, comptes, évaluations, procédures, budget annuel). Résultat : 151 incluses, 84 exclues (`config/corpus_candidates.csv`). Le programme de travail 2024 (daté d'octobre 2023) est ajouté explicitement. | proposée |
| H-14 | Reproductibilité LLM : les modèles utilisés n'acceptent pas de température réglable. La reproductibilité repose sur le cache des réponses (une même requête renvoie toujours la même réponse) ; la stabilité est mesurée par des répétitions avec une variante de requête. | proposée |
| H-15 | Modèles : Claude Haiku 5.5 pour l'extraction et les classifications de masse, Claude Opus 5.5 pour la construction de la taxonomie (faible volume). Découle du plafond de 100 € (D6). | proposée |
| H-16 | Embeddings : modèle local `intfloat/multilingual-e5-base` (gratuit, reproductible, multilingue). | proposée |
| C-01 | `project.csv` (CORDIS) contient des guillemets non échappés ; lecture par découpage `";"`. | constatée | `phase0/cordis_profile.py` : 0 rejet sur 24 419. |
| C-02 | Le numéro de projet FTS est retrouvable pour 97,7 à 100 % des subventions (champ dédié en 2025, début du libellé en 2024). | constatée | `phase0/fts_keys.py` et contrôle « Action Grant ». |
| C-03 | Appariement FTS → participant CORDIS : 92,7 % (2024), 98,4 % (2025) ; entreprises : 97,8 % et 99,1 %. | constatée | `phase0/fts_cordis_match.py`. |
| C-05 | Corpus collecté le 3/12/2026 : 155 documents (148 communications, 4 programmes de travail 2024-2027, 2 discours sur l'état de l'Union 2025 et 2026, orientations politiques), 9,5 millions de caractères, 24 413 unités. | constatée | `python -m eustrat corpus-collect`, `corpus-segment` |
| C-04 | « Private Companies » FTS non lucratives = PRC CORDIS dans 95 % des cas appariés. | constatée | idem. |
