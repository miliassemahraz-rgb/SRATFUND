"""Liste dédoublonnée des enveloppes 2028-2034 (décision du 5/12/2026 : « Liste dédoublonnée, sans total »)."""
import pandas as pd

from eustrat.forecast.envelopes import dedup_envelopes, remark

DOCS = [
    {"celex": "COM", "type": "communication", "title": "A dynamic EU Budget for the priorities of the future"},
    {"celex": "GE", "type": "proposition_reglement", "title": "Proposal for a REGULATION establishing Global Europe"},
    {"celex": "NRP", "type": "proposition_reglement",
     "title": "Proposal for a REGULATION establishing the European Fund for economic, social and territorial "
              "cohesion, agriculture and rural, fisheries and maritime, prosperity and security"},
]


def env(*rows):
    return pd.DataFrame([{"doc_id": d, "unit_id": u, "instrument": i, "amount_eur": a,
                          "quote": q, "statut": s} for d, u, i, a, q, s in rows])


def test_duplicate_within_document_kept_once_first_occurrence():
    out = dedup_envelopes(env(
        ("GE", "GE#1", "Global Europe", 200.309e9, "allocate an indicative envelope of EUR 200 309 000 000", "chiffrée"),
        ("GE", "GE#9", "Global Europe Instrument", 200.309e9, "shall be EUR 200 309 000 000", "chiffrée")), DOCS)
    assert len(out) == 1
    assert out.iloc[0].unit_id == "GE#1" and out.iloc[0].autres_sources == "GE#9"


def test_proposal_preferred_over_communication_with_rounding():
    out = dedup_envelopes(env(
        ("COM", "COM#4", "Global Europe instrument", 200e9, "A reinforced EUR 200 billion Global Europe", "chiffrée"),
        ("GE", "GE#1", "Global Europe", 200.309e9, "envelope of EUR 200 309 000 000", "chiffrée")), DOCS)
    assert len(out) == 1
    assert out.iloc[0].doc_id == "GE" and out.iloc[0].amount_eur == 200.309e9
    assert out.iloc[0].autres_sources == "COM#4"


def test_communication_matches_headline_envelope_of_proposal():
    """« National and regional partnership plans » (865 Md€) est le fonds du titre de la proposition (865,076)."""
    out = dedup_envelopes(env(
        ("COM", "COM#1", "National and regional partnership plans", 865e9, "With an envelope of EUR 865 billion",
         "chiffrée"),
        ("NRP", "NRP#3", "Fund (European Fund for economic, social and territorial cohesion, agriculture and rural, "
                         "fisheries and maritime, prosperity and security)", 865.076e9,
         "shall be EUR 865 076 000 000", "chiffrée")), DOCS)
    assert list(out.unit_id) == ["NRP#3"] and out.iloc[0].autres_sources == "COM#1"


def test_different_instruments_same_amount_both_kept():
    out = dedup_envelopes(env(
        ("GE", "GE#2", "Humanitarian Aid", 25e9, "an indicative amount of EUR 25 000 000 000", "chiffrée"),
        ("GE", "GE#3", "Budgetary guarantee", 25e9, "a budgetary guarantee up to EUR 25 000 000 000", "chiffrée")),
        DOCS)
    assert list(out.instrument) == ["Humanitarian Aid", "Budgetary guarantee"]
    assert (out.autres_sources == "").all()


def test_close_but_different_amounts_not_merged():
    """200 Md€ vs 202 Md€ : 1 % d'écart, au-delà de l'arrondi admis (0,5 %)."""
    out = dedup_envelopes(env(
        ("COM", "COM#4", "Global Europe", 200e9, "EUR 200 billion", "chiffrée"),
        ("GE", "GE#1", "Global Europe", 202e9, "EUR 202 000 000 000", "chiffrée")), DOCS)
    assert len(out) == 2


def test_annual_ceiling_flagged():
    out = dedup_envelopes(env(
        ("GE", "GE#5", "Ukraine Reserve", 88.9e9, "shall not exceed EUR 88.9 billion for the period 2028 to 2034",
         "chiffrée"),
        ("GE", "GE#5", "Ukraine Reserve", 13.5e9,
         "The annual amount mobilised under the Ukraine Reserve in a given year shall not exceed EUR 13.5 billion",
         "chiffrée")), DOCS).set_index("amount_eur")
    assert out.loc[88.9e9, "nature"] == "enveloppe 2028-2034"
    assert out.loc[13.5e9, "nature"] == "plafond annuel"


def test_conditional_amount_flagged_before_annual():
    """La citation parle d'« annual amounts », mais le montant n'existe que si l'ETS est reporté."""
    out = dedup_envelopes(env(
        ("NRP", "NRP#7", "Social Climate Plans (if the emission trading system is postponed until 2028)", 54.6e9,
         "the maximum amount to be made available shall be EUR 54 600 000 000 and the annual amounts allocated",
         "chiffrée")), DOCS)
    assert out.iloc[0].nature == "montant conditionnel"


def test_unquoted_envelopes_excluded_and_no_total():
    out = dedup_envelopes(env(
        ("GE", "GE#1", "Global Europe", 200.309e9, "EUR 200 309 000 000", "chiffrée"),
        ("GE", "GE#8", "Horizon Europe", None, None, "non chiffrée")), DOCS)
    assert list(out.instrument) == ["Global Europe"]
    assert list(out.columns) == ["doc_id", "unit_id", "instrument", "amount_eur", "quote", "statut", "nature",
                                 "autres_sources"]
    assert not out.instrument.str.contains("total", case=False).any()


def test_multiannual_is_not_an_annual_ceiling():
    out = dedup_envelopes(env(
        ("NRP", "NRP#2", "Fund (European Fund for economic, social and territorial cohesion)", 865.076e9,
         "proposal for a multi-annual financial framework sets out an amount of EUR 865 076 000 000", "chiffrée")),
        DOCS)
    assert out.iloc[0].nature == "enveloppe 2028-2034"


def test_remark_flags_horizon_europe_included():
    assert remark("a total envelope of EUR 409 billion including Horizon Europe",
                  "European Competitiveness Fund").startswith("Horizon Europe compris")
    assert remark("EUR 175 billion", "Horizon Europe") == ""
    assert remark("EUR 200 billion", "Global Europe") == ""
