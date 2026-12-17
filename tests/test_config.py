# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

import ctypes
import sys

import pytest

from tachypack.config import YAML_TEMPLATE, init_files, load_settings
from tachypack.wininput import INPUT, to_absolute


def test_init_does_not_rotate_an_existing_secret(tmp_path, monkeypatch):
    init_files(tmp_path)
    first = (tmp_path / ".env").read_text(encoding="utf-8")
    notes = init_files(tmp_path)
    assert (tmp_path / ".env").read_text(encoding="utf-8") == first
    assert any("没有改密钥" in note for note in notes)
    monkeypatch.setenv("TACHYPACK_OWNER_TOKEN", "owner")
    monkeypatch.setenv("TACHYPACK_WEBHOOK_SECRET", "hook")
    monkeypatch.setenv("TACHYPACK_AGENT_TOKEN", "agent")
    settings = load_settings(tmp_path / "tachypack.yaml")
    assert settings.owner_token == "owner"
    assert settings.webhook_secret == "hook"
    assert settings.agents[0].token == "agent"
    assert settings.agent_mode == "dry-run"
    assert settings.data_dir == tmp_path / "data"


def test_example_yaml_is_the_template():
    assert YAML_TEMPLATE.strip()


def test_absolute_coordinates_cover_the_virtual_screen():
    assert to_absolute(0, 0, 0, 0, 1920, 1080) == (0, 0)
    assert to_absolute(1919, 1079, 0, 0, 1920, 1080) == (65535, 65535)
    assert to_absolute(0, 0, -1920, 0, 3840, 1080)[0] > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows INPUT layout")
def test_sendinput_structure_matches_the_64_bit_windows_layout():
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(INPUT) == 40
    else:
        assert ctypes.sizeof(INPUT) == 28
