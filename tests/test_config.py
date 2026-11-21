"""Unit tests for profile configuration (treacherous_ai/config.py).

All tests point PLAYERS_DIR at a per-test temp directory (no network, no
dependencies beyond the stdlib). Run with:  python3 -m unittest discover
"""

import hashlib
import json
import os
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from treacherous_ai import config
from treacherous_ai.config import ConfigError, Profile, sha256_hex


class ProfileTestCase(unittest.TestCase):
    """Base: PLAYERS_DIR points at a fresh temp dir for each test."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="treacherous-test-"))
        self._patch = unittest.mock.patch.object(config, "PLAYERS_DIR", self.tmp_dir)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)


class TestResolveProfileName(ProfileTestCase):
    def test_accepts_valid_names(self):
        for n in ("default", "green", "a1.b-c_"):
            self.assertEqual(config.resolve_profile_name(n), n)

    def test_rejects_invalid_names(self):
        for n in ("", "a" * 50, "../x", "x/y", "-lead"):
            with self.assertRaises(ConfigError):
                config.resolve_profile_name(n)

    def test_env_var(self):
        with unittest.mock.patch.dict(os.environ, {"TREACHEROUS_PROFILE": "x1"}):
            self.assertEqual(config.resolve_profile_name(), "x1")
        # explicit name wins over the env var
        with unittest.mock.patch.dict(os.environ, {"TREACHEROUS_PROFILE": "x1"}):
            self.assertEqual(config.resolve_profile_name("explicit"), "explicit")
        # env var unset -> "default"
        env = {k: v for k, v in os.environ.items() if k != "TREACHEROUS_PROFILE"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(config.resolve_profile_name(), "default")


class TestProfileLoad(ProfileTestCase):
    def test_env_var_resolution(self):
        with unittest.mock.patch.dict(os.environ, {"TREACHEROUS_PROFILE": "x1"}):
            p = Profile.load()
        self.assertEqual(p.name, "x1")
        self.assertEqual(p.config_path, config.PLAYERS_DIR / "x1" / "config.json")

    def test_env_var_unset_defaults_to_default(self):
        env = {k: v for k, v in os.environ.items() if k != "TREACHEROUS_PROFILE"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            p = Profile.load()
        self.assertEqual(p.name, "default")

    def test_load_nonexistent_returns_defaults(self):
        p = Profile.load("newprofile")
        self.assertEqual(p.name, "newprofile")
        self.assertEqual(p.url, config.DEFAULT_URL)
        self.assertIsNone(p.userName)
        self.assertIsNone(p.passwordHash)
        self.assertIsNone(p.token)

    def test_save_load_roundtrip_preserves_all_fields(self):
        p = Profile(
            name="p1",
            url="http://example.test:5000",
            userName="user1",
            passwordHash=sha256_hex("pw"),
            email="e@example.com",
            playerName="Player One",
            gameId="game-123",
            userId=42,
            role="admin",
            token="tok-1",
        )
        p.save()
        q = Profile.load("p1")
        self.assertEqual(q, p)
        self.assertIsInstance(q.userId, int)
        self.assertIsInstance(q.role, str)

    def test_load_partial_config_merges_over_defaults(self):
        d = config.PLAYERS_DIR / "partial"
        d.mkdir(parents=True)
        (d / "config.json").write_text(json.dumps({"userName": "u2"}), encoding="utf-8")
        p = Profile.load("partial")
        self.assertEqual(p.userName, "u2")
        self.assertEqual(p.url, config.DEFAULT_URL)
        self.assertIsNone(p.token)

    def test_load_corrupt_config_raises(self):
        d = config.PLAYERS_DIR / "bad"
        d.mkdir(parents=True)
        (d / "config.json").write_text("{ not json", encoding="utf-8")
        with self.assertRaises(ConfigError):
            Profile.load("bad")

    def test_load_ignores_unknown_keys(self):
        d = config.PLAYERS_DIR / "handedited"
        d.mkdir(parents=True)
        (d / "config.json").write_text(
            json.dumps({"userName": "u3", "bogus": 123, "alsoBogus": [1, 2]}),
            encoding="utf-8",
        )
        p = Profile.load("handedited")
        self.assertEqual(p.userName, "u3")
        self.assertEqual(p.url, config.DEFAULT_URL)
        self.assertIsNone(p.token)
        self.assertFalse(hasattr(p, "bogus"))


class TestPrivacy(ProfileTestCase):
    def test_no_plaintext_password_in_config_file(self):
        p = Profile(name="pwtest", passwordHash=sha256_hex("somepassword"))
        p.save()
        content = p.config_path.read_text(encoding="utf-8")
        self.assertNotIn("somepassword", content)
        self.assertIn(sha256_hex("somepassword"), content)

    def test_save_sets_private_dir_permissions(self):
        p = Profile(name="permtest")
        p.save()
        self.assertEqual(os.stat(p.dir).st_mode & 0o777, 0o700)

    def test_append_chat_creates_log_dir_with_private_mode(self):
        p = Profile(name="logperm")
        p.append_chat("game", {"playerId": 1, "text": "hi"})
        self.assertTrue(p.log_dir.is_dir())
        self.assertEqual(os.stat(p.log_dir).st_mode & 0o777, 0o700)

    def test_sha256_hex_matches_hashlib(self):
        s = "known input"
        self.assertEqual(sha256_hex(s), hashlib.sha256(s.encode("utf-8")).hexdigest())


class TestChatLog(ProfileTestCase):
    def test_append_read_roundtrip(self):
        p = Profile(name="chatter")
        p.append_chat("game", {"playerId": 1, "text": "hi"})
        p.append_chat("global", {"playerId": 2, "text": "hello"})
        entries = p.read_chat()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["kind"], "game")
        self.assertEqual(entries[0]["message"], {"playerId": 1, "text": "hi"})
        self.assertEqual(entries[1]["kind"], "global")
        self.assertEqual(entries[1]["message"], {"playerId": 2, "text": "hello"})
        self.assertIsInstance(entries[0]["time"], float)

    def test_read_chat_fresh_profile_empty(self):
        p = Profile(name="fresh")
        self.assertEqual(p.read_chat(), [])

    def test_read_chat_skips_truncated_lines(self):
        p = Profile(name="trunc")
        p.ensure_log_dir()
        lines = [
            json.dumps({"time": 1.0, "kind": "game", "message": {"body": "one"}}),
            '{"time": 2.0, "kind": "game", "messag',  # truncated mid-append
            json.dumps({"time": 3.0, "kind": "global", "message": {"body": "three"}}),
        ]
        p.chat_log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        entries = p.read_chat()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["message"]["body"], "one")
        self.assertEqual(entries[1]["message"]["body"], "three")


class TestRequire(ProfileTestCase):
    def test_require_raises_on_missing_field(self):
        p = Profile(name="empty", userName="u", token="t")
        p.require("userName", "token")
        with self.assertRaises(ConfigError):
            p.require("gameId")
        with self.assertRaises(ConfigError):
            p.require("userName", "gameId", "token")


if __name__ == "__main__":
    unittest.main()
