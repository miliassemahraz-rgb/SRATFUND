"""Contexte : Eurostat (5 jeux, geo=FR), INSEE BDM, Banque de France Webstat. Dernière période disponible par série."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, json
E = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
tests = {"nama_10_gdp": {"geo": "FR", "na_item": "B1GQ", "unit": "CLV10_MEUR"}, "sts_inpr_a": {"geo": "FR", "nace_r2": "B-D", "unit": "I21", "s_adj": "CA"},
         "nrg_pc_205": {"geo": "FR", "consom": "MWH2000-19999", "tax": "I_TAX", "currency": "EUR", "unit": "KWH"}, "irt_lt_mcby_a": {"geo": "FR"}, "rd_e_gerdtot": {"geo": "FR", "sectperf": "TOTAL", "unit": "PC_GDP"}}
for code, p in tests.items():
    r = _net.get(E + code, params={**p, "format": "JSON", "lang": "EN"}, timeout=60)
    if r.status_code != 200: print(code, r.status_code, r.text[:150]); continue
    j = r.json(); tm = j["dimension"]["time"]["category"]["index"]; vals = j["value"]
    last = max(int(i) for i in vals) if vals else None
    inv = {v: k for k, v in tm.items()}
    print(code, "| périodes:", min(tm), "->", max(tm), "| dernière valeur non nulle:", inv.get(last), "| MAJ:", j.get("updated"))
print("\n--- INSEE (api.insee.fr exige un jeton ; www.insee.fr BDM en accès libre ?)")
for u in ["https://www.insee.fr/fr/statistiques/serie/001565530", "https://www.insee.fr/fr/statistiques/serie/telecharger/csv/001565530?lastNObservations=12",
          "https://api.insee.fr/series/BDM/V1/data/SERIES_BDM/001565530?lastNObservations=6", "https://api.insee.fr/melodi/catalog/all"]:
    try:
        r = _net.get(u, timeout=40); print(r.status_code, r.headers.get("content-type"), len(r.content), u, "|", r.text[:160].replace("\n", " "))
    except Exception as e: print("ERR", u, e)
print("\n--- Banque de France Webstat")
for u in ["https://webstat.banque-france.fr/api/explore/v2.1/catalog/datasets?limit=3", "https://webstat.banque-france.fr/fr/"]:
    try:
        r = _net.get(u, timeout=40); print(r.status_code, r.headers.get("content-type"), len(r.content), u, "|", r.text[:200].replace("\n", " "))
    except Exception as e: print("ERR", u, e)
