# Q1 : priorités de la Commission et appels, taxonomie v1 (à valider)

Exécution 20261203T192450Z-49ba34, modèle claude-haiku-5-5, prompt 39926d2bb692. Seuils : décliné ≥ 0.7, partiellement décliné ≥ 0.4.

Un score élevé indique qu'un appel reprend une priorité déclarée ; il n'établit pas que la priorité a causé l'appel. La validation est automatique : la fiabilité réelle n'est pas mesurée par un échantillon manuel (choix du commanditaire).

## Volumes et contrôles

- Appels analysés : 2356 ; sans texte, exclus : 41 ; requêtes en échec : 1.
- Couples priorité-appel évalués : 23549 ; décliné : 1438 ; partiellement décliné : 3899.
- Citations de l'appel vérifiées mot à mot : 100.0 % des couples « décliné » ou « partiellement décliné » (les couples « non décliné » n'ont pas de citation).
- Stabilité (répétition sur 118 appels, ordre des candidats permuté) : écart moyen de score 0.031, accord de catégorie 95.8 %.
- Cas évidents construits par l'outil : 20 sur 20 classés « décliné » (présélection correcte : 20 sur 20).

## Appels orphelins (aucune priorité déclinée ni partiellement déclinée)

| Programme | Appels 2024-2026 | Orphelins | Part | Témoin 2023 : part d'orphelins |
|---|---|---|---|---|
| DIGITAL | 122 | 7 | 5.7 % | 2.9 % |
| EDF | 91 | 1 | 1.1 % | 0.0 % |
| EDIP | 12 | 0 | 0.0 % | n.d. |
| EDIRPA | 3 | 0 | 0.0 % | n.d. |
| HORIZON | 1381 | 106 | 7.7 % | 9.0 % |
| LIFE | 94 | 12 | 12.8 % | 6.7 % |
| **Total** | 1703 | 126 | 7.4 % | 8.0 % |

Appels 2024-2026 exclus faute de texte sur leur fiche : DIGITAL 5 (budget 95,9 M€), HORIZON 13 (budget 1,13 Md€), INNOVFUND 19 (budget 9,80 Md€). Un programme dont tous les appels sont dans ce cas n'apparaît pas dans le tableau.

Requêtes en échec (appel non classé) : EDF-2025-DA-SENS-MB4DR-STEP (refus du modèle, politique d'usage).

Budget indicatif des appels orphelins 2024-2026 : 2,04 Md€ sur 55,54 Md€.

## Priorités et appels

Priorités couvertes (au moins un appel « décliné ») : 91 sur 117.

### Priorités avec le plus d'appels 2024-2026

| Priorité | Domaine | Déclinés | Partiels | Budget pondéré |
|---|---|---|---|---|
| P45 Espace européen de la recherche et excellence scientifique | Recherche et innovation | 113 | 257 | 14,83 Md€ |
| P16 Adaptation et résilience climatiques | Climat, environnement et océans | 64 | 140 | 1,26 Md€ |
| P52 Adoption de l'IA dans l'industrie, les PME et le secteur public | Transformation numérique | 46 | 142 | 1,49 Md€ |
| P26 Électrification et déploiement des énergies propres | Énergie | 51 | 114 | 804,3 M€ |
| P08 Économie circulaire et matières premières secondaires | Compétitivité, industrie et marché unique | 66 | 94 | 1,22 Md€ |
| P85 Préparation de la défense à l'horizon 2030 et Union européenne de la défense | Sécurité, défense et justice | 29 | 108 | 1,90 Md€ |
| P40 Recherche et innovation agroalimentaires (AgRI 2040 / Food 2040) | Agriculture, alimentation, pêche et bioéconomie | 13 | 128 | 636,5 M€ |
| P44 Bioéconomie et produits biosourcés | Agriculture, alimentation, pêche et bioéconomie | 75 | 77 | 732,6 M€ |
| P53 Infrastructures d'IA, de cloud et de données | Transformation numérique | 10 | 110 | 851,5 M€ |
| P109 Fonds européen pour la compétitivité | Économie, finances et budget de l'UE | 4 | 97 | 2,53 Md€ |
| P27 Réseaux énergétiques, stockage et infrastructures hydrogène/CO2 | Énergie | 30 | 99 | 1,15 Md€ |
| P55 Cybersécurité et cyberrésilience fondée sur l'IA | Transformation numérique | 31 | 84 | 1,03 Md€ |
| P04 Sécurité économique et résilience des chaînes d'approvisionnement | Compétitivité, industrie et marché unique | 33 | 77 | 1,13 Md€ |
| P48 Biotechnologie et biofabrication | Recherche et innovation | 17 | 96 | 1,11 Md€ |
| P57 Souveraineté numérique, logiciels libres et infrastructures publiques numériques interopérables | Transformation numérique | 16 | 92 | 656,2 M€ |
| P36 Systèmes alimentaires durables et sains | Agriculture, alimentation, pêche et bioéconomie | 31 | 90 | 539,5 M€ |
| P84 Base industrielle et technologique de défense européenne | Sécurité, défense et justice | 98 | 5 | 1,69 Md€ |
| P30 Carburants renouvelables et bas carbone pour les transports et biométhane | Transports et mobilité | 15 | 98 | 1,08 Md€ |
| P18 Biodiversité, protection du milieu marin et crédits nature | Climat, environnement et océans | 30 | 63 | 951,2 M€ |
| P46 Valorisation des connaissances et passage de l'innovation à l'investissement | Recherche et innovation | 28 | 54 | 2,16 Md€ |

Budget pondéré : le budget d'un appel est réparti entre ses priorités au prorata des scores (additif sur les priorités).

### Priorités déclarées sans aucun appel « décliné » (écart discours / financement)

- P37 Soutien ciblé de la PAC et gestion des risques agricoles (Agriculture, alimentation, pêche et bioéconomie) : 19 appels partiels, première mention 2023-10-17
- P39 Disponibilité et accessibilité des engrais (Agriculture, alimentation, pêche et bioéconomie) : 7 appels partiels, première mention 2025-02-19
- P41 Matériel de reproduction des végétaux et nouvelles techniques génomiques (Agriculture, alimentation, pêche et bioéconomie) : 4 appels partiels, première mention 2023-10-17
- P14 Protection contre les fuites de carbone et MACF (Climat, environnement et océans) : 2 appels partiels, première mention 2024-03-20
- P17 Gestion intégrée du risque d'incendies de forêt (Climat, environnement et océans) : 17 appels partiels, première mention 2023-10-17
- P01 Approfondissement et application du marché unique (Compétitivité, industrie et marché unique) : 0 appels partiels, première mention 2023-10-17
- P07 Industrie chimique compétitive et solutions contre les PFAS (Compétitivité, industrie et marché unique) : 13 appels partiels, première mention 2024-03-20
- P10 Protection des consommateurs et contrôle de la conformité des produits (Compétitivité, industrie et marché unique) : 6 appels partiels, première mention 2023-10-17
- P75 Pensions adéquates et culture financière (Emploi, droits sociaux, égalité et démocratie) : 0 appels partiels, première mention 2024-01-24
- P97 Retours effectifs et réintégration durable (Migration, asile et frontières) : 0 appels partiels, première mention 2024-02-21
- P98 Partenariats migratoires avec les pays tiers (Migration, asile et frontières) : 2 appels partiels, première mention 2023-10-17
- P116 Pacte pour la Méditerranée (Relations extérieures, élargissement et commerce) : 0 appels partiels, première mention 2024-03-12
- P117 Accords commerciaux et partenariats pour un commerce propre (Relations extérieures, élargissement et commerce) : 13 appels partiels, première mention 2023-10-17
- P100 Politique de cohésion et plans de partenariat nationaux et régionaux (Régions, cohésion et logement) : 23 appels partiels, première mention 2024-02-06
- P102 Régions frontalières orientales résilientes (Régions, cohésion et logement) : 5 appels partiels, première mention 2024-12-11
- P104 Cadre d'action pour un logement abordable (Régions, cohésion et logement) : 2 appels partiels, première mention 2024-07-18
- P90 Lutte contre la traite des êtres humains et le trafic de migrants (Sécurité, défense et justice) : 6 appels partiels, première mention 2023-10-17
- P94 Justice numérique et formation judiciaire (Sécurité, défense et justice) : 2 appels partiels, première mention 2024-02-21
- P58 Plateformes en ligne équitables et sûres (DSA, DMA, Digital Fairness Act) (Transformation numérique) : 5 appels partiels, première mention 2023-10-17
- P32 Rail à grande vitesse et connectivité transfrontalière (Transports et mobilité) : 17 appels partiels, première mention 2024-02-06
- P34 Droits des passagers et voyages accessibles (Transports et mobilité) : 5 appels partiels, première mention 2023-10-17
- P106 Union de l'épargne et de l'investissement et intégration des marchés des capitaux (Économie, finances et budget de l'UE) : 4 appels partiels, première mention 2023-10-17
- P107 Union bancaire, paiements et euro numérique (Économie, finances et budget de l'UE) : 0 appels partiels, première mention 2023-10-17
- P110 Finances publiques saines et gouvernance budgétaire (Économie, finances et budget de l'UE) : 0 appels partiels, première mention 2023-10-17
- P111 Réforme de la fiscalité et des douanes (Économie, finances et budget de l'UE) : 0 appels partiels, première mention 2023-10-17
- P112 Prochain budget à long terme de l'UE (CFP 2028-2034) (Économie, finances et budget de l'UE) : 2 appels partiels, première mention 2023-10-17

## Exemples (citations des deux côtés)

**P20 Observation et connaissance des océans** ↔ **HORIZON-NATURE-2027-04-01** (HORIZON, 2026-10-06), score 1.00, confiance 1.00

> Commission : « EU Ocean Observation Initiative and Operationalisation of the European DTO by 2030 » (The European Ocean Pact, 2025-06-05)
>
> Appel : « in full alignment with the OceanEye initiative »

**P50 Technologies quantiques** ↔ **HORIZON-JU-EUROHPC-2026-PQC-06-01** (HORIZON, 2026-06-02), score 1.00, confiance 1.00

> Commission : « further investing in building state-of-the-art quantum computing, communication and sensing infrastructures, quantum hardware and relevant enabling technologies » (Quantum Europe Strategy: Quantum Europe in a Changing World, 2025-07-02)
>
> Appel : « This action will establish a strategic European initiative to develop scalable, modular, and interoperable photonic quantum computing platforms. »

**P44 Bioéconomie et produits biosourcés** ↔ **HORIZON-JU-CBE-2026-IAFlag-03** (HORIZON, 2026-04-23), score 1.00, confiance 1.00

> Commission : « Adopt a new EU Bioeconomy Strategy to define a vision and directions for scaling up the manufacturing of sustainable biobased materials » (A European Chemicals Industry Action Plan, 2025-07-08)
>
> Appel : « Demonstrate (at TRL 8) the production of SSbD bio-based solution(s) as an alternative to conventional chemicals, ingredients and combinations thereof »

**P51 Secteur spatial européen compétitif et autonome** ↔ **HORIZON-CL4-2026-SPACE-03-86** (HORIZON, 2026-03-10), score 1.00, confiance 1.00

> Commission : « safeguarding autonomy through the development of sovereign, competitive, and independent satellite and launch capabilities » (A vision for the European Space Economy, 2025-06-25)
>
> Appel : « Developing or regaining capacity to operate independently in space by developing resilient space Equipment and related technologies supply chains »

**P53 Infrastructures d'IA, de cloud et de données** ↔ **HORIZON-JU-EUROHPC-2026-COAIF-03** (HORIZON, 2026-04-28), score 1.00, confiance 1.00

> Commission : « the initiative establishes ‘AI factories’ to boost Europe’s computing power and makes it accessible for start-ups, researchers and industry » (A Competitiveness Compass for the EU, 2025-01-29)
>
> Appel : « AIF Data Labs are operational components within the AIF+As that will provide AI developers with access to technical infrastructure, data management tools, and large datasets required for the development, testing, and validation of AI models. »

**P55 Cybersécurité et cyberrésilience fondée sur l'IA** ↔ **DIGITAL-ECCC-2027-DEPLOY-CYBER-11-CYBERAI** (DIGITAL, 2026-09-01), score 1.00, confiance 1.00

> Commission : « ENISA will update the European Cybersecurity Skills Framework » (Action Plan on Cybersecurity and Artificial Intelligence, 2026-07-07)
>
> Appel : « Novel cybersecurity tools based on AI that have been developed, tested and validated in relevant conditions and made available to Cyber Hubs, CSIRTs, NCSCs, NIS SPOCs and others. »

**P105 Nouveau Bauhaus européen** ↔ **HORIZON-JU-CBE-2023-2-S-01** (HORIZON, 2023-07-06), score 1.00, confiance 1.00

> Commission : « The New European Bauhaus Academy will accelerate up-skilling and re-skilling in the construction ecosystem » (Labour and skills shortages in the EU: an action plan, 2024-03-20)
>
> Appel : « The successful proposal will contribute to the objectives of the New European Bauhaus Academy to support the upskilling and re-skilling of three million workers in the construction sector »

**P52 Adoption de l'IA dans l'industrie, les PME et le secteur public** ↔ **HORIZON-CL4-2025-03-HUMAN-18** (HORIZON, 2025-06-10), score 1.00, confiance 1.00

> Commission : « The initiative will encourage the development of large open innovation ecosystems fostering collaboration between AI startup s and deployers of AI in industry and the public sector » (on boosting startups and innovation in trustworthy artificial intelligence, 2024-01-24)
>
> Appel : « It should also foster the uptake in all strategic application sectors, namely the ones addressed in the GenAI4EU initiative, including the 14 industrial ecosystems »

**P49 IA pour la science (RAISE)** ↔ **HORIZON-RAISE-2026-01-03** (HORIZON, 2026-05-28), score 1.00, confiance 1.00

> Commission : « To establish RAISE as an engine for AI scientific excellence in Europe, and to enable and support AI in science in Europe more generally » (A European Strategy for Artificial Intelligence in Science Paving the way for the Resource for AI Science in Europe (RAISE), 2025-10-08)
>
> Appel : « Successful RAISE Doctoral Networks and doctoral candidates will be associated with RAISE, the Resource for AI Science in Europe. »

**P56 Marché unique numérique : réseaux et identité numérique** ↔ **DIGITAL-2025-BESTUSE-TECH-09-WALLET** (DIGITAL, 2025-10-09), score 1.00, confiance 1.00

> Commission : « aim to create sovereign and interoperable digital identity systems » (on European Tech Sovereignty, accompanied by an EU Open Source Strategy, 2026-06-03)
>
> Appel : « The call focus on Supporting the development and certification of EU Digital Identity Wallets that includes support to the development, conformance testing of wallets »

**P06 Matériaux avancés pour le leadership industriel** ↔ **HORIZON-CL4-2025-05-MATERIALS-43-two-stage** (HORIZON, 2025-05-22), score 1.00, confiance 1.00

> Commission : « We will also adopt a plan on advanced materials for industrial leadership that, together with the Member States, aims to accelerate the development of safe, sustainable and circular advanced materials » (Commission work programme 2024 Delivering today and preparing for tomorrow, 2023-10-17)
>
> Appel : « Support the implementation of the Commission Communication on Advanced Materials for Industrial Leadership [1] . »

**P64 Prévention des maladies, santé cardiovasculaire et dépistage par l'IA** ↔ **DIGITAL-2026-AI-PILOTING-10-SCREENING** (DIGITAL, 2026-04-21), score 1.00, confiance 1.00

> Commission : « Establish a European network of AI-powered advanced screening centre to accelerate the introduction of innovative tools for prevention and diagnosis making in healthcare facilities » (Apply AI Strategy, 2025-10-08)
>
> Appel : « Medical centres in the consortium joined the European network of AI-powered advanced screening centres under the Apply AI Strategy. »

## Pour valider

Si ces résultats conviennent : valider J2 ; Q2 (priorités → entreprises) sera lancé ensuite. Les seuils restent réglables (`config/settings.yaml`, section verdicts).