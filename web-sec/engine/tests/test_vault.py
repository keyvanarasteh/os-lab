"""The secret reader: environment first, then a named file, never a store."""
from __future__ import annotations

import json
import subprocess

from websec import vault

NAME = "OSLAB_TEST_VALUE"


def no_keychain(**kwargs):
    """Arguments that keep a lookup off the real keychain."""
    return {"platform": "linux", **kwargs}


def test_a_value_comes_from_the_environment_first():
    assert vault.read(NAME, **no_keychain(environ={NAME: "plain"})) == "plain"
    assert vault.configured(NAME, **no_keychain(environ={NAME: "plain"}))


def test_a_named_file_is_the_second_source(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({NAME: "from-file"}), encoding="utf-8")
    environ = {vault.SECRETS_FILE: str(path)}
    assert vault.read(NAME, **no_keychain(environ=environ)) == "from-file"
    assert vault.configured(NAME, **no_keychain(environ=environ))


def test_a_missing_or_invalid_source_is_an_empty_string(tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert vault.read(NAME, **no_keychain(environ={vault.SECRETS_FILE: str(broken)})) == ""
    assert vault.read("not a name", **no_keychain(environ={})) == ""
    assert not vault.configured(NAME, **no_keychain(environ={}))


def test_the_keychain_is_the_last_source_and_only_on_macos():
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="stored\n", stderr="")

    assert vault.read(NAME, environ={}, run=run, platform="darwin") == "stored"
    assert calls == [["security", "find-generic-password", "-s", NAME, "-w"]]
    assert vault.read(NAME, environ={}, run=run, platform="linux") == ""
    assert len(calls) == 1
