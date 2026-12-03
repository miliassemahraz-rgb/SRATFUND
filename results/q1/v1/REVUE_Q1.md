# Q1 : priorités de la Commission et appels, taxonomie v1 (à valider)

Exécution 20261203T205922Z-92a716, modèle claude-haiku-5-5, prompt 39926d2bb692. Seuils : décliné ≥ 0.7, partiellement décliné ≥ 0.4.

Un score élevé indique qu'un appel reprend une priorité déclarée ; il n'établit pas que la priorité a causé l'appel. La validation est automatique : la fiabilité réelle n'est pas mesurée par un échantillon manuel (choix du commanditaire).

## Volumes et contrôles

- Appels analysés : 2375 ; sans texte, exclus : 22 ; requêtes en échec : 1.
- Couples priorité-appel évalués : 35569 ; décliné : 1628 ; partiellement décliné : 4817.
- Citations de l'appel vérifiées mot à mot : 100.0 % des couples « décliné » ou « partiellement décliné » (les couples « non décliné » n'ont pas de citation).
- Stabilité (répétition sur 119 appels, ordre des candidats permuté) : écart moyen de score 0.028, accord de catégorie 95.7 %.
- Cas évidents construits par l'outil : 20 sur 20 classés « décliné » (présélection correcte : 20 sur 20).

## Appels orphelins (aucune priorité déclinée ni partiellement déclinée)

| Programme | Appels 2024-2026 | Orphelins | Part | Témoin 2023 : part d'orphelins |
|---|---|---|---|---|
| DIGITAL | 122 | 5 | 4.1 % | 8.8 % |
| EDF | 90 | 1 | 1.1 % | 0.0 % |
| EDIP | 12 | 0 | 0.0 % | n.d. |
| EDIRPA | 3 | 0 | 0.0 % | n.d. |
| HORIZON | 1381 | 80 | 5.8 % | 6.1 % |
| INNOVFUND | 19 | 0 | 0.0 % | 0.0 % |
| LIFE | 94 | 8 | 8.5 % | 3.3 % |
| **Total** | 1721 | 94 | 5.5 % | 5.7 % |

Appels 2024-2026 exclus faute de texte sur leur fiche : DIGITAL 5 (budget 95,9 M€), HORIZON 13 (budget 1,13 Md€). Un programme dont tous les appels sont dans ce cas n'apparaît pas dans le tableau.

Requêtes en échec (appel non classé) : EDF-2025-DA-SENS-MB4DR-STEP (refus du modèle, politique d'usage).

Budget indicatif des appels orphelins 2024-2026 : 1,48 Md€ sur 55,54 Md€.

## Priorités et appels

Priorités couvertes (au moins un appel 2024-2026 « décliné ») : 88 sur 117. Les comptes par priorité portent sur 2024-2026 ; le témoin 2023 est en dernière colonne.

### Priorités avec le plus d'appels 2024-2026

| Priorité | Domaine | Déclinés | Partiels | Budget pondéré | Témoin 2023 : déclinés |
|---|---|---|---|---|---|
| P45 Espace européen de la recherche et excellence scientifique | Recherche et innovation | 82 | 258 | 11,37 Md€ | 29 |
| P52 Adoption de l'IA dans l'industrie, les PME et le secteur public | Transformation numérique | 44 | 130 | 1,26 Md€ | 6 |
| P16 Adaptation et résilience climatiques | Climat, environnement et océans | 50 | 117 | 997,3 M€ | 18 |
| P08 Économie circulaire et matières premières secondaires | Compétitivité, industrie et marché unique | 52 | 89 | 1,14 Md€ | 25 |
| P26 Électrification et déploiement des énergies propres | Énergie | 47 | 94 | 1,90 Md€ | 15 |
| P04 Sécurité économique et résilience des chaînes d'approvisionnement | Compétitivité, industrie et marché unique | 40 | 91 | 847,8 M€ | 7 |
| P109 Fonds européen pour la compétitivité | Économie, finances et budget de l'UE | 5 | 112 | 3,15 Md€ | 0 |
| P53 Infrastructures d'IA, de cloud et de données | Transformation numérique | 12 | 104 | 754,7 M€ | 2 |
| P40 Recherche et innovation agroalimentaires (AgRI 2040 / Food 2040) | Agriculture, alimentation, pêche et bioéconomie | 10 | 102 | 506,8 M€ | 7 |
| P57 Souveraineté numérique, logiciels libres et infrastructures publiques numériques interopérables | Transformation numérique | 14 | 95 | 640,7 M€ | 5 |
| P27 Réseaux énergétiques, stockage et infrastructures hydrogène/CO2 | Énergie | 20 | 88 | 1,13 Md€ | 13 |
| P85 Préparation de la défense à l'horizon 2030 et Union européenne de la défense | Sécurité, défense et justice | 19 | 85 | 1,15 Md€ | 12 |
| P44 Bioéconomie et produits biosourcés | Agriculture, alimentation, pêche et bioéconomie | 53 | 44 | 367,3 M€ | 25 |
| P55 Cybersécurité et cyberrésilience fondée sur l'IA | Transformation numérique | 31 | 65 | 840,5 M€ | 9 |
| P30 Carburants renouvelables et bas carbone pour les transports et biométhane | Transports et mobilité | 14 | 79 | 1,90 Md€ | 7 |
| P18 Biodiversité, protection du milieu marin et crédits nature | Climat, environnement et océans | 28 | 64 | 818,2 M€ | 12 |
| P46 Valorisation des connaissances et passage de l'innovation à l'investissement | Recherche et innovation | 31 | 58 | 2,56 Md€ | 6 |
| P48 Biotechnologie et biofabrication | Recherche et innovation | 19 | 68 | 762,8 M€ | 1 |
| P84 Base industrielle et technologique de défense européenne | Sécurité, défense et justice | 85 | 2 | 1,60 Md€ | 29 |
| P36 Systèmes alimentaires durables et sains | Agriculture, alimentation, pêche et bioéconomie | 17 | 69 | 326,9 M€ | 16 |

Budget pondéré : le budget d'un appel est réparti entre ses priorités au prorata des scores (additif sur les priorités).

### Priorités déclarées sans aucun appel « décliné » (écart discours / financement)

- P37 Soutien ciblé de la PAC et gestion des risques agricoles (Agriculture, alimentation, pêche et bioéconomie) : 20 appels partiels, première mention 2023-10-17
- P39 Disponibilité et accessibilité des engrais (Agriculture, alimentation, pêche et bioéconomie) : 4 appels partiels, première mention 2025-02-19
- P41 Matériel de reproduction des végétaux et nouvelles techniques génomiques (Agriculture, alimentation, pêche et bioéconomie) : 6 appels partiels, première mention 2023-10-17
- P14 Protection contre les fuites de carbone et MACF (Climat, environnement et océans) : 0 appels partiels, première mention 2024-03-20
- P17 Gestion intégrée du risque d'incendies de forêt (Climat, environnement et océans) : 15 appels partiels, première mention 2023-10-17
- P01 Approfondissement et application du marché unique (Compétitivité, industrie et marché unique) : 0 appels partiels, première mention 2023-10-17
- P10 Protection des consommateurs et contrôle de la conformité des produits (Compétitivité, industrie et marché unique) : 4 appels partiels, première mention 2023-10-17
- P75 Pensions adéquates et culture financière (Emploi, droits sociaux, égalité et démocratie) : 0 appels partiels, première mention 2024-01-24
- P80 Égalité des personnes LGBTIQ (Emploi, droits sociaux, égalité et démocratie) : 12 appels partiels, première mention 2024-03-20
- P97 Retours effectifs et réintégration durable (Migration, asile et frontières) : 0 appels partiels, première mention 2024-02-21
- P98 Partenariats migratoires avec les pays tiers (Migration, asile et frontières) : 2 appels partiels, première mention 2023-10-17
- P116 Pacte pour la Méditerranée (Relations extérieures, élargissement et commerce) : 0 appels partiels, première mention 2024-03-12
- P117 Accords commerciaux et partenariats pour un commerce propre (Relations extérieures, élargissement et commerce) : 6 appels partiels, première mention 2023-10-17
- P102 Régions frontalières orientales résilientes (Régions, cohésion et logement) : 6 appels partiels, première mention 2024-12-11
- P104 Cadre d'action pour un logement abordable (Régions, cohésion et logement) : 2 appels partiels, première mention 2024-07-18
- P90 Lutte contre la traite des êtres humains et le trafic de migrants (Sécurité, défense et justice) : 6 appels partiels, première mention 2023-10-17
- P91 Lutte contre le terrorisme et les contenus terroristes en ligne (Sécurité, défense et justice) : 7 appels partiels, première mention 2024-03-12
- P94 Justice numérique et formation judiciaire (Sécurité, défense et justice) : 1 appels partiels, première mention 2024-02-21
- P58 Plateformes en ligne équitables et sûres (DSA, DMA, Digital Fairness Act) (Transformation numérique) : 7 appels partiels, première mention 2023-10-17
- P32 Rail à grande vitesse et connectivité transfrontalière (Transports et mobilité) : 12 appels partiels, première mention 2024-02-06
- P34 Droits des passagers et voyages accessibles (Transports et mobilité) : 2 appels partiels, première mention 2023-10-17
- P106 Union de l'épargne et de l'investissement et intégration des marchés des capitaux (Économie, finances et budget de l'UE) : 5 appels partiels, première mention 2023-10-17
- P107 Union bancaire, paiements et euro numérique (Économie, finances et budget de l'UE) : 0 appels partiels, première mention 2023-10-17
- P110 Finances publiques saines et gouvernance budgétaire (Économie, finances et budget de l'UE) : 0 appels partiels, première mention 2023-10-17
- P111 Réforme de la fiscalité et des douanes (Économie, finances et budget de l'UE) : 0 appels partiels, première mention 2023-10-17
- P112 Prochain budget à long terme de l'UE (CFP 2028-2034) (Économie, finances et budget de l'UE) : 1 appels partiels, première mention 2023-10-17
- P68 Enseignement supérieur, diplôme européen et mobilité à des fins d'apprentissage (Éducation, compétences et culture) : 24 appels partiels, première mention 2023-10-17
- P23 Sécurité énergétique et fin des importations d'énergie russe (Énergie) : 9 appels partiels, première mention 2023-10-17
- P29 Fonds social pour le climat et transition énergétique juste (Énergie) : 23 appels partiels, première mention 2023-10-17

## Évolution par année d'ouverture des appels

Appels « décliné » par année, pour les 25 priorités les plus déclinées. La première mention est la date du plus ancien texte de la Commission rattaché à la priorité ; une priorité déclarée en 2025 et déclinée dès 2024 reprend un thème déjà présent dans les appels plutôt qu'elle ne l'a lancé.

| Priorité | Première mention | 2024 | 2025 | 2026 | Total |
|---|---|---|---|---|---|
| P84 Base industrielle et technologique de défense européenne | 2023-10-17 | 25 | 24 | 36 | 85 |
| P45 Espace européen de la recherche et excellence scientifique | 2024-01-24 | 17 | 39 | 26 | 82 |
| P44 Bioéconomie et produits biosourcés | 2023-10-17 | 19 | 15 | 19 | 53 |
| P08 Économie circulaire et matières premières secondaires | 2023-10-17 | 8 | 25 | 19 | 52 |
| P16 Adaptation et résilience climatiques | 2023-10-17 | 10 | 20 | 20 | 50 |
| P26 Électrification et déploiement des énergies propres | 2023-10-17 | 15 | 19 | 13 | 47 |
| P52 Adoption de l'IA dans l'industrie, les PME et le secteur public | 2024-01-24 | 3 | 23 | 18 | 44 |
| P04 Sécurité économique et résilience des chaînes d'approvisionnement | 2024-01-24 | 7 | 14 | 19 | 40 |
| P11 Décarbonation industrielle | 2023-10-17 | 8 | 20 | 8 | 36 |
| P50 Technologies quantiques | 2024-07-18 | 8 | 9 | 15 | 32 |
| P55 Cybersécurité et cyberrésilience fondée sur l'IA | 2023-10-17 | 10 | 13 | 8 | 31 |
| P46 Valorisation des connaissances et passage de l'innovation à l'investissement | 2024-01-24 | 6 | 12 | 13 | 31 |
| P51 Secteur spatial européen compétitif et autonome | 2023-10-17 | 4 | 18 | 8 | 30 |
| P06 Matériaux avancés pour le leadership industriel | 2023-10-17 | 2 | 13 | 13 | 28 |
| P18 Biodiversité, protection du milieu marin et crédits nature | 2023-10-17 | 6 | 12 | 10 | 28 |
| P105 Nouveau Bauhaus européen | 2024-03-12 | 5 | 9 | 8 | 22 |
| P15 Objectif climatique 2040 et gestion du carbone | 2023-10-17 | 9 | 11 | 2 | 22 |
| P05 Approvisionnement sûr en matières premières critiques | 2023-10-17 | 3 | 8 | 11 | 22 |
| P27 Réseaux énergétiques, stockage et infrastructures hydrogène/CO2 | 2023-10-17 | 2 | 14 | 4 | 20 |
| P79 Égalité entre les femmes et les hommes et fin des violences fondées sur le genre | 2023-10-17 | 3 | 10 | 7 | 20 |
| P48 Biotechnologie et biofabrication | 2023-10-17 | 1 | 11 | 7 | 19 |
| P85 Préparation de la défense à l'horizon 2030 et Union européenne de la défense | 2023-10-17 | 5 | 7 | 7 | 19 |
| P36 Systèmes alimentaires durables et sains | 2023-10-17 | 1 | 10 | 6 | 17 |
| P47 Startups, scale-ups et réglementation favorable à l'innovation | 2024-01-24 | 6 | 4 | 6 | 16 |
| P13 Fabrication de technologies net zéro | 2023-10-17 | 3 | 9 | 3 | 15 |

Priorités dont la première mention date de 2025 ou après, mais déjà déclinées par des appels ouverts en 2024 : 2 (P22, P86).

## Effet de l'élargissement de la présélection (k = 10 → 15)

| | k = 10 | k = 15 |
|---|---|---|
| Couples « décliné » | 1464 | 1628 |
| Couples « partiellement décliné » | 3947 | 4817 |
| Priorités couvertes | 89 | 88 |
| Appels orphelins 2024-2026 | 125 | 94 |

- Couples évalués dans les deux exécutions : 23713 ; même catégorie : 94.5 %.
- Couples nouveaux (candidats entre le rang 11 et 15) : 11857 ; dont « décliné » 133, « partiellement » 911.
- Appels qui cessent d'être orphelins : 52 ; appels qui le deviennent : 21.
- Priorités nouvellement couvertes : P07 Industrie chimique compétitive et solutions contre les PFAS, P100 Politique de cohésion et plans de partenariat nationaux et régionaux.
- Priorités qui ne le sont plus : P29 Fonds social pour le climat et transition énergétique juste, P80 Égalité des personnes LGBTIQ, P91 Lutte contre le terrorisme et les contenus terroristes en ligne.

## Exemples (citations des deux côtés)

**P06 Matériaux avancés pour le leadership industriel** ↔ **HORIZON-CL4-2027-01-MAT-PROD-22** (HORIZON, 2026-10-13), score 1.00, confiance 1.00

> Commission : « We will also adopt a plan on advanced materials for industrial leadership that, together with the Member States, aims to accelerate the development of safe, sustainable and circular advanced materials » (Commission work programme 2024 Delivering today and preparing for tomorrow, 2023-10-17)
>
> Appel : « Design, development and production with targets on performance, safety and sustainability of IAMs substituting or making a more efficient use of critical and strategic raw materials. »

**P52 Adoption de l'IA dans l'industrie, les PME et le secteur public** ↔ **HORIZON-CL4-2027-04-DIGITAL-EMERGING-04** (HORIZON, 2026-11-17), score 1.00, confiance 1.00

> Commission : « The initiative will encourage the development of large open innovation ecosystems fostering collaboration between AI startup s and deployers of AI in industry and the public sector » (on boosting startups and innovation in trustworthy artificial intelligence, 2024-01-24)
>
> Appel : « Increase adoption of AI technologies across the following three key application sectors: healthcare, advanced manufacturing (including AI-powered robotics) and in-vehicle autonomous driving. »

**P56 Marché unique numérique : réseaux et identité numérique** ↔ **DIGITAL-2024-BESTUSE-TECH-06-TRUST** (DIGITAL, 2024-05-14), score 1.00, confiance 1.00

> Commission : « aim to create sovereign and interoperable digital identity systems » (on European Tech Sovereignty, accompanied by an EU Open Source Strategy, 2026-06-03)
>
> Appel : « The action aims to support the implementation of the European Digital Identity and Trust Ecosystem »

**P55 Cybersécurité et cyberrésilience fondée sur l'IA** ↔ **DIGITAL-ECCC-2022-CYBER-B-03-SOC** (DIGITAL, 2023-05-25), score 1.00, confiance 1.00

> Commission : « in the upcoming revision of the Cybersecurity Act , the Commission will look more broadly at the security and resilience of ICT supply chains and infrastructure. » (on ProtectEU: a European Internal Security Strategy, 2025-04-01)
>
> Appel : « Strengthening SOCs by leveraging state of the art Artificial Intelligence (including Machine Learning techniques) and computing power to improve the detection of malicious activities »

**P50 Technologies quantiques** ↔ **HORIZON-JU-EUROHPC-2026-QEXP-14-01** (HORIZON, 2026-08-13), score 1.00, confiance 1.00

> Commission : « further investing in building state-of-the-art quantum computing, communication and sensing infrastructures, quantum hardware and relevant enabling technologies » (Quantum Europe Strategy: Quantum Europe in a Changing World, 2025-07-02)
>
> Appel : « Establishment or enhancement of experimental pilot production infrastructure for TRL 4–6 quantum hardware technologies, with strong R&D orientation. »

**P30 Carburants renouvelables et bas carbone pour les transports et biométhane** ↔ **HORIZON-CL5-2025-04-D5-16** (HORIZON, 2025-05-06), score 1.00, confiance 1.00

> Commission : « A Sustainable Transport Investment Plan will outline short-and medium-term measures to prioritise support to specific renewable and low-carbon fuels for aviation and waterborne transport » (The Clean Industrial Deal: A joint roadmap for competitiveness and decarbonisation, 2025-02-26)
>
> Appel : « will accelerate the deployment of renewable and low carbon fuels for waterborne transport. »

**P27 Réseaux énergétiques, stockage et infrastructures hydrogène/CO2** ↔ **HORIZON-JTI-CLEANH2-2023-02-01** (HORIZON, 2023-01-31), score 1.00, confiance 1.00

> Commission : « The aim is to ensure system integration and to promote flexibility and resilience in the EU energy system » (Towards an ambitious Industrial Carbon Management for the EU, 2024-02-06)
>
> Appel : « Large-scale hydrogen storage has the potential to enable the integration of intermittent renewable energy sources in the gas grid »

**P53 Infrastructures d'IA, de cloud et de données** ↔ **HORIZON-JU-EUROHPC-2025-AIFA-01** (HORIZON, 2025-05-22), score 1.00, confiance 1.00

> Commission : « the initiative establishes ‘AI factories’ to boost Europe’s computing power and makes it accessible for start-ups, researchers and industry » (A Competitiveness Compass for the EU, 2025-01-29)
>
> Appel : « The AI Factory Antennas will strengthen the network of EuroHPC AI Factories. »

**P44 Bioéconomie et produits biosourcés** ↔ **HORIZON-JU-CBE-2026-IAFlag-02** (HORIZON, 2026-04-23), score 1.00, confiance 1.00

> Commission : « Adopt a new EU Bioeconomy Strategy to define a vision and directions for scaling up the manufacturing of sustainable biobased materials » (A European Chemicals Industry Action Plan, 2025-07-08)
>
> Appel : « Demonstrate (at TRL 8) the efficient industrial production of SSbD bio-based solutions as alternatives to current fertilising and/or crop protection products. »

**P51 Secteur spatial européen compétitif et autonome** ↔ **HORIZON-CL4-2025-02-SPACE-31** (HORIZON, 2025-05-22), score 1.00, confiance 1.00

> Commission : « Accelerating research and innovation (R&I) is essential to driv e the development of new space technologies, services and applications » (A vision for the European Space Economy, 2025-06-25)
>
> Appel : « This will contribute to developing, deploying global, more flexible and reactive space-based services applications, to contribute to fostering the EU's space sector competitiveness »

**P59 Protection des mineurs en ligne** ↔ **DIGITAL-2026-BESTUSE-10-NETWORKSICs** (DIGITAL, 2026-04-21), score 1.00, confiance 1.00

> Commission : « expand the focus on tackling cyberbullying in the review of the DSA guidelines on the protection of minors » (Action plan against cyberbullying "Safer online, stronger together", 2026-02-10)
>
> Appel : « The objective of the topic is to contribute to protection and empowerment of children online, a key EU priority »

**P79 Égalité entre les femmes et les hommes et fin des violences fondées sur le genre** ↔ **HORIZON-CL2-2025-01-TRANSFO-01** (HORIZON, 2025-05-15), score 1.00, confiance 1.00

> Commission : « The upcoming Gender Equality Strategy post-2025 will present concrete policy measures to be taken to address these challenges. » (A Roadmap for Women's Rights, 2025-03-07)
>
> Appel : « Support employers, policymakers, practitioners, and civil society organisations in their work on the prevention, protection, prosecution, and provision of services in addressing GBV »

## Pour valider

Si ces résultats conviennent : valider J2 ; Q2 (priorités → entreprises) sera lancé ensuite. Les seuils restent réglables (`config/settings.yaml`, section verdicts).