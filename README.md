# Corrélation stratégie UE / appels à projets / entreprises financées

État : **phase 0 terminée, en attente de validation** (jalon J0). Aucun code de pipeline n'est écrit avant validation (cahier des charges, règle 5).

- `docs/SOURCES.md` : note de faisabilité des sources (livrable J0)
- `docs/HYPOTHESES.md` : registre des hypothèses et constats
- `docs/DECISIONS.md` : décisions à prendre, avec options et recommandations
- `phase0/` : scripts de vérification qui reproduisent les chiffres de la note
- `data/raw/` : téléchargements bruts (non versionnés)

Reproduire les mesures (Python 3.11+, pandas, openpyxl) :

```bash
python3 phase0/cordis_profile.py data/raw/cordis/he
python3 phase0/fts_profile.py data/raw/fts/2024_en.xlsx data/raw/fts/2025_en.xlsx
python3 phase0/fts_keys.py data/raw/fts/2024_en.xlsx data/raw/fts/2025_en.xlsx
python3 phase0/fts_cordis_match.py phase0 data/raw/cordis/he data/raw/fts/2024_en.xlsx data/raw/fts/2025_en.xlsx
python3 phase0/ft_probe.py data/raw/ft/sample_topic.json
```
