"""
Le vrai reka-host.exe, piloté par REKA, avec un vrai plugin VST2
(reka-test-gain.dll, construit avec l'hôte : native/reka-host/test).

Sans Voicemeeter (machine de build), l'hôte ne traite pas de son mais tout le
reste est réel : chargement du plugin, réglages, copie, chaînes, interface
refusée proprement. Lancé sous Windows, ou sous Linux avec Wine.

Emplacement des binaires : variables REKA_HOST_EXE et REKA_TEST_PLUGIN, sinon
engine/reka-host.exe et engine/reka-test-gain.dll.
"""

import base64
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXE = Path(os.environ.get("REKA_HOST_EXE") or ROOT / "engine" / "reka-host.exe")
PLUGIN = Path(os.environ.get("REKA_TEST_PLUGIN") or ROOT / "engine" / "reka-test-gain.dll")
FAKE_VM = Path(os.environ.get("REKA_FAKE_VOICEMEETER")
               or ROOT / "engine" / "fake-voicemeeter" / "VoicemeeterRemote64.dll")
WINE = None if sys.platform == "win32" else shutil.which("wine")

pytestmark = pytest.mark.skipif(
    not (EXE.is_file() and PLUGIN.is_file() and (sys.platform == "win32" or WINE)),
    reason="reka-host.exe / plugin de test absents (ou ni Windows ni Wine)")


def windows_path(path: Path) -> str:
    return str(path) if sys.platform == "win32" else "Z:" + str(path).replace("/", "\\")


def launcher(log_dir: Path, env: dict | None = None):
    def launch(port, token):
        args = [str(EXE), "--port", str(port), "--token", token, "--client", "REKA-tests",
                "--log", windows_path(log_dir / "reka-host.log")]
        environment = dict(os.environ, **(env or {}))
        environment.pop("REKA_VOICEMEETER_DLL", None) if env is None else None
        if WINE:
            environment["WINEDEBUG"] = "-all"
            return subprocess.Popen([WINE, *args], env=environment, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        return subprocess.Popen(args, env=environment)
    return launch


def _wait(app, predicate, timeout=30.0):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _saved_gain(path: Path, strip: int) -> float | None:
    """Réglage du premier plugin d'une strip dans chains.json (None pendant une écriture)."""
    try:
        return _gain(json.loads(path.read_text(encoding="utf-8"))["strips"][strip]["fx"][0]["state"])
    except (OSError, ValueError, KeyError, IndexError):
        return None


def _gain(state_b64: str) -> float:
    data = base64.b64decode(state_b64)
    assert data[:4] == b"RKP2"           # réglages = valeurs des paramètres
    _program, count = struct.unpack_from("<ii", data, 4)
    assert count == 1
    return struct.unpack_from("<f", data, 12)[0]


def test_real_host_with_real_plugin(qapp, cfg, tmp_path):
    from core.reka_host import RekaHostController

    cfg["effects"]["host"] = "reka"
    host = RekaHostController(cfg, launcher=launcher(tmp_path), chains_file=tmp_path / "chains.json")
    errors = []
    host.command_failed.connect(errors.append)
    try:
        host.start()
        assert _wait(qapp, lambda: host.is_connected, 60), "l'hôte ne s'est pas connecté"
        assert host.version.startswith("REKA ")
        # Pas de Voicemeeter ici : l'hôte attend, et le dit
        assert not host.engine_status.running and host.engine_status.message

        plugin = windows_path(PLUGIN)
        host.add_fx(0, f"VST2:{plugin}")
        assert _wait(qapp, lambda: len(host.strip_tracks[0].fx) == 1)
        fx = host.strip_tracks[0].fx[0]
        assert fx.display_name == "REKA Test Gain" and fx.enabled and fx.latency == 32

        host.set_fx_label(0, 0, "Ma voix claire é", "#3B82F6")
        assert _wait(qapp, lambda: (host.strip_tracks[0].fx[0].label, host.strip_tracks[0].fx[0].color)
                     == ("Ma voix claire é", "#3b82f6"))
        assert host.strip_tracks[0].fx[0].display_name == "REKA Test Gain"
        host.move_fx(0, 0, 3, 0, copy=True)
        host.set_fx_enabled(3, 0, False)
        assert _wait(qapp, lambda: len(host.strip_tracks[3].fx) == 1
                     and not host.strip_tracks[3].fx[0].enabled)

        # Le fichier est relu une seule fois : sous Windows, une relecture peut tomber
        # pendant que REKA le remplace (PermissionError)
        found = {}

        def saved_copy_disabled():
            try:
                doc = json.loads(host.chains_file.read_text(encoding="utf-8"))
                fx = doc["strips"][3]["fx"]
            except (OSError, ValueError):
                return False
            found["doc"] = doc
            return bool(fx) and fx[0]["enabled"] is False
        host.save_project()
        assert _wait(qapp, saved_copy_disabled)
        saved = found["doc"]
        first, copy = saved["strips"][0]["fx"][0], saved["strips"][3]["fx"][0]
        assert first["name"] == "REKA Test Gain" and first["vendor"] == "REKA"
        assert first["uid"] == str(0x524B4731)
        assert _gain(first["state"]) == pytest.approx(0.5) == _gain(copy["state"])
        assert copy["enabled"] is False
        assert (copy["alias"], copy["color"]) == ("Ma voix claire é", "#3b82f6")     # suit la copie
        host.set_fx_label(0, 0, "", "")                                 # … qui a la sienne, à part
        assert _wait(qapp, lambda: host.strip_tracks[0].fx[0].label == "REKA Test Gain")
        assert host.strip_tracks[3].fx[0].label == "Ma voix claire é"

        # Plugin introuvable : erreur claire, rien d'ajouté
        host.add_fx(1, "VST2:Z:\\nulle\\part\\absent.dll")
        assert _wait(qapp, lambda: any("absent" in e for e in errors))
        assert host.strip_tracks[1].fx == ()

        # Plugin sans interface : refusé proprement
        errors.clear()
        host.toggle_fx_ui(0, 0)
        assert _wait(qapp, lambda: any("interface" in e for e in errors))

        host.remove_fx(0, 0)
        assert _wait(qapp, lambda: host.strip_tracks[0].fx == ())
    finally:
        host.close(save_project=True)

    # Relance : la chaîne est rechargée avec ses réglages (ici, modifiés à la main)
    saved = json.loads((tmp_path / "chains.json").read_text(encoding="utf-8"))
    state = bytearray(base64.b64decode(saved["strips"][3]["fx"][0]["state"]))
    struct.pack_into("<f", state, 12, 0.25)
    saved["strips"][3]["fx"][0]["state"] = base64.b64encode(bytes(state)).decode()
    (tmp_path / "chains.json").write_text(json.dumps(saved))
    host = RekaHostController(cfg, launcher=launcher(tmp_path), chains_file=tmp_path / "chains.json")
    try:
        host.start()
        assert _wait(qapp, lambda: host.is_connected and host.strip_tracks[3].fx, 60)
        assert host.strip_tracks[3].fx[0].label == "Ma voix claire é"
        host.save_project()
        assert _wait(qapp, lambda: _saved_gain(tmp_path / "chains.json", 3) == pytest.approx(0.25))
    finally:
        host.close(save_project=False)
    log = (tmp_path / "reka-host.log").read_text(encoding="utf-8", errors="replace")
    assert "reka-host" in log


def _gain_state(gain: float) -> str:
    return base64.b64encode(b"RKP2" + struct.pack("<iif", 0, 1, gain)).decode()


def _read_output(path: Path) -> dict[int, float]:
    try:
        lines = path.read_text().split("\n")
    except OSError:
        return {}
    values = {}
    for line in lines:
        parts = line.split()
        if len(parts) == 2:
            values[int(parts[0])] = float(parts[1])
    return values


@pytest.mark.skipif(not FAKE_VM.is_file(), reason="faux Voicemeeter absent")
def test_real_host_processes_voicemeeter_audio(qapp, cfg, tmp_path):
    """Son de Voicemeeter (simulé) traité par la chaîne de chaque strip :
    entrée du canal c = (c + 1) / 100, gain du plugin de test = 2 × réglage."""
    from core.reka_host import RekaHostController

    cfg["effects"]["host"] = "reka"
    plugin = windows_path(PLUGIN)
    fx = {"format": "VST2", "path": plugin, "name": "Gain", "enabled": True}
    chains = {"format": 1, "strips": [
        {"enabled": True, "fx": [dict(fx, state=_gain_state(0.25))]},          # canaux 0-1 : ×0,5
        {"enabled": True, "fx": []},
        {"enabled": True, "fx": [dict(fx, enabled=False, state=_gain_state(0))]},  # 10-17 : coupé
        {"enabled": True, "fx": [dict(fx, state=_gain_state(1.0))]},           # 18-25 : ×2 (L/R)
        {"enabled": False, "fx": [dict(fx, state=_gain_state(0))]},            # 4-5 : chaîne off
        {"enabled": True, "fx": []}]}
    (tmp_path / "chains.json").write_text(json.dumps(chains))
    out = tmp_path / "vm-out.txt"
    env = {"REKA_VOICEMEETER_DLL": windows_path(FAKE_VM), "FAKE_VOICEMEETER_OUT": windows_path(out)}
    host = RekaHostController(cfg, launcher=launcher(tmp_path, env),
                              chains_file=tmp_path / "chains.json")
    try:
        host.start()
        assert _wait(qapp, lambda: host.is_connected and host.engine_status.running, 60)
        assert host.status(True)[0]
        assert (host.engine_status.samplerate, host.engine_status.blocksize) == (48000, 256)
        assert host.strip_latency_ms(0) == pytest.approx(32 / 48)
        assert host.strip_latency_ms(2) == 0          # plugin coupé : pas de latence

        def expected(values):
            want = {c: (c + 1) / 100 for c in range(34)}
            want.update({0: 0.005, 1: 0.01, 18: 0.38, 19: 0.40})
            return all(abs(values.get(c, -9) - v) < 1e-5 for c, v in want.items())
        assert _wait(qapp, lambda: expected(_read_output(out)), 20), _read_output(out)

        # Plugin coupé depuis REKA : le son repasse tel quel
        host.set_fx_enabled(0, 0, False)
        assert _wait(qapp, lambda: abs(_read_output(out).get(0, -9) - 0.01) < 1e-5, 20)

        # Analyseur de spectre : une liste de 24 bandes par strip, rien sans demande
        spectra = []
        host.spectrum_changed.connect(spectra.append)
        host.set_spectrum(True)
        assert _wait(qapp, lambda: len(spectra) >= 3, 20)
        last = spectra[-1]
        assert len(last) == len(host.strip_tracks)
        assert all(b is not None and len(b) == 24 and all(-90 <= v <= 0 for v in b) for b in last)
        host.set_spectrum(False)
    finally:
        host.close(save_project=False)


@pytest.mark.skipif(not FAKE_VM.is_file(), reason="faux Voicemeeter absent")
def test_real_host_listening_on_headphone_bus(qapp, cfg, tmp_path):
    """Écoute au casque seule (autre moteur d'effets) : le bus du casque (A2 ici,
    canaux 8 à 15 des sorties) est égalisé puis mixé en stéréo ; les autres bus
    passent tels quels. Sortie du canal c = (c + 1) / 100."""
    from core import listening

    cfg["voicemeeter"]["headphone_bus"] = "A2"
    listening.set_profile(cfg, "Test", "test", listening.HeadphoneEq(
        -6.0206, (listening.EqFilter("PK", 1000, 0.0, 1.0),)))       # ×0,5, son inchangé sinon
    out = tmp_path / "vm-bus.txt"
    env = {"REKA_VOICEMEETER_DLL": windows_path(FAKE_VM),
           "FAKE_VOICEMEETER_OUT_BUS": windows_path(out)}
    controller = listening.ListenController(cfg, None, launcher=launcher(tmp_path, env))
    try:
        controller.start()
        assert _wait(qapp, lambda: controller.status().ok, 60), controller.status().text

        def expected(changes):
            want = {c: (c + 1) / 100 for c in range(64)}
            want.update(changes)
            return lambda: all(abs(_read_output(out).get(c, -9) - v) < 1e-4 for c, v in want.items())
        assert _wait(qapp, expected({c: (c + 1) / 200 for c in range(8, 16)}), 20), _read_output(out)

        # Surround à 0 % : mixage stéréo classique du 7.1, puis égalisation
        listening.set_option(cfg, "surround", "enabled", True)
        listening.set_option(cfg, "surround", "amount", 0.0)
        controller.apply()
        left = 0.5 * (0.09 + 0.70710678 * (0.11 + 0.12 + 0.13 + 0.15))
        right = 0.5 * (0.10 + 0.70710678 * (0.11 + 0.12 + 0.14 + 0.16))
        changes = {8: left, 9: right, **{c: 0.0 for c in range(10, 16)}}
        assert _wait(qapp, expected(changes), 20), _read_output(out)
    finally:
        controller.close()
