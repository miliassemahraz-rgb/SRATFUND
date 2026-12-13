# SDD ledger — plan: docs/superpowers/plans/2026-12-13-lissage-holt-segmentation.md
Spec: docs/superpowers/specs/2026-12-13-lissage-holt-segmentation-design.md (approuvée 13/12/2026). Branche j6. Départ 5525a3fb, suite 204 passed.
Ruling: implémenteurs sonnet effort moyen, relecteurs de tâche sonnet effort moyen, relecteur final opus effort moyen — consigne utilisateur — coût si faux : relecture moins profonde.
Ruling: les agents ne commitent pas ; l'orchestrateur commit après le rapport de l'implémenteur, puis le relecteur lit le paquet BASE..HEAD — consigne utilisateur « seul l'orchestrateur commit » — coût si faux : un commit de correction de plus par tâche.
Pre-flight: T1→T2/T3 (ses, holt, tune, panel) ; T3→T6 (table lissage) ; T4→T5 (features, kmeans, labels) ; T5→T6 (profils, meta) ; noms et signatures tirés des blocs Interfaces du plan, aucun conflit relevé.
Task 1: complete (commits 5525a3f..4b80032, review clean ; suite 209 passed)
Task 1: minor (deferred): ses/holt lèvent ValueError peu lisible si T<2/T<3 ; tune sur 0 ligne renvoie les premiers de grille sans signal.
Task 1: minor (deferred): test_tune_ignore_les_series_courtes ne teste que eligible, pas tune.
Task 2: complete (commits 4b80032..91fa584, review clean ; suite 211 passed)
Task 2: Ruling: n_base des lignes « moyenne » = moyenne arrondie des plis ; garde « aucune priorité évaluable » ajoutée — brief muet, valeur lisible, garde évite un calcul sur base vide — coût si faux : effectif moyen pris pour un effectif réel.
Task 2: minor (deferred): garde « aucune priorité évaluable » sans test ; colonne cible mixte (int + « moyenne »).
Task 3: complete (commits 91fa584..ef968a7, review clean ; suite 214 passed)
Task 3: minor (deferred): test_lissage_annees_a_zero n'active pas le plancher à 0 (aucun cas log négatif) ; ordre des colonnes et mention_2028 non testés.
Task 3: minor (deferred): position_C peut porter le suffixe « (appels de l'an prochain non publiés) » ou « non classée par C » — hors des quatre libellés stricts.
Task 4: Ruling: n_priorites gardée une seule fois (dans VARIABLES) — le brief la listait deux fois, une colonne en double casse F.n_priorites — coût si faux : aucun.
Task 4: fix round 1: silhouette par blocs (Important) + groupes vides distincts (Minor) — test_silhouette_sans_tenseur_3d, test_lloyd_centres_vides_distincts RED→GREEN ; re-relecture ✅
Task 4: complete (commits ef968a7..c0c29cd, review clean après 1 tour ; suite 220 passed)
Task 5: complete (commits c0c29cd..81b1b2f, review clean ; suite 223 passed)
Task 5: minor (deferred, à regarder en relecture finale): top 5 peut lister une priorité où le groupe n'a rien reçu (part 0) si son total global > 0.
Task 5: minor (deferred): groupes_fusionnes compté même si « autres » n'est pas publié ; suffixe « (groupe n) » et borne ref+0,10 non testés.
Task 6: fix round 1 (dans groupes.py, tâche 5): nommage selon seuils 0,75/0,25 + « montant reçu médian nul » — 3 tests RED→GREEN, test_nom_groupe_regles ajusté ; re-relecture ✅ ; sortie régénérée, empreinte f7e401040caddb83.
Task 6: complete (commits 81b1b2f..5b792ea, review clean après 1 tour ; suite 230 passed)
Task 6: minor (deferred): chemins absolus dans lissage_meta.json (empreintes) ; sorties écrites avant le contrôle final d'empreintes ; position_C reprend les libellés suffixés de C.
Final review (opus): prêt après corrections — 6 Important, 6 Minor.
Final: Ruling: Important 2 et 3 tranchés par l'utilisateur (« Position selon SES », « Prévision sans position ») — décision utilisateur — coût si faux : aucun.
Final: Ruling: Important 6 (onglet web spec § 6) fait par l'orchestrateur après la passe de corrections, pas par l'agent — la publication est une action de l'orchestrateur — coût si faux : onglet absent si la publication échoue.
Final: minor (deferred): CSV non arrondis (15 décimales) et méthodes de fiabilité en identifiants (stabilite, retour_moyenne).
Final: minor (deferred): en-tête « Priorités principales » trompeur (classement par part, remonte de petites priorités).
Final: minor (deferred): aides 2026 absentes de lissage.csv (base du score invisible) ; « Niveau lissé » = niveau Holt, à préciser.
Final: minor (deferred): lissage_fiabilite.csv sans les deux mentions.
Final: minor (deferred): tests de build non étanches (M.target non remplacé) ; 2020 codé en dur (lissage.py:126).
Final: minor (deferred): chemins absolus dans lissage_meta.json — à corriger avant de livrer le meta à un client.
Final: fixed F1 top 5 sur montants > 0 / « sans objet » — test_groupe_montant_nul_sans_priorites_principales RED→GREEN
Final: fixed F2 position selon SES — test_position_selon_ses_et_non_holt RED→GREEN
Final: fixed F3 non financée en 2026 hors quartiles — test_priorite_non_financee_2026_hors_quartiles RED→GREEN
Final: fixed F4 mention de comparaison — test_build_mention_comparaison RED→GREEN
Final: fixed F5 horizon 2027-2028 pour position_C — test_build_position_c_horizon_2027_2028 RED→GREEN
Final: re-relecture ciblée ✅ ; suite 235 passed (orchestrateur) ; empreinte backtest f7e401040caddb83 ; commits 5b792ea..d0cba53.
Final: minor (deferred): plan historique mentionne encore score_holt / position Holt ; meta priorites_prevues compte désormais 75 (prévisions) et non les seules classées.
