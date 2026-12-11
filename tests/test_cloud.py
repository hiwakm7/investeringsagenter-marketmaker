"""Tester för molndriften: terminal som fil och tillstånd på grenen data-state (helt offline)."""
import json
import re
import sqlite3
import subprocess

import pytest

from agents import AGENTS
from agents.agent_04_drift import PIPELINE
from core.base_agent import Context
from core.bus import MessageBus
from core.config import load_config
from core.storage import Storage


@pytest.fixture()
def ctx(tmp_path):
    cfg = load_config(demo=True)
    cfg["general"]["db_path"] = str(tmp_path / "db" / "agents.db")
    cfg["general"]["reports_dir"] = str(tmp_path / "reports")
    store = Storage(cfg["general"]["db_path"])
    return Context(cfg, store, MessageBus(store))


def test_export_terminal_is_standalone(ctx, tmp_path):
    from terminal.export import export_terminal
    for aid in PIPELINE:
        assert AGENTS[aid](ctx).run().ok
    res = export_terminal(ctx, tmp_path / "site" / "index.html")
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    m = re.search(r"window\.STATIC_DATA=(\{.*?\});</script>", html, re.S)
    assert m, "STATIC_DATA saknas"
    data = json.loads(m.group(1).replace("<\\/", "</"))      # giltig JSON (inga NaN)
    assert "NQ=F|5m" in data["bars"] and "/api/overview" in data
    assert data["macro_series"] and res["storlek_mb"] < 15


def _git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


def test_state_roundtrip_via_data_state_branch(tmp_path):
    from core.state import restore_state, save_state
    remote = tmp_path / "remote.git"
    _git("init", "--bare", "-q", str(remote), cwd=tmp_path)
    work = tmp_path / "work"
    _git("clone", "-q", str(remote), str(work), cwd=tmp_path)
    (work / "main.py").write_text("print(1)")
    _git("add", ".", cwd=work)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=work)
    _git("push", "-q", "origin", "HEAD", cwd=work)
    db = work / "data" / "agents.db"
    db.parent.mkdir()
    con = sqlite3.connect(db); con.execute("CREATE TABLE x (v INT)"); con.execute("INSERT INTO x VALUES (42)"); con.commit(); con.close()
    site = work / "site" / "index.html"; site.parent.mkdir(); site.write_text("<html>terminal</html>")
    for _ in range(2):                                       # två körningar – grenen ska ändå ha en commit
        assert "pushad" in save_state(work, db, site, None)["status"]
    log = subprocess.run(["git", "--git-dir", str(remote), "log", "--oneline", "data-state"], capture_output=True, text=True).stdout
    assert len(log.strip().splitlines()) == 1
    # ny "maskin": klona igen och återställ
    work2 = tmp_path / "work2"
    _git("clone", "-q", str(remote), str(work2), cwd=tmp_path)
    db2 = work2 / "data" / "agents.db"
    assert restore_state(work2, db2)["status"] == "återställd"
    assert sqlite3.connect(db2).execute("SELECT v FROM x").fetchone()[0] == 42
    # huvudgrenen (main/master) ska vara orörd
    files = subprocess.run(["git", "--git-dir", str(remote), "ls-tree", "--name-only", "HEAD"], capture_output=True, text=True).stdout
    assert files.split() == ["main.py"]
