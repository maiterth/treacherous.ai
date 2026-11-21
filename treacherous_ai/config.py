"""Per-instance profile configuration.

Each harness instance of the client runs under its own *profile*: a folder
``players/<name>/`` at the repo root holding ``config.json``.

Privacy rules (hard requirements):
  * Plaintext passwords are NEVER stored (only the SHA-256 hex hash — the
    server never sees the plaintext either).
  * The raw game state is NEVER written to a profile folder (it lives in
    memory only; see DESIGN.md "Per-instance privacy").
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLAYERS_DIR = REPO_ROOT / "players"   # module-level so tests can patch it
DEFAULT_URL = "http://localhost:5000"

PROFILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")


class ConfigError(Exception):
    """Profile / configuration error (invalid name, missing or corrupt file)."""


def sha256_hex(s: str) -> str:
    """SHA-256 hex digest (lowercase) of a UTF-8 string — as the server expects."""
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def resolve_profile_name(name: str | None = None) -> str:
    """Resolve the profile name: explicit arg > $TREACHEROUS_PROFILE > "default"."""
    if name is None:
        name = os.environ.get("TREACHEROUS_PROFILE")
    if name is None:
        name = "default"
    if not PROFILE_RE.match(name):
        raise ConfigError(f"invalid profile name: {name!r}")
    return name


@dataclass
class Profile:
    """One profile: identity + server settings for one client instance."""

    name: str
    url: str = DEFAULT_URL
    userName: str | None = None
    passwordHash: str | None = None
    email: str | None = None
    playerName: str | None = None
    gameId: str | None = None
    userId: int | None = None
    role: str | None = None
    token: str | None = None

    # -------------------------------------------------------------------- paths

    @property
    def dir(self) -> Path:
        return PLAYERS_DIR / self.name

    @property
    def config_path(self) -> Path:
        return self.dir / "config.json"

    @property
    def log_dir(self) -> Path:
        return self.dir / "log"

    @property
    def chat_log_path(self) -> Path:
        return self.log_dir / "chat.jsonl"

    # ------------------------------------------------------------------- loading

    @classmethod
    def load(cls, name: str | None = None) -> "Profile":
        """Load a profile from disk (defaults when the file does not exist).

        Unknown keys in config.json are ignored (a hand-edited or corrupt
        file must not crash the client).
        """
        n = resolve_profile_name(name)
        cfg = PLAYERS_DIR / n / "config.json"
        if cfg.exists():
            try:
                loaded = json.loads(cfg.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                raise ConfigError(f"cannot parse {cfg}: {e}") from e
            if not isinstance(loaded, dict):
                raise ConfigError(f"cannot parse {cfg}: expected a JSON object")
        else:
            loaded = {}
        merged = {
            "url": DEFAULT_URL,
            "userName": None,
            "passwordHash": None,
            "email": None,
            "playerName": None,
            "gameId": None,
            "userId": None,
            "role": None,
            "token": None,
        }
        merged.update({k: v for k, v in loaded.items() if k in merged})
        # "name" is persisted by save() but the resolved name wins.
        return cls(name=n, **merged)

    def save(self) -> None:
        """Write config.json into the profile folder (dir mode 0700)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.config_path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")

    def require(self, *fields: str) -> None:
        """Raise ConfigError listing the first empty required field."""
        for f in fields:
            if getattr(self, f) in (None, ""):
                raise ConfigError(
                    f"profile {self.name!r} is missing {f!r} — "
                    "run the appropriate command first (e.g. login/register)"
                )

    # --------------------------------------------------------------------- chat

    def ensure_log_dir(self) -> None:
        """Create the profile's log/ directory (mode 0700, like the profile dir)."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.log_dir, 0o700)

    def append_chat(self, kind: str, message: dict) -> None:
        """Append one chat entry (kind "game" or "global") to the JSONL log."""
        self.ensure_log_dir()
        entry = {"time": time.time(), "kind": kind, "message": message}
        with self.chat_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def read_chat(self) -> list[dict]:
        """Read back the chat log (in file order); [] when no log yet.

        Lines that fail to parse (e.g. truncated by a crash mid-append) are
        skipped instead of raising.
        """
        if not self.chat_log_path.exists():
            return []
        out: list[dict] = []
        for line in self.chat_log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue  # truncated/corrupt line: skip it
            out.append(entry)
        return out
