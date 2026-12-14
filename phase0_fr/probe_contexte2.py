"""Contexte (suite) : série INSEE BDM lisible sans jeton ? ; Eurostat nrg_pc_205 (dimensions) ; Webstat jeu de données."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
r = _net.get("https://api.insee.fr/series/BDM/V1/data/SERIES_BDM/001565530?lastNObservations=6", timeout=40)
t = r.text; print(re.findall(r'TITLE_FR="([^"]+)"', t)[:1], re.findall(r'IDBANK="([^"]+)"', t)[:1], re.findall(r'LAST_UPDATE="([^"]+)"', t)[:1], re.findall(r'TIME_PERIOD="([^"]+)" OBS_VALUE="([^"]+)"', t))
r = _net.get("https://api.insee.fr/series/BDM/V1/data/SERIES_BDM/001565530?startPeriod=2022-01&endPeriod=2026-12", timeout=40)
print("2022-2026 :", len(re.findall(r"TIME_PERIOD", r.text)), "observations ; dernière :", re.findall(r'TIME_PERIOD="([^"]+)"', r.text)[-1:])
# défaillances : recherche du libellé dans le catalogue BDM
r = _net.get("https://api.insee.fr/series/BDM/V1/dataflow/FR1/all", timeout=40); print("dataflow:", r.status_code, [x for x in re.findall(r'<common:Name xml:lang="fr">([^<]+)', r.text) if re.search(r"fail|d.faill|climat", x, re.I)][:8])
# Eurostat nrg_pc_205
r = _net.get("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nrg_pc_205", params={"geo": "FR", "lastTimePeriod": 2, "format": "JSON"}, timeout=60)
j = r.json() if r.status_code == 200 else {}; print("nrg_pc_205:", r.status_code, j.get("id"), j.get("size"), list(j.get("dimension", {}).get("time", {}).get("category", {}).get("index", {}))[:4], j.get("updated"))
r = _net.get("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nrg_pc_205", params={"geo": "FR", "format": "JSON", "nrg_cons": "MWH20-499", "tax": "I_TAX", "currency": "EUR", "unit": "KWH", "product": "6000"}, timeout=60)
print("variante :", r.status_code, r.text[:200].replace("\n", " "))
r = _net.get("https://webstat.banque-france.fr/api/explore/v2.1/catalog/datasets/observations/records", params={"limit": 2, "where": 'series_key="MIR1.M.FR.B.A22.A.R.A.2240.EUR.N"'}, timeout=40); print("webstat observations:", r.status_code, r.text[:300])
