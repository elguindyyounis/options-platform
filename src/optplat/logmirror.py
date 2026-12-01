"""Copy the platform's own logs where a Cowork agent may read them (board R-20261201-1).

~/Library/Application Support/OptionsPlatform is a protected folder a Cowork session cannot open, so every 5 minutes the
watchdog runs ``python -m optplat.logmirror``. It copies ONLY the logs named in ``ALLOWED`` (never config.env, the
database, backups or anything else in that folder), only their newest ``MAX_LINES`` lines, with secrets blanked, to
``~/Applications/OptionsPlatform/logs-mirror/`` (folder mode 700, files mode 600, gitignored). It never reads a symlink
and never writes outside the mirror folder. It prints nothing unless something fails.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .feed_alarm import read_config

ALLOWED = (
    "com.optionsplatform.server.log",
    "com.optionsplatform.ibgateway.log",
    "com.optionsplatform.feedalarm.log",
    "com.optionsplatform.watchdog.log",
    "com.optionsplatform.autoupdate.log",
    "watchdog.log",
    "update.log",
)
MAX_LINES = 2000
MAX_BYTES = 1_000_000  # read at most the last 1 MB of each log
MIRROR_DIR = "logs-mirror"
_SECRET_KEY = re.compile(r"TOKEN|TOPIC|PASSWORD|PASSWD|SECRET|KEY|ACCOUNT|USER", re.I)
_PATTERNS = (
    (re.compile(r"(?i)((?:api[_-]?token|token|password|passwd|secret|api[_-]?key)[\"']?\s*[=:]\s*[\"']?)[^\s&\"',;]+"),
     r"\1[redacted]"),
    (re.compile(r"(?i)(x-api-token\s*[:=]?\s*)\S+"), r"\1[redacted]"),
    (re.compile(r"(?i)(ntfy\.sh/)[^\s\"']+"), r"\1[redacted]"),
    (re.compile(r"\bD?U\d{5,}\b"), "[account]"),
)


def _secrets(config: Path) -> list[str]:
    """Values of config.env keys that look secret (tokens, topics, passwords, accounts), longest first."""
    try:
        cfg = read_config(config)
    except OSError:
        return []
    vals = {v.strip().strip("\"'") for k, v in cfg.items() if _SECRET_KEY.search(k)}
    return sorted((v for v in vals if len(v) >= 6), key=len, reverse=True)


def redact(text: str, secrets: list[str]) -> str:
    for s in secrets:
        text = text.replace(s, "[redacted]")
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


def _tail(path: Path) -> str:
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - MAX_BYTES))
        raw = f.read()
    lines = raw.decode("utf-8", "replace").splitlines()
    if size > MAX_BYTES and lines:
        lines = lines[1:]  # the first line was cut in the middle
    return "\n".join(lines[-MAX_LINES:]) + ("\n" if lines else "")


def mirror(data: Path, dest: Path) -> list[str]:
    """Copy each allowed log from ``data`` to ``dest``. Returns the names copied."""
    if dest.is_symlink():
        raise RuntimeError(f"{dest} is a symlink; not writing there")
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(dest, 0o700)
    secrets = _secrets(data / "config.env")
    copied = []
    for name in ALLOWED:
        src = data / name
        try:
            if src.is_symlink() or not src.is_file():
                continue
            text = redact(_tail(src), secrets)
        except OSError:
            continue
        tmp = dest / f".{name}.tmp"
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, dest / name)
        copied.append(name)
    return copied


def main() -> int:
    home = Path.home()
    data = Path(os.environ.get("OPTPLAT_DATA_DIR") or home / "Library/Application Support/OptionsPlatform")
    app = Path(os.environ.get("OPTPLAT_APP_DIR") or home / "Applications/OptionsPlatform")
    try:
        mirror(data, app / MIRROR_DIR)
    except Exception as exc:  # never let the mirror break the watchdog
        print(f"log mirror failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
