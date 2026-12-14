"""Taux de jointure SIREN -> Recherche d'entreprises sur un échantillon (30 par source : CORDIS PRC FR, Fonds Vert 2025, registre de minimis). 1 requête/s."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0]); sys.path.insert(0, __file__.rsplit("/", 2)[0])
import _net, zipfile, pandas as pd
from eustrat.sources.cordis import read_cordis_csv
z = zipfile.ZipFile(_net.RAW / "cordis_horizon.zip"); org, _ = read_cordis_csv(z.read("organization.csv").decode("utf-8"))
c = org[(org["country"] == "FR") & (org["activityType"] == "PRC")]["vatNumber"].dropna().astype(str).str[4:13]
c = c[c.str.fullmatch(r"\d{9}")]
fv = pd.read_csv(_net.RAW / "fondsvert_2025.csv", dtype=str, sep=None, engine="python")["siret_beneficiaire"].dropna().str[:9]
mm = pd.read_csv(_net.RAW / "6970b7d98239ebec02a4c6df.csv", dtype=str, sep=None, engine="python", encoding="utf-8-sig")["identifiant_beneficiaire"].dropna()
mm = mm[mm.str.fullmatch(r"\d{9}")]
for nom, s in [("CORDIS PRC FR (vat -> SIREN)", c), ("Fonds Vert 2025 (SIRET -> SIREN)", fv), ("Registre de minimis 2026", mm)]:
    ech = s.drop_duplicates().sample(30, random_state=2).tolist(); ok = 0; ent = 0; sec = {}
    for sr in ech:
        r = _net.get("https://recherche-entreprises.api.gouv.fr/search", params={"q": sr}, timeout=30)
        if r.status_code != 200: print(nom, "statut", r.status_code); break
        res = [x for x in r.json().get("results", []) if x.get("siren") == sr]
        if res:
            ok += 1; x = res[0]; ent += bool(x.get("categorie_entreprise")); sec[str(x.get("nature_juridique"))[:1]] = sec.get(str(x.get("nature_juridique"))[:1], 0) + 1
    print(f"{nom} : {ok}/30 SIREN trouvés ; catégorie d'entreprise renseignée {ent}/30 ; 1er chiffre nature juridique: {sec}")
