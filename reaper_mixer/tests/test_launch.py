"""Programmes lancés hors du dossier temporaire de l'exe, et ménage de ces dossiers."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from core import config, launch, reka_host


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    """Comme dans REKA.exe : dossier temporaire _MEI…, présent dans le PATH."""
    folder = tmp_path / "temp" / "_MEI000012345"
    (folder / "engine").mkdir(parents=True)
    (folder / "engine" / reka_host.ENGINE_EXE).write_bytes(b"MZ moteur")
    monkeypatch.setattr(sys, "_MEIPASS", str(folder), raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join([str(folder), os.environ.get("PATH", "")]))
    monkeypatch.setenv("QT_PLUGIN_PATH", str(folder / "PySide6" / "plugins"))
    monkeypatch.setenv("QML2_IMPORT_PATH", str(folder / "PySide6" / "qml"))
    return folder


def old_bundle(parent: Path, name: str, mark: bool = True, age_s: float = 86400) -> Path:
    folder = parent / name
    (folder / "assets").mkdir(parents=True)
    (folder / "PySide6").mkdir()
    (folder / "PySide6" / "Qt6Core.dll").write_bytes(b"x")
    (folder / "python312.dll").write_bytes(b"x")
    (folder / "VCRUNTIME140.dll").write_bytes(b"x")
    if mark:
        (folder / launch.BUNDLE_MARK).write_bytes(b"x")
    stamp = folder.stat().st_mtime - age_s
    os.utime(folder, (stamp, stamp))
    return folder


def test_child_does_not_see_the_bundle(bundle):
    before = dict(os.environ)
    code = "import os; print('\\n'.join(f'{k}={v}' for k, v in os.environ.items()))"
    with launch.external_launch():
        seen = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env=dict(os.environ)).stdout
    assert "PATH=" in seen
    assert bundle.name not in seen
    assert dict(os.environ) == before           # REKA retrouve son environnement


def test_environment_restored_after_a_failure(bundle):
    before = dict(os.environ)
    with pytest.raises(OSError):
        with launch.external_launch():
            raise OSError("lancement impossible")
    assert dict(os.environ) == before


def test_nothing_changes_in_development(monkeypatch):
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    before = dict(os.environ)
    with launch.external_launch():
        assert dict(os.environ) == before
    assert launch.clean_old_bundles() == 0


@pytest.mark.skipif(sys.platform != "win32", reason="SetDllDirectory : Windows")
def test_dll_directory_hidden_then_restored(bundle):
    previous = launch._get_dll_directory()
    launch._set_dll_directory(str(bundle))
    try:
        with launch.external_launch():
            assert launch._get_dll_directory() == ""
        assert launch._get_dll_directory() == str(bundle)
    finally:
        launch._set_dll_directory(previous or None)


def test_engine_runs_outside_the_bundle(bundle, monkeypatch):
    calls = []
    monkeypatch.setattr(reka_host.subprocess, "Popen",
                        lambda args, **kwargs: calls.append((args, kwargs)))
    source = bundle / "engine" / reka_host.ENGINE_EXE
    stale = config.app_data_dir() / "engine" / "ancienne"
    stale.mkdir(parents=True)
    reka_host.launch_executable(source, 1234, "jeton")
    reka_host.launch_executable(source, 1234, "jeton")
    first, second = (Path(args[0]) for args, _ in calls)
    assert first == second and first.read_bytes() == source.read_bytes()
    assert config.app_data_dir() in first.parents
    assert Path(calls[0][1]["cwd"]) == first.parent
    assert not stale.exists() and [p.name for p in first.parent.iterdir()] == [first.name]


def test_engine_copy_failure_falls_back(bundle, monkeypatch):
    source = bundle / "engine" / reka_host.ENGINE_EXE
    (config.app_data_dir() / "engine").write_text("un fichier à la place du dossier")
    assert reka_host.installed_engine(source) == source


def test_configured_engine_is_not_copied(bundle, tmp_path):
    exe = tmp_path / "mon-moteur.exe"
    exe.write_bytes(b"MZ")
    assert reka_host.installed_engine(exe) == exe


def test_old_bundles_removed(bundle):
    temp = bundle.parent
    old = old_bundle(temp, "_MEI000000001")
    other = old_bundle(temp, "_MEI000000002", mark=False)      # un autre logiciel
    recent = old_bundle(temp, "_MEI000000003", age_s=0)        # peut-être en extraction
    assert launch.clean_old_bundles() == 1
    assert not old.exists()
    assert bundle.is_dir() and (other / "python312.dll").is_file()
    assert (recent / "python312.dll").is_file()


def _lock(monkeypatch, name: str) -> None:
    """Le fichier `name` est verrouillé, comme une DLL chargée sous Windows."""
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self.name == name:
            raise PermissionError(name)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)


def test_running_instance_is_left_alone(bundle, monkeypatch):
    live = old_bundle(bundle.parent, "_MEI000000004")
    _lock(monkeypatch, "python312.dll")
    assert launch.clean_old_bundles() == 0
    assert (live / "VCRUNTIME140.dll").is_file() and (live / "PySide6" / "Qt6Core.dll").is_file()


def test_locked_bundle_is_finished_later(bundle, monkeypatch):
    old = old_bundle(bundle.parent, "_MEI000000005")
    with monkeypatch.context() as patch:
        _lock(patch, "VCRUNTIME140.dll")
        assert launch.clean_old_bundles() == 0
    assert (old / "VCRUNTIME140.dll").is_file() and (old / launch.BUNDLE_MARK).is_file()
    assert launch.clean_old_bundles(now=old.stat().st_mtime + 86400) == 1
    assert not old.exists()
