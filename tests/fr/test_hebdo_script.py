"""scripts/hebdo_fr.sh : quelle partie de la stratégie est recalculée selon les options de collecte (sans réseau)."""
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "hebdo_fr.sh"


def plan(*args: str) -> str:
    """Le script est « sourcé » (rien n'est exécuté) puis la fonction `plan_strategie` est interrogée."""
    r = subprocess.run(["bash", "-c", f'source "{SCRIPT}"; plan_strategie "$@"', "x", *args],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def test_collecte_complete_recalcule_toute_la_chaine():
    assert plan() == "complet"
    assert plan("--sources", "aides") == "complet"
    assert plan("--sirene-max", "3000") == "complet"


def test_sirene_seul_recalcule_pertinence_et_classement_sans_les_previsions():
    # les SIREN résolus changent la pertinence (type des bénéficiaires), donc le classement ; pas les montants prévus
    assert plan("--sources", "sirene") == "mcda"
    assert plan("--sources", "sirene", "--sirene-max", "500") == "mcda"


def test_sirene_avec_d_autres_sources_reste_complet():
    assert plan("--sources", "sirene", "aides") == "complet"


def test_le_script_lance_les_deux_tableaux_apres_le_recalcul():
    t = SCRIPT.read_text(encoding="utf-8")
    assert "frstrat strategie --etapes mcda" in t
    assert t.count("frstrat.tableau_strat") >= 1
