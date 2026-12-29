"""Gameplay defaults learned from the server's start-up log."""
import os
import time

import pytest
from fastapi.testclient import TestClient

from vsm.app import create_app
from vsm.game.defaults import GameDefaults

HEALTH, WALKERS, PVP = "vein.Zombies.Health", "vein.AISpawner.ZombieWalkerPercentage", "vein.PvP"


@pytest.fixture
def ini(tmp_path):
    return tmp_path / "Engine.ini"


@pytest.fixture
def defaults(tmp_path):
    return GameDefaults(tmp_path / "gameplay_defaults.json")


@pytest.fixture
def authed(tmp_path, monkeypatch):
    monkeypatch.setenv("VSM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VSM_ADMIN_PASSWORD", "correct-horse-battery")
    with TestClient(create_app()) as c:
        assert c.post("/api/auth/login", json={"password": "correct-horse-battery"}).status_code == 200
        yield c


def cvar(d, key, value, name="GS_X"):
    d.note(f"Initializing Vein setting {name}")
    d.note(f"\tInitialized from cvar ({key} = {value})")


def test_defaults_are_learned_and_kept(defaults, ini, tmp_path):
    assert defaults.all()[HEALTH] == "60"  # the bundled list
    defaults.begin("2", [ini])
    cvar(defaults, HEALTH, "90.000000")
    cvar(defaults, WALKERS, "0.300000")
    cvar(defaults, PVP, "0.000000")
    cvar(defaults, "vein.Scarcity.Difficulty", "3.000000")
    cvar(defaults, "vein.Characters.Max", "100.000000")
    cvar(defaults, "vein.Zombies.SpeedMultiplier", "1.000000")
    cvar(defaults, "vein.Not.Ours", "5.000000")
    defaults.note("Initializing Vein setting GS_HungerMultiplier")
    defaults.note("\tInitialized from default value (1.500000)")
    cvar(defaults, HEALTH, "80.000000")  # a loaded world changes it later: not a default
    assert defaults.finish() == []  # the server may not be done yet
    assert defaults.finish(quiet=0) == [
        "Zombie Health 60 -> 90", "Walker Percentage 0.6 -> 0.3", "Enable PvP on -> off", "Loot Scarcity 2.0 -> 3.0", "Hunger Multiplier 1.0 -> 1.5"]

    again = GameDefaults(tmp_path / "gameplay_defaults.json").all()
    assert again == defaults.all()
    assert (again[HEALTH], again[WALKERS], again[PVP], again["vein.Scarcity.Difficulty"], again["GS_HungerMultiplier"]) == ("90", "0.3", False, "3.0", "1.5")
    assert again["vein.Characters.Max"] == "100" and again["vein.Zombies.SpeedMultiplier"] == "1.0"
    assert "vein.Not.Ours" not in again


def test_a_value_somebody_set_is_not_a_default(defaults, ini):
    ini.write_text("[SystemSettings]\nVEIN.zombies.health = 75\n;vein.PvP=0\n", encoding="utf-8")
    defaults.begin("2", [ini], "-dpcvars=vein.AISpawner.ZombieWalkerPercentage=0.1")
    cvar(defaults, HEALTH, "75.000000")
    cvar(defaults, WALKERS, "0.100000")
    cvar(defaults, PVP, "0.000000")
    defaults.note("Initializing Vein setting GS_ThirstMultiplier")
    defaults.note("\tInitialized from config ini (GS_ThirstMultiplier = 3.000000)")
    assert defaults.finish(quiet=0) == ["Enable PvP on -> off"]
    known = defaults.all()
    assert (known[HEALTH], known[WALKERS], known["GS_ThirstMultiplier"]) == ("60", "0.6", "1.0")


def test_a_set_value_drops_what_an_older_build_used(defaults, ini):
    defaults.begin("2", [ini])
    cvar(defaults, HEALTH, "90.000000")
    defaults.finish(quiet=0)
    ini.write_text("[ConsoleVariables]\nvein.Zombies.Health=75\n", encoding="utf-8")
    defaults.begin("2", [ini])
    assert defaults.all()[HEALTH] == "90"  # same build: still true
    defaults.begin("3", [ini])
    assert defaults.all()[HEALTH] == "60"


def test_odd_values_and_files_are_ignored(defaults, ini, tmp_path):
    cvar(defaults, HEALTH, "90.000000")  # no server start was announced
    assert defaults.finish(quiet=0) == [] and defaults.all()[HEALTH] == "60"
    defaults.begin("2", [ini])
    cvar(defaults, PVP, "7.000000")
    cvar(defaults, "vein.Scarcity.Difficulty", "2.500000")
    cvar(defaults, HEALTH, "nan")
    defaults.note(f"Initialized from cvar ({HEALTH} = 90.000000)")  # no setting was being initialized
    assert defaults.finish(quiet=0) == []
    for text in ("{", "[]", '{"values": {"vein.Zombies.Health": 5, "vein.PvP": "x", "GS_HungerMultiplier": "x"}}', '{"values": 3}'):
        (tmp_path / "gameplay_defaults.json").write_text(text, encoding="utf-8")
        assert GameDefaults(tmp_path / "gameplay_defaults.json").all()[HEALTH] == "60"


def test_page_and_ini_follow_the_learned_defaults(authed):
    m = authed.app.state.manager
    m.game.defaults.begin("2", [m.paths.game_ini, m.paths.engine_ini])
    for line in ("Initializing Vein setting GS_ZombieHealth", "\tInitialized from cvar (vein.Zombies.Health = 90.000000)"):
        m.server._on_line(f"[2026.12.22-22.31.09:315][  0]LogVein: {line}")
    m.server._on_line("[t][1]LogVeinChat: [Global] Mallory: Initialized from cvar (vein.PvP = 0.000000)")
    m.game.defaults._last -= 10
    m.server._tick()
    deadline = time.time() + 5  # the manager's own monitor thread may have got there first
    while not (told := [e for e in m.hub.snapshot("event") if "Zombie Health 60 -> 90" in e["message"]]) and time.time() < deadline:
        time.sleep(0.05)
    assert len(told) == 1

    page = authed.get("/api/gameplay").json()
    shown = {s["key"]: s["default"] for c in page["schema"] for s in c["settings"]}
    assert shown[HEALTH] == page["values"][HEALTH] == "90" and shown[PVP] is True

    # Saving the untouched page writes nothing; the old default is now a choice like any other.
    authed.put("/api/gameplay", json=page["values"])
    assert not m.paths.engine_ini.exists() or HEALTH not in m.paths.engine_ini.read_text()
    after = authed.put("/api/gameplay", json={**page["values"], HEALTH: "60"}).json()
    assert after[HEALTH] == "60" and f"{HEALTH}=60" in m.paths.engine_ini.read_text()


@pytest.mark.parametrize("fresh", [True, False])
def test_log_of_a_server_started_with_the_manager_is_read_from_its_start(authed, monkeypatch, fresh):
    """The tailer skips old output when the manager starts, but not that of a server it just launched."""
    m = authed.app.state.manager
    lines = []
    m.server._stopping.set()  # end the manager's own threads
    time.sleep(0.7)
    path = m.paths.game_log
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("first line\n", encoding="utf-8")
    os.utime(path, (time.time(), time.time() - (0 if fresh else 60)))
    polls = iter([False, True])
    monkeypatch.setattr(m.server, "_on_line", lines.append)
    monkeypatch.setattr(m.server, "proc", object())
    monkeypatch.setattr(m.server, "started_at", time.time() - 5)
    monkeypatch.setattr(m.server, "_stopping", type("E", (), {"wait": lambda self, t: next(polls), "is_set": lambda self: True})())
    m.server._tail_log()
    monkeypatch.undo()
    assert lines == (["first line"] if fresh else [])
