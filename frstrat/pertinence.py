"""Pertinence « entreprises » d'un dispositif : les clients du cabinet sont des entreprises, pas des communes.

Pour chaque dispositif, sur une fenêtre d'années, on mesure :
- `part_entreprises` = montant versé à des entreprises / montant dont le type de bénéficiaire est connu ;
- `couverture_type` = montant dont le type est connu / montant total ;
- `n_beneficiaires_connus` = bénéficiaires distincts à SIREN réel dont le type est connu (les lignes masquées ne sont pas
  comptables : elles restent dans les montants, jamais dans les effectifs, HF-05).

« Entreprise » (HF-72) = `beneficiaire_type` « entreprise », plus les entrepreneurs individuels identifiés par Sirene :
artisans et commerçants, clients légitimes du cabinet. Après masquage, SIREN et nature juridique ont disparu de la table :
l'entrepreneur individuel se reconnaît à `siren_statut` = `masque_personne_physique` ET un code NAF renseigné (le NAF ne
vient que du rapprochement au SIREN dans Sirene). Un particulier déclaré par la source (sans SIREN : « Private Persons »
du Financial Transparency System, aides aux ménages) n'a pas de NAF : il n'est pas une entreprise.

Contrat d'opérateur (HF-79) : un dispositif qui a servi moins de `min_beneficiaires` bénéficiaires distincts sur la fenêtre
est « hors cible » (une enveloppe versée à un ou deux opérateurs, pas un guichet ouvert aux entreprises). Bénéficiaires
distincts = SIREN vérifiés distincts + lignes masquées (SIREN = « masque ») ou sans identifiant, comptées une par une : borne
haute prudente, qui ne crée jamais un faux « opérateur ». `inclusions_forcees` garde la priorité.

Contrôle des bénéficiaires (HF-96, même seuil) : une part des montants ≥ seuil ne suffit plus quand les entreprises sont moins
de `seuil` des bénéficiaires identifiés (une entreprise isolée parmi des communes) ; réglage `controle_part_beneficiaires`.

Statut (HF-73) : « cible » (part ≥ seuil et couverture ≥ minimum), « hors cible » (part < seuil et couverture ≥ minimum),
« inconnue » (couverture < minimum ou non mesurable). Les inconnues restent classées avec un avertissement. Les listes
`exclusions` et `inclusions_forcees` de `config/fr/mcda.yaml` (section `pertinence`, HF-74) forcent le statut d'un dispositif ;
chaque entrée exige une justification. Module pur : aucune lecture de fichier hors `charger_reglages`. Aucune donnée individuelle.
"""
from __future__ import annotations

import math
import re
import unicodedata

import numpy as np
import pandas as pd

from frstrat import mcda

STATUTS = ("cible", "hors cible", "inconnue")
LIBELLES_TYPES = {"entreprise": "entreprise", "collectivite": "collectivité", "association": "association",
                  "public": "établissement public", "personne_physique": "particulier", "autre": "autre"}
COLONNES = ["dispositif_id", "part_entreprises", "couverture_type", "n_beneficiaires_connus", "montant_total",
            "montant_connu", "types_dominants", "n_beneficiaires_distincts", "part_beneficiaires_entreprises"]


# ---------------------------------------------------------------------------------------------------------------
# Réglages
def charger_reglages(chemin=None) -> dict:
    """Section `pertinence` de mcda.yaml (statut PROPOSÉ)."""
    return mcda.charger_config(chemin).get("pertinence", {})


def verifier_reglages(reg: dict) -> None:
    """Refuse une exclusion ou une inclusion forcée sans identifiant ni justification."""
    for cle in ("exclusions", "inclusions_forcees"):
        for e in reg.get(cle) or []:
            if not str(e.get("dispositif_id") or "").strip() or not str(e.get("justification") or "").strip():
                raise ValueError(f"pertinence.{cle} : chaque entrée exige `dispositif_id` et une `justification` non vide "
                                 f"(entrée reçue : {e!r}).")


# ---------------------------------------------------------------------------------------------------------------
# Mesure
def est_entreprise(aides: pd.DataFrame) -> pd.Series:
    """Vrai pour une entreprise ou un entrepreneur individuel identifié par Sirene (voir l'en-tête du module)."""
    bt = aides["beneficiaire_type"].astype("string")
    ent = (bt == "entreprise").fillna(False).astype(bool)
    if "siren_statut" in aides.columns and "naf" in aides.columns:
        ei = ((aides["siren_statut"].astype("string") == "masque_personne_physique") & aides["naf"].notna()
              & (bt == "personne_physique")).fillna(False).astype(bool)
        ent = ent | ei
    return ent


def _types_dominants(g: pd.DataFrame, montant_connu: float, n: int = 3) -> str:
    if montant_connu <= 0:
        return ""
    t = g.groupby("_type")["montant_eur"].sum().sort_values(ascending=False)
    t = t[t > 0].head(n)
    return ", ".join(f"{LIBELLES_TYPES.get(k, k)} {100 * v / montant_connu:.0f} %" for k, v in t.items())


def mesurer(aides: pd.DataFrame, annees) -> pd.DataFrame:
    """Une ligne par dispositif présent dans la fenêtre : colonnes de `COLONNES` (NA si non mesurable)."""
    a = aides[aides["annee"].isin(list(annees)) & aides["dispositif_id"].notna()].copy()
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0).clip(lower=0.0)
    bt = a["beneficiaire_type"].astype("string")
    a["_connu"] = bt.notna().to_numpy()
    a["_ent"] = est_entreprise(a).to_numpy()
    # un entrepreneur individuel est une entreprise : son type d'affichage l'est aussi
    a["_type"] = bt.mask(a["_ent"], "entreprise").astype(object)
    reel = a["siren"].notna() & (a["siren"].astype("string") != "masque") if "siren" in a.columns else pd.Series(False, index=a.index)
    sir = a["siren"].astype("string") if "siren" in a.columns else pd.Series(pd.NA, index=a.index, dtype="string")
    lignes = []
    for did, g in a.groupby("dispositif_id", sort=True):
        sg = sir.loc[g.index]
        sans_id = sg.isna() | (sg == "masque")          # masquée ou sans identifiant : une ligne = un bénéficiaire
        distincts = int(sg[~sans_id].nunique() + sans_id.sum())
        total = float(g["montant_eur"].sum())
        c = g[g["_connu"]]
        connu = float(c["montant_eur"].sum())
        ent = float(c.loc[c["_ent"], "montant_eur"].sum())
        # HF-96 : part des bénéficiaires (SIREN vérifiés distincts, lignes masquées de type connu une par une) qui sont des entreprises
        cle = sir.loc[c.index].where(~(sir.loc[c.index].isna() | (sir.loc[c.index] == "masque")), "ligne" + c.index.astype(str))
        nb_c = cle.nunique()
        part_b = float(c["_ent"].groupby(cle).max().sum()) / nb_c if nb_c else np.nan
        lignes.append({"dispositif_id": did,
                       "part_entreprises": ent / connu if connu > 0 else np.nan,
                       "couverture_type": connu / total if total > 0 else np.nan,
                       "n_beneficiaires_connus": int(c.loc[reel.loc[c.index], "siren"].nunique()),
                       "montant_total": total, "montant_connu": connu,
                       "types_dominants": _types_dominants(c, connu), "n_beneficiaires_distincts": distincts,
                       "part_beneficiaires_entreprises": part_b})
    return pd.DataFrame(lignes, columns=COLONNES)


# ---------------------------------------------------------------------------------------------------------------
# Statut
def _nan(x) -> bool:
    return x is None or x is pd.NA or (isinstance(x, float) and math.isnan(x))


def statuts(mesures: pd.DataFrame, reg: dict | None = None) -> pd.DataFrame:
    """Ajoute `statut` et `motif` (phrase factice sans donnée individuelle) aux mesures de `mesurer`."""
    reg = reg if reg is not None else charger_reglages()
    verifier_reglages(reg)
    seuil, couv_min = float(reg["seuil_part_entreprises"]), float(reg["couverture_min"])
    excl = {e["dispositif_id"]: e["justification"].strip() for e in reg.get("exclusions") or []}
    incl = {e["dispositif_id"]: e["justification"].strip() for e in reg.get("inclusions_forcees") or []}
    min_b = int(reg.get("min_beneficiaires") or 0)         # 0 ou absent : règle du contrat d'opérateur inactive
    ctrl_b = bool(reg.get("controle_part_beneficiaires"))  # HF-96 : même seuil, appliqué aussi au nombre de bénéficiaires
    out = mesures.copy()
    st, mo = [], []
    for _, x in out.iterrows():
        did, part, couv = x["dispositif_id"], x["part_entreprises"], x["couverture_type"]
        nb = x["n_beneficiaires_distincts"] if "n_beneficiaires_distincts" in x.index else None
        if did in incl:
            st.append("cible"), mo.append(f"inclus par réglage : {incl[did]}")
        elif did in excl:
            st.append("hors cible"), mo.append(f"exclu par réglage : {excl[did]}")
        elif min_b and not _nan(nb) and nb < min_b:
            st.append("hors cible")
            mo.append(f"contrat d'opérateur (moins de {min_b} bénéficiaires) : {int(nb)} bénéficiaire"
                      f"{'s' if nb > 1 else ''} distinct{'s' if nb > 1 else ''} sur la fenêtre")
        elif _nan(couv) or couv < couv_min:
            st.append("inconnue")
            mo.append("type de bénéficiaire connu pour " + ("aucun montant" if _nan(couv) else f"{100 * couv:.0f} % des montants")
                      + f" (minimum {100 * couv_min:.0f} %) : pertinence pour les entreprises non établie")
        elif ctrl_b and part >= seuil and not _nan(x.get("part_beneficiaires_entreprises")) and x["part_beneficiaires_entreprises"] < seuil:
            pb = x["part_beneficiaires_entreprises"]
            st.append("hors cible")
            mo.append(f"{100 * part:.0f} % des montants vont à des entreprises, mais elles ne sont que {100 * pb:.0f} % des bénéficiaires "
                      f"identifiés (seuil {100 * seuil:.0f} %) : une ou deux entreprises isolées dans un guichet de collectivités ou d'associations")
        elif part >= seuil:
            st.append("cible"), mo.append(f"{100 * part:.0f} % des montants vont à des entreprises (seuil {100 * seuil:.0f} %)")
        else:
            st.append("hors cible")
            mo.append(f"{100 * part:.0f} % des montants vont à des entreprises (seuil {100 * seuil:.0f} %)")
    out["statut"], out["motif"] = st, mo
    return out


# ---------------------------------------------------------------------------------------------------------------
# AAP du catalogue : mots-clés sur `beneficiaires_cibles`
def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# Règle (HF-76) : le champ est découpé en catégories (virgules hors parenthèses). Une catégorie est « non entreprise » si
# elle contient l'un de ces mots ; sinon « entreprise » si elle contient l'un des suivants ; sinon ambiguë. Un appel est
# « cible » si une catégorie au moins est une entreprise ; « hors cible » si toutes sont reconnues non entreprises ;
# « inconnue » si le champ est vide ou si une catégorie ambiguë subsiste sans catégorie entreprise.
MOTS_NON_ENTREPRISE = ("association", "collectivite", "commune", "particulier", "lyceen", "etudiant", "chercheur", "enseignant",
                       "etablissement d'enseignement", "etablissement de recherche", "laboratoire", "universite",
                       "etablissement public", "mairie", "citoyen", "menage", "fondation", "ong")
MOTS_ENTREPRISE = ("pme", "tpe", "eti", "entreprise", "start-up", "startup", "societe", "industriel", "artisan", "commerc",
                   "agricult", "professionnel", "grande entreprise", "grands groupes")


def _mot(texte: str, mots) -> bool:
    return any(re.search(rf"(?<![a-z]){re.escape(m)}", texte) for m in mots)


def _mot_entier(texte: str, mots) -> bool:
    return any(re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", texte) for m in mots)


def statut_beneficiaires_cibles(texte) -> tuple[str, str]:
    """(statut, motif) d'un appel du catalogue d'après `beneficiaires_cibles` (règle de mots-clés, voir ci-dessus)."""
    if _nan(texte) or not str(texte).strip():
        return "inconnue", "bénéficiaires visés non renseignés par la source"
    cats = [c.strip() for c in re.split(r",(?![^()]*\))", str(texte)) if c.strip()]
    ent = non = ambigu = 0
    for c in cats:
        n = _norm(c)
        if _mot_entier(n, MOTS_NON_ENTREPRISE) or _mot(n, ("collectivite", "association", "particulier", "etablissement d'enseignement", "etablissement de recherche")):
            non += 1
        elif _mot_entier(n, MOTS_ENTREPRISE) or _mot(n, ("commerc", "agricult", "entreprise", "professionnel", "societe", "industriel", "artisan")):
            ent += 1
        else:
            ambigu += 1
    if ent:
        return "cible", "bénéficiaires visés incluant des entreprises ou des professionnels"
    if non and not ambigu:
        return "hors cible", "bénéficiaires visés sans entreprise (collectivités, associations, particuliers, établissements)"
    return "inconnue", "bénéficiaires visés ambigus : ni entreprise ni exclusion claire"


def statuts_series(series: pd.DataFrame, beneficiaires: dict, disp: pd.DataFrame) -> pd.DataFrame:
    """Statut de chaque série d'appels : `series` (colonnes `serie`, `origine`, `dispositif_id`), `beneficiaires` (série →
    texte des bénéficiaires visés, appels du catalogue), `disp` (index `dispositif_id`, colonnes `statut`, `motif`).

    Catalogue : mots-clés sur `beneficiaires_cibles`. Déduite : statut du dispositif d'origine (inconnue si absent)."""
    lignes = []
    for _, s in series.iterrows():
        sid, did = s["serie"], s.get("dispositif_id")
        if s.get("origine") == "catalogue":
            st, mo = statut_beneficiaires_cibles(beneficiaires.get(sid))
        elif not _nan(did) and did in disp.index:
            st, mo = disp.loc[did, "statut"], "statut du dispositif d'origine : " + str(disp.loc[did, "motif"])
        else:
            st, mo = "inconnue", "dispositif d'origine absent de la mesure de pertinence"
        lignes.append({"serie": sid, "statut": st, "motif": mo})
    return pd.DataFrame(lignes, columns=["serie", "statut", "motif"])
