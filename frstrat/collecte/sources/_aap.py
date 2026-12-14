"""Utilitaires communs aux collecteurs d'appels à projets (table `aap`, sans réseau).

Règles partagées par les modules `aap_*` :
- `statut(ouverture, cloture, today)` : `a_venir` si l'ouverture est dans le futur ; `clos` si la clôture est passée ;
  `ouvert` si la clôture est à venir (ouverture passée ou inconnue) ; sinon NA (clôture inconnue : on ne devine pas).
- `famille(*textes)` : rattachement PAR MOTS-CLÉS aux familles de `config/fr/dispositifs.yaml`, seulement quand il
  est net (une famille a strictement plus de mots-clés trouvés que chacune des autres) ; sinon `autre`.
- `aap_id(source, *parts)` : `<source>:<parties jointes par « : »>`, jamais un numéro de ligne.
- Aucun nom ni coordonnée de personne : les collecteurs ne lisent pas les colonnes de contact ; `texte` retire le
  balisage HTML et les entités des titres.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import date

import pandas as pd

from frstrat.schema import AAP_COLUMNS, validate

# mots-clés (formes sans accent, minuscules) par famille ; la famille gagnante doit avoir plus de mots-clés trouvés
# que toute autre. Les expressions sont des fragments de mots (« energ » couvre énergie, énergétique).
MOTS_CLES: dict[str, tuple[str, ...]] = {
    "recherche": ("recherche", "scientifi", "laborato", "universit", "doctora", "chercheu", "equipement d'excellence",
                  "excellence", "sciences", "science "),
    "energie": ("energ", "climat", "renouvelable", "photovolta", "hydrogene", "methani", "biogaz", "chaleur",
                "eolien", "geothermie", "sobriete", "decarbon", "bas carbone", "bornes de recharge", "recharge"),
    "industrie_decarbonation": ("industri", "usine", "relocalis", "filiere", "manufactur", "economie circulaire",
                                "recyclage", "reemploi", "matieres premieres"),
    "numerique": ("numeriq", "digital", "intelligence artificielle", "cyber", "donnees", "logiciel", "5g", "quantique"),
    "emploi_formation": ("formation", "emploi", "apprentissage", "insertion", "competences", "alternance",
                         "orientation"),
    "export": ("export", "international", "a l'etranger", "prospection"),
    "innovation": ("innovation", "innovant", "start-up", "startup", "deeptech", "prototype", "demonstrateur",
                   "preamorcage", "transfert de technologie"),
    "territoires": ("territoir", "ruralit", "commune", "collectivit", "amenagement", "revitalisation", "centre-bourg",
                    "ville", "quartier", "friche", "mobilite", "habitat", "logement"),
}
_HTML = re.compile(r"<[^>]+>")


def sans_accents(t) -> str:
    return unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()


def texte(v) -> str | None:
    """Texte sans balisage HTML ni entités (`&#171;`, `&nbsp;`), espaces normalisés ; None si vide."""
    if v is None or pd.isna(v):
        return None
    t = " ".join(html.unescape(_HTML.sub(" ", str(v))).replace("\xa0", " ").split())
    return t or None


def famille(*textes) -> str:
    """Famille nette par mots-clés, sinon `autre`."""
    t = " ".join(sans_accents(x) for x in textes if x is not None and not pd.isna(x))
    score = {f: sum(t.count(m) for m in mots) for f, mots in MOTS_CLES.items()}
    ordre = sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))
    if ordre[0][1] > 0 and ordre[0][1] > ordre[1][1]:
        return ordre[0][0]
    return "autre"


def statut(ouverture, cloture, today: date, sans_cloture: str | None = None) -> str | None:
    """Statut à la date `today` ; `sans_cloture` : statut retenu quand l'ouverture est passée et la clôture inconnue
    (None : indéterminé, NA)."""
    o = None if ouverture is None or pd.isna(ouverture) else pd.Timestamp(ouverture).date()
    c = None if cloture is None or pd.isna(cloture) else pd.Timestamp(cloture).date()
    if o is not None and o > today:
        return "a_venir"
    if c is not None:
        return "clos" if c < today else "ouvert"
    if o is not None and o <= today:
        return sans_cloture
    return None


def aap_id(source: str, *parts) -> str:
    return source + ":" + ":".join(str(p) for p in parts)


def dates_paris(s: pd.Series) -> pd.Series:
    """Horodatages ISO avec fuseau (UTC) -> date locale Europe/Paris à minuit, sans fuseau (`2021-02-03T23:00:00Z`
    est le 4 février à Paris). Valeur illisible ou hors 2000-2100 : NaT."""
    d = pd.to_datetime(s, errors="coerce", utc=True)
    d = d.dt.tz_convert("Europe/Paris").dt.tz_localize(None).dt.normalize()
    return d.where(d.dt.year.between(2000, 2100)).astype("datetime64[ns]")


def vide(index, dtype: str = "object") -> pd.Series:
    return pd.Series(pd.NA, index=index, dtype=dtype)


def finish(df: pd.DataFrame, dropped: int = 0) -> pd.DataFrame:
    """Valide au schéma `aap` ; `attrs['dropped']` = lignes écartées (hors périmètre d'un appel)."""
    out = validate(df, AAP_COLUMNS, "aap").reset_index(drop=True)
    out.attrs["dropped"] = dropped
    return out


def report_dropped(run, name: str, df: pd.DataFrame) -> None:
    n = df.attrs.get("dropped", 0)
    run.count(f"{name}.lignes", len(df))
    if n:
        run.warn(f"{name} : {n} ligne(s) hors périmètre écartée(s) (voir la docstring du module).")
