"""Log mirror for Cowork agents (board R-20261201-1): allowlist only, tail-limited, secrets blanked, mode 600."""
import os
import stat
import subprocess
import sys
from pathlib import Path

from optplat import deploy, logmirror

TOKEN = "tok_" + "A1b2C3d4" * 5
TOPIC = "optplat-0123456789abcdef"


def _data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "backups").mkdir(parents=True)
    (data / "config.env").write_text(f"OPTPLAT_API_TOKEN={TOKEN}\nOPTPLAT_ALERT_NTFY_TOPIC={TOPIC}\nIBKR_PAPER_ACCOUNT=DU7654321\n")
    (data / "optplat.db").write_text("db")
    (data / "backups" / "optplat-1.db").write_text("db")
    (data / "secret.log").write_text("not on the allowlist\n")
    (data / "com.optionsplatform.export.log").write_text("not on the allowlist\n")
    (data / "com.optionsplatform.server.log").write_text(
        f"Paste it into the dashboard:\n\n    {TOKEN}\nGET /x?token={TOKEN}\nsent to https://ntfy.sh/{TOPIC}\n"
        "account DU7654321 connected\nIBKR CONNECTED\n")
    (data / "update.log").write_text("".join(f"line {i}\n" for i in range(logmirror.MAX_LINES + 50)))
    return data


def test_copies_only_the_allowlist(tmp_path):
    data = _data(tmp_path)
    (data / "watchdog.log").symlink_to(data / "config.env")  # a planted link must not leak the config
    dest = tmp_path / "app" / "logs-mirror"
    copied = logmirror.mirror(data, dest)
    assert sorted(copied) == ["com.optionsplatform.server.log", "update.log"]
    assert sorted(p.name for p in dest.iterdir()) == ["com.optionsplatform.server.log", "update.log"]
    assert set(logmirror.ALLOWED).isdisjoint({"config.env", "optplat.db", "secret.log", "com.optionsplatform.export.log"})
    assert all(n.endswith(".log") for n in logmirror.ALLOWED)


def test_secrets_are_blanked_and_files_are_private(tmp_path):
    data = _data(tmp_path)
    dest = tmp_path / "app" / "logs-mirror"
    logmirror.mirror(data, dest)
    out = (dest / "com.optionsplatform.server.log").read_text()
    assert TOKEN not in out and TOPIC not in out and "7654321" not in out
    assert "IBKR CONNECTED" in out and "[redacted]" in out
    assert stat.S_IMODE(os.stat(dest).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(dest / "update.log").st_mode) == 0o600


def test_tail_is_limited_and_rerun_overwrites(tmp_path):
    data = _data(tmp_path)
    dest = tmp_path / "app" / "logs-mirror"
    logmirror.mirror(data, dest)
    with open(data / "update.log", "a") as f:
        f.write("newest\n")
    logmirror.mirror(data, dest)
    lines = (dest / "update.log").read_text().splitlines()
    assert len(lines) == logmirror.MAX_LINES and lines[-1] == "newest" and not list(dest.glob(".*.tmp"))


def test_refuses_a_symlinked_destination(tmp_path):
    data = _data(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "logs-mirror").symlink_to(elsewhere)
    env = {**os.environ, "OPTPLAT_DATA_DIR": str(data), "OPTPLAT_APP_DIR": str(tmp_path / "app")}
    r = subprocess.run([sys.executable, "-m", "optplat.logmirror"], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and "symlink" in r.stderr and list(elsewhere.iterdir()) == []


def test_watchdog_runs_the_mirror_silently(tmp_path):
    data = _data(tmp_path)
    agents, app = tmp_path / "agents", tmp_path / "app"
    agents.mkdir(); app.mkdir()
    (agents / "com.optionsplatform.server.plist").write_text("<plist/>")
    fake_lc, fake_curl = tmp_path / "launchctl", tmp_path / "curl"
    fake_lc.write_text("#!/bin/bash\nexit 0\n"); fake_curl.write_text("#!/bin/bash\nexit 0\n")
    fake_lc.chmod(0o755); fake_curl.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "OPTPLAT_DATA_DIR": str(data), "OPTPLAT_AGENTS_DIR": str(agents),
           "OPTPLAT_APP_DIR": str(app), "OPTPLAT_PYTHON": sys.executable, "OPTPLAT_LAUNCHCTL": str(fake_lc),
           "OPTPLAT_CURL": str(fake_curl), "OPTPLAT_WATCHDOG_WAIT_S": "0"}
    subprocess.run(["bash", str(Path(deploy.ROOT) / "deploy" / "watchdog.sh")], env=env, check=True, timeout=60)
    assert (app / "logs-mirror" / "com.optionsplatform.server.log").is_file()
    assert not (data / "watchdog.log").exists() or (data / "watchdog.log").read_text() == ""


def test_mirror_folder_is_gitignored():
    assert "logs-mirror/" in (Path(deploy.ROOT) / ".gitignore").read_text().splitlines()
