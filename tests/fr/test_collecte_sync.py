"""Publication : cache Sirene en Parquet et sync() depuis la branche donnees-fr (dépôt git temporaire, sans réseau)."""
import json
import subprocess

from frstrat.collecte import lecture
from frstrat.collecte.sources import sirene


def git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True,
                   capture_output=True)


def test_cache_parquet_roundtrip(tmp_path):
    src = tmp_path / "c"
    src.mkdir()
    for s in ("111111111", "222222222"):
        (src / f"{s}.json").write_text(json.dumps({"fetched": "2026-12-01", "row": {"siren": s, "naf": "70.10Z"}}),
                                       encoding="utf-8")
    pq = tmp_path / "cache_sirene.parquet"
    assert sirene.cache_to_parquet(src, pq) == 2
    dst = tmp_path / "restaure"
    assert sirene.parquet_to_cache(pq, dst) == 2
    for s in ("111111111", "222222222"):
        assert json.loads((dst / f"{s}.json").read_text(encoding="utf-8")) == \
            json.loads((src / f"{s}.json").read_text(encoding="utf-8"))


def test_cache_parquet_empty(tmp_path):
    (tmp_path / "c").mkdir()
    assert sirene.cache_to_parquet(tmp_path / "c", tmp_path / "x.parquet") == 0
    assert sirene.parquet_to_cache(tmp_path / "absent.parquet", tmp_path / "d") == 0


def test_sync_extracts_tree(tmp_path):
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    git(remote, "checkout", "-q", "--orphan", "donnees-fr")
    (remote / "collecte" / "2026-S50").mkdir(parents=True)
    (remote / "collecte" / "2026-S50" / "manifest.json").write_text('{"version": "2026-S50"}', encoding="utf-8")
    (remote / "collecte" / "LATEST").write_text("2026-S50\n", encoding="utf-8")
    (remote / "LATEST").write_text("2026-S50\n", encoding="utf-8")
    sirene_src = tmp_path / "s"
    sirene_src.mkdir()
    (sirene_src / "333333333.json").write_text(json.dumps({"fetched": "2026-12-01", "row": {"siren": "333333333"}}),
                                               encoding="utf-8")
    sirene.cache_to_parquet(sirene_src, remote / "cache_sirene.parquet")
    git(remote, "add", "-A")
    git(remote, "commit", "-q", "-m", "donnees")
    git(remote, "checkout", "-q", "-b", "autre")

    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True, capture_output=True)
    base = tmp_path / "data" / "collecte"
    out = lecture.sync(base=base, repo=clone, cache_dir=tmp_path / "data" / "cache" / "sirene")
    assert out == base
    assert lecture.versions(base) == ["2026-S50"]
    assert lecture.manifest(base=base)["version"] == "2026-S50"
    assert (tmp_path / "data" / "cache" / "sirene" / "333333333.json").is_file()
