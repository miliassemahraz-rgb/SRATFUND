"""Liste dédoublonnée des enveloppes 2028-2034 (décision utilisateur du 5/12/2026 : « Liste dédoublonnée, sans total »).

Une même enveloppe revient dans plusieurs passages : deux fois dans une proposition (exposé des motifs puis
article), et dans la communication d'ensemble en chiffre arrondi. On ne garde qu'une ligne par instrument et par
montant, avec la source qui fait foi ; les autres passages restent cités dans `autres_sources`.

Règles :
- seules les enveloppes « chiffrée » (citation vérifiée) sont gardées ;
- même montant : écart au plus égal à la moitié de la dernière unité significative du montant le plus arrondi
  (865 Md€ s'écrit au milliard près : 865,076 Md€ en est un arrondi), et au plus 0,5 % du plus grand des deux
  (200 Md€ ne vaut pas 202 Md€) ;
- même instrument : mêmes mots significatifs du nom (sans articles ni « instrument », « programme ») ; quand le nom
  hors parenthèses est générique (« Fund »), la parenthèse fait office de nom. Une ligne de la communication peut
  aussi rejoindre l'enveloppe phare d'une proposition, c'est-à-dire l'instrument nommé dans le titre de celle-ci
  (« National and regional partnership plans », 865 Md€ = le Fonds du titre de 52025PC0565, 865,076 Md€) ;
- même nature (une enveloppe sur la période ne fusionne pas avec un plafond annuel de même montant) ;
- source gardée : une proposition plutôt que la communication, puis l'ordre des documents de la configuration,
  puis la première occurrence dans le document.

Nature, lue dans la citation et le nom de l'instrument (le conditionnel l'emporte : le plafond de 54,6 Md€ des
Social Climate Plans n'existe que si le système d'échange de quotas est reporté, même si la citation parle
d'« annual amounts ») :
- « montant conditionnel » : if, conditional, postponed, subject to, provided that ;
- « plafond annuel » : annual (pas « multi-annual »), per year, each year, yearly, in a given year ;
- sinon « enveloppe 2028-2034 ».

Aucun total : ces montants se recoupent (le Fonds de 865 Md€ contient les plans, la communication donne 409 Md€
pour le Fonds pour la compétitivité Horizon Europe compris) ; les additionner compterait deux fois.
"""
import math
import re

import pandas as pd

NATURES = ("enveloppe 2028-2034", "plafond annuel", "montant conditionnel")
CONDITIONAL = re.compile(r"\b(if|conditional|postponed|subject to|provided that)\b", re.I)
ANNUAL = re.compile(r"(?<![\w-])(annual|per year|each year|yearly|in a given year)\b", re.I)  # pas « multi-annual »
STOP = {"the", "a", "an", "of", "for", "and", "to", "in", "on", "under", "within", "eu", "instrument", "programme"}
GENERIC = {"fund", "facility", "plan", "plans"}
MAX_REL = 0.005


def nature(quote: str | None, instrument: str | None) -> str:
    text = f"{quote or ''} {instrument or ''}"
    if CONDITIONAL.search(text):
        return "montant conditionnel"
    if ANNUAL.search(text):
        return "plafond annuel"
    return "enveloppe 2028-2034"


HE_INCLUDED = re.compile(r"including Horizon Europe", re.I)


def remark(quote: str | None, instrument: str | None) -> str:
    """Le Fonds pour la compétitivité (409 Md€) contient Horizon Europe : le signaler pour qu'on n'additionne pas."""
    if HE_INCLUDED.search(quote or "") and "horizon" not in (instrument or "").lower():
        return "Horizon Europe compris"
    return ""


def _words(s: str) -> frozenset:
    return frozenset(w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in STOP)


def core_name(instrument: str) -> frozenset:
    """Mots significatifs du nom ; la parenthèse sert de nom quand le reste est générique (« Fund (…) »)."""
    outside = _words(re.sub(r"\([^)]*\)", " ", instrument))
    if outside <= GENERIC:
        inside = _words(" ".join(re.findall(r"\(([^)]*)\)", instrument)))
        return inside - GENERIC or outside
    return outside


def _precision(x: float) -> float:
    """Unité de la dernière décimale significative (865e9 -> 1e9, 865.076e9 -> 1e6)."""
    digits = str(int(round(x)))
    return 10.0 ** (len(digits) - len(digits.rstrip("0")))


def same_amount(a: float, b: float) -> bool:
    tol = min(max(_precision(a), _precision(b)) / 2, MAX_REL * max(abs(a), abs(b)))
    return math.isclose(a, b) or abs(a - b) <= tol


def _headline(instrument: str, title: str | None) -> bool:
    """L'instrument est celui que la proposition établit (ses mots, au moins deux, figurent dans le titre)."""
    name = core_name(instrument)
    return bool(title) and len(name) >= 2 and name <= _words(title)


def dedup_envelopes(env: pd.DataFrame, docs: list[dict]) -> pd.DataFrame:
    cols = list(env.columns) + ["nature", "autres_sources"]
    d = env[(env.statut == "chiffrée") & env.amount_eur.notna()].copy()
    if d.empty:
        return pd.DataFrame(columns=cols)
    meta = {x["celex"]: (i, x.get("type"), x.get("title")) for i, x in enumerate(docs)}
    d["amount_eur"] = d.amount_eur.astype(float)
    d["nature"] = [nature(q, i) for q, i in zip(d.quote, d.instrument)]
    d["k_comm"] = d.doc_id.map(lambda x: meta.get(x, (0, None, None))[1] == "communication")
    d["k_doc"] = d.doc_id.map(lambda x: meta.get(x, (len(docs), None, None))[0])
    d["k_name"] = d.instrument.map(core_name)
    d["k_head"] = [not c and _headline(i, meta.get(x, (0, None, None))[2])
                  for c, i, x in zip(d.k_comm, d.instrument, d.doc_id)]
    d["k_row"] = range(len(d))
    d = d.sort_values(["k_comm", "k_doc", "k_row"], kind="stable")

    kept, others = [], {}
    for r in d.itertuples():
        for k in kept:
            same_name = r.k_name == k.k_name or (r.k_comm and not k.k_comm and k.k_head)
            if r.nature == k.nature and same_amount(r.amount_eur, k.amount_eur) and same_name:
                others[k.Index].append(r.unit_id)
                break
        else:
            kept.append(r)
            others[r.Index] = []
    out = d.loc[[k.Index for k in kept]].sort_values(["k_doc", "k_row"])
    out["autres_sources"] = [", ".join(others[i]) for i in out.index]
    return out[cols].reset_index(drop=True)
