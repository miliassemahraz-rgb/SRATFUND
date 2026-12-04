"""Tableau de bord : streamlit run eustrat/app/main.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st  # noqa: E402

from eustrat.app import data, pages, pages_forecast, pages_q2, ui  # noqa: E402

st.set_page_config(page_title="eu-strat", page_icon=":material/account_balance:", layout="wide")
ui.inject_css()

nav = st.navigation([
    st.Page(pages.overview, title="Vue d'ensemble", icon=":material/home:", url_path="vue", default=True),
    st.Page(pages.priorities, title="Priorités", icon=":material/flag:", url_path="priorites"),
    st.Page(pages.calls_page, title="Appels", icon=":material/description:", url_path="appels"),
    st.Page(pages_q2.companies, title="Entreprises", icon=":material/apartment:", url_path="entreprises"),
    st.Page(pages_q2.questions, title="Questions", icon=":material/forum:", url_path="questions"),
    st.Page(pages_forecast.forecast, title="Prévisions et stratégie", icon=":material/trending_up:",
            url_path="previsions"),
    st.Page(pages.method, title="Méthode et sources", icon=":material/fact_check:", url_path="methode"),
])
with st.sidebar:
    f = data.freshness()
    st.caption(f"Données collectées le {f}" if f else "Collecte des données en cours")
    s = data.stamp(data.q2_dir())
    if s and s["kind"] != "validée":
        st.caption(f"Résultats {data._version()} publiés automatiquement le {s.get('date', '')}, "
                   "non revus par le commanditaire (mise à jour mensuelle). Version validée de référence : v1.")
nav.run()
