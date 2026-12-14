"""API Recherche d'entreprises : champs, jointure sur un échantillon de SIREN ADEME/CORDIS, débit autorisé."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd, time
df = pd.read_csv(_net.RAW / "ademe_aides.csv", dtype=str, low_memory=False)
df["siren"] = df["idBeneficiaire"].str[:9]
s = df[df["dateConvention"].str[:4] >= "2022"].dropna(subset=["siren"]).drop_duplicates("siren").sample(60, random_state=1)["siren"].tolist()
ok = 0; fields = None; codes = {}; t0 = time.time(); hdr = {}
for i, sr in enumerate(s):
    r = _net.get("https://recherche-entreprises.api.gouv.fr/search", params={"q": sr}, timeout=30)
    codes[r.status_code] = codes.get(r.status_code, 0) + 1
    if i == 0: hdr = {k: v for k, v in r.headers.items() if "rate" in k.lower() or "limit" in k.lower() or "retry" in k.lower()}
    if r.status_code != 200: print("statut", r.status_code, r.text[:150]); break
    res = [x for x in r.json().get("results", []) if x.get("siren") == sr]
    if res:
        ok += 1
        if fields is None: fields = res[0]; 
print("SIREN testés:", i + 1, "trouvés:", ok, "| statuts:", codes, "| durée s:", round(time.time() - t0), "| en-têtes débit:", hdr)
if fields:
    print("clés:", list(fields.keys()))
    print({k: fields.get(k) for k in ["siren", "nature_juridique", "activite_principale", "tranche_effectif_salarie", "categorie_entreprise", "date_creation", "etat_administratif", "annee_categorie_entreprise"]})
    print("siege:", {k: (fields.get("siege") or {}).get(k) for k in ["region", "departement", "code_postal", "commune", "siret"]})
