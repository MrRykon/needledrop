"""Tests for cross-platform version sync, Windows Inno Setup upgrade/uninstall script, mutex, and Linux install/uninstall."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from needledrop import __version__
from needledrop.desktop import _acquire_windows_app_mutex

ROOT = Path(__file__).resolve().parent.parent


def _extract_heredoc(script_text: str, marker: str) -> str:
    pattern = re.compile(
        rf"cat\s+>\s+(?:\"[^\"]+\"|\S+)\s+<<'{re.escape(marker)}'\n(.*?)\n{re.escape(marker)}\n",
        re.DOTALL,
    )
    match = pattern.search(script_text)
    assert match is not None, f"Could not extract heredoc '{marker}'"
    return match.group(1) + "\n"


def test_version_consistency_across_packaging() -> None:
    spec_text = (ROOT / "packaging" / "needledrop.spec").read_text(encoding="utf-8")
    iss_text = (ROOT / "packaging" / "windows" / "needledrop.iss").read_text(encoding="utf-8")
    ver_info = (ROOT / "packaging" / "windows" / "version_info.txt").read_text(encoding="utf-8")

    tuple_ver = ", ".join(__version__.split(".")) + ", 0"
    assert f'"CFBundleShortVersionString": "{__version__}"' in spec_text
    assert f'#define MyAppVersion "{__version__}"' in iss_text
    assert f"VersionInfoVersion={__version__}.0" in iss_text
    assert f"filevers=({tuple_ver})" in ver_info
    assert f"prodvers=({tuple_ver})" in ver_info
    assert f"StringStruct('FileVersion', '{__version__}')" in ver_info
    assert f"StringStruct('ProductVersion', '{__version__}')" in ver_info


def test_windows_inno_setup_upgrade_and_clean_uninstall_contract() -> None:
    iss_text = (ROOT / "packaging" / "windows" / "needledrop.iss").read_text(encoding="utf-8")

    # Never use invalid Inno Setup {userprofile} constant
    assert "{userprofile}" not in iss_text.lower()

    required_tokens = [
        "AppId={#MyAppId}",
        "AppMutex=NeedleDropStudioAppMutex,Global\\NeedleDropStudioAppMutex",
        "UsePreviousAppDir=yes",
        "DisableDirPage=no",
        "DirExistsWarning=no",
        "CloseApplications=yes",
        "UpdateUninstallLogAppName=yes",
        "ConfirmUninstall=",
        "[Registry]",
        "[UninstallDelete]",
        "[Code]",
        "DetectExistingInstall",
        "CurStepChanged",
        "CurUninstallStepChanged",
        "GetPackedVersion",
        "ComparePackedVersion",
        "GetVersionNumbersString",
        "GetEnv('USERPROFILE')",
        "GetEnv('TEMP')",
        "{localappdata}\\needledrop",
        "{userappdata}\\needledrop",
        "nd_stems_",
        "needledrop_",
    ]
    for token in required_tokens:
        assert token in iss_text, f"Missing required Inno Setup token: {token}"

    # Verify balanced begin/end block count in [Code] section
    code_section = iss_text.split("[Code]", 1)[1]
    # Strip line comments before counting keywords
    cleaned_lines = [line.split("//", 1)[0] for line in code_section.splitlines()]
    cleaned = "\n".join(cleaned_lines)
    # Count case-insensitive whole words; note try..finally..end adds no begin.
    begins = len(re.findall(r"\bbegin\b", cleaned, re.IGNORECASE))
    tries = len(re.findall(r"\btry\b", cleaned, re.IGNORECASE))
    ends = len(re.findall(r"\bend\b", cleaned, re.IGNORECASE))
    assert begins + tries == ends, f"Unbalanced Pascal blocks: begin={begins}, try={tries}, end={ends}"


def test_acquire_windows_app_mutex(monkeypatch: pytest.MonkeyPatch) -> None:
    # Safe no-op on non-Windows
    monkeypatch.setattr("needledrop.desktop.sys.platform", "linux")
    _acquire_windows_app_mutex()

    # Calls CreateMutexW on Windows with the exact name registered in needledrop.iss
    calls: list[tuple[object, object, str]] = []

    def _fake_create_mutex(attrs: object, initial_owner: object, name: str) -> int:
        calls.append((attrs, initial_owner, name))
        return 12345

    fake_ctypes = SimpleNamespace(
        windll=SimpleNamespace(kernel32=SimpleNamespace(CreateMutexW=_fake_create_mutex))
    )
    monkeypatch.setattr("needledrop.desktop.sys.platform", "win32")
    monkeypatch.setattr("needledrop.desktop.ctypes", fake_ctypes)
    _acquire_windows_app_mutex()
    assert calls == [(None, False, "NeedleDropStudioAppMutex")]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell test")
def test_shell_scripts_syntax_and_macos_uninstaller(tmp_path: Path) -> None:
    linux_script = ROOT / "packaging" / "linux" / "build_appimage.sh"
    macos_script = ROOT / "packaging" / "macos" / "build_dmg.sh"

    assert subprocess.run(["bash", "-n", str(linux_script)], check=False).returncode == 0
    assert subprocess.run(["bash", "-n", str(macos_script)], check=False).returncode == 0

    mac_unins = _extract_heredoc(macos_script.read_text(encoding="utf-8"), "UNINSTALL_MAC")
    mac_unins_path = tmp_path / "Uninstall NeedleDrop.command"
    mac_unins_path.write_text(mac_unins, encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(mac_unins_path)], check=False).returncode == 0
    assert "Library/Application Support/needledrop" in mac_unins
    assert "Library/Caches/needledrop" in mac_unins
    assert "com.mrrykon.needledrop.plist" in mac_unins


@pytest.mark.skipif(sys.platform == "win32", reason="Linux install/uninstall shell E2E")
def test_linux_install_upgrade_and_full_uninstall_e2e(tmp_path: Path) -> None:
    linux_builder = (ROOT / "packaging" / "linux" / "build_appimage.sh").read_text(encoding="utf-8")
    install_sh = _extract_heredoc(linux_builder, "INSTALL")
    uninstall_sh = _extract_heredoc(linux_builder, "UNINSTALL")

    fake_home = tmp_path / "home"
    xdg_config = fake_home / ".config"
    xdg_cache = fake_home / ".cache"
    xdg_data = fake_home / ".local" / "share"
    fake_tmp = tmp_path / "tmp"
    for d in (fake_home, xdg_config, xdg_cache, xdg_data, fake_tmp):
        d.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(fake_home),
            "XDG_CONFIG_HOME": str(xdg_config),
            "XDG_CACHE_HOME": str(xdg_cache),
            "XDG_DATA_HOME": str(xdg_data),
            "TMPDIR": str(fake_tmp),
        }
    )
    env.pop("NEEDLEDROP_CONFIG_DIR", None)
    env.pop("NEEDLEDROP_CACHE_DIR", None)
    env.pop("NEEDLEDROP_DATA_DIR", None)

    def _make_bundle(dest: Path, version: str) -> None:
        if dest.exists():
            shutil.rmtree(dest)
        (dest / "_internal").mkdir(parents=True, exist_ok=True)
        (dest / "NeedleDrop").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
        (dest / "NeedleDrop").chmod(0o755)
        (dest / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        (dest / "needledrop.png").write_bytes(b"PNG")
        (dest / "needledrop.desktop").write_text(
            "[Desktop Entry]\nName=NeedleDrop\nExec=NeedleDrop\n", encoding="utf-8"
        )
        (dest / "install.sh").write_text(install_sh, encoding="utf-8")
        (dest / "install.sh").chmod(0o755)
        (dest / "uninstall.sh").write_text(uninstall_sh, encoding="utf-8")
        (dest / "uninstall.sh").chmod(0o755)

    target_dir = xdg_data / "NeedleDrop"
    bundle_old = tmp_path / "bundle_040"
    bundle_new = tmp_path / "bundle_new"
    _make_bundle(bundle_old, "0.4.0")
    _make_bundle(bundle_new, __version__)

    # 1. Fresh install of 0.4.0
    r1 = subprocess.run(
        ["bash", str(bundle_old / "install.sh"), "--dir", str(target_dir), "--yes"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"Installing NeedleDrop v0.4.0" in r1.stdout
    assert (target_dir / "NeedleDrop").exists()
    assert (target_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.4.0"
    desktop_entry = xdg_data / "applications" / "needledrop.desktop"
    icon_file = xdg_data / "icons" / "hicolor" / "256x256" / "apps" / "needledrop.png"
    assert desktop_entry.exists()
    assert icon_file.exists()

    # Seed stale old runtime file, XDG user data, stems_venv, legacy metadata, temp dir, and user music
    stale_so = target_dir / "_internal" / "old_dep.so"
    stale_so.write_text("stale", encoding="utf-8")
    (xdg_config / "needledrop").mkdir(parents=True, exist_ok=True)
    user_settings = xdg_config / "needledrop" / "settings.json"
    user_settings.write_text('{"theme":"dark"}', encoding="utf-8")
    (xdg_cache / "needledrop").mkdir(parents=True, exist_ok=True)
    (xdg_cache / "needledrop" / "dedup.sqlite3").write_text("db", encoding="utf-8")
    (xdg_data / "needledrop" / "stems_venv").mkdir(parents=True, exist_ok=True)
    (xdg_data / "needledrop" / "stems_venv" / "pyvenv.cfg").write_text("home=/usr", encoding="utf-8")
    legacy_dir = fake_home / ".needledrop"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_settings = legacy_dir / "settings.json"
    legacy_settings.write_text('{"legacy":true}', encoding="utf-8")
    temp_stem = fake_tmp / "nd_stems_test123"
    temp_stem.mkdir(parents=True, exist_ok=True)
    (temp_stem / "a.wav").write_text("tmp", encoding="utf-8")
    music_song = fake_home / "Music" / "NeedleDrop" / "keep_me.flac"
    music_song.parent.mkdir(parents=True, exist_ok=True)
    music_song.write_text("music", encoding="utf-8")

    # 2. Upgrade in place to current version
    r2 = subprocess.run(
        ["bash", str(bundle_new / "install.sh"), "--dir", str(target_dir), "--yes"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"Existing NeedleDrop installation detected (0.4.0)" in r2.stdout
    assert (target_dir / "VERSION").read_text(encoding="utf-8").strip() == __version__
    assert not stale_so.exists()
    assert user_settings.exists()
    assert music_song.exists()

    # 3. Complete uninstall
    subprocess.run(
        ["bash", str(target_dir / "uninstall.sh"), "--yes"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert not target_dir.exists()
    assert not desktop_entry.exists()
    assert not icon_file.exists()
    assert not (xdg_config / "needledrop").exists()
    assert not (xdg_cache / "needledrop").exists()
    assert not (xdg_data / "needledrop").exists()
    assert not legacy_settings.exists()
    assert not legacy_dir.exists()
    assert not temp_stem.exists()
    assert music_song.exists()
