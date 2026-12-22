"""
Chaîne d'effets d'une seule entrée, à partager (.rekafx) : fichier, blocs de
REAPER, moteur REKA, Equalizer APO, et menus de la console et de l'écran Pulse.
Le passage par le pont Lua est testé dans test_bridge.py.
"""

import base64
import dataclasses
import json
import struct
import zipfile

import pytest

from conftest import pump, wait_for
from core import backup, config
from core.chain_file import (MISSING, PRESENT, UNKNOWN, UNSUPPORTED, ChainCheck, ChainFile, ChainFileError,
                             ChainFx, default_file_name, file_key, file_name, missing_names,
                             read_chain, write_chain)
from core.reaper_chain import (build_fxchain, check_effects, clean_block, split_effects, vst_chunk)
from test_rpp_import import reaper_blob, vst_block

STATE = base64.b64encode(b"RKC2" + b"reglages").decode()
EQ = ChainFx("VST3", "Pro-Q 4", "FabFilter", "FabFilter Pro-Q 4.vst3", state=STATE)
INSTALLED = [("VST3: Pro-Q 4 (FabFilter)", "FabFilter_Pro_Q_4.vst3<123"),
             ("VST: ReaLimit (Cockos)", "realimit.dll"), ("JS: Volume Adjustment", "utility/volume")]


def _raw(path, manifest=None, chain=None):
    """Fichier .rekafx fabriqué à la main (contenu hostile compris)."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(
            {"app": config.APP_NAME, "type": "chain", "format": 1, "name": "Test", **(manifest or {})}))
        if chain is not None:
            archive.writestr("chain.json", chain if isinstance(chain, str) else json.dumps(chain))
    return path


# ------------------------------------------------------------------- fichier
def test_file_round_trip(tmp_path):
    limiter = ChainFx("VST2", "Limiteur", file="limit.dll", enabled=False)
    saved = write_chain(tmp_path / "Voix radio", [EQ, limiter], "reka")
    assert (tmp_path / "Voix radio.rekafx").is_file() and not list(tmp_path.glob("*.tmp"))
    assert saved.name == "Voix radio" and saved.effects == (EQ, limiter)
    assert saved.describe().startswith("2 effets, enregistrés avec ") and "/" in saved.describe()
    # Rien d'autre que la chaîne : ni config, ni chemin de ce PC
    with zipfile.ZipFile(tmp_path / "Voix radio.rekafx") as archive:
        assert sorted(archive.namelist()) == ["chain.json", "manifest.json"]
    with pytest.raises(ChainFileError, match="Aucun effet"):
        write_chain(tmp_path / "vide", [], "reka")
    with pytest.raises(ChainFileError, match="impossible"):
        write_chain(tmp_path / "absent" / "x", [EQ], "reka")


def test_names():
    assert file_name(r"C:\Program Files\VST3\Pro-Q 4.vst3") == "Pro-Q 4.vst3"
    assert file_name("../../etc/passwd") == "passwd" and file_name("..") == "" and file_name(None) == ""
    assert file_key("FabFilter Pro-Q 4.vst3") == file_key("FabFilter_Pro_Q_4.vst3")
    assert default_file_name('Micro : "live" / 2') == "Micro live 2.rekafx"
    assert default_file_name("...") == "Chaîne d'effets.rekafx"


def test_unusable_files_say_why(tmp_path, cfg):
    (tmp_path / "texte.rekafx").write_text("bonjour")
    cases = [(tmp_path / "texte.rekafx", "lisible"), (tmp_path / "absent.rekafx", "lisible"),
             (_raw(tmp_path / "a.rekafx", {"app": "Autre"}, {"fx": []}), "pas une chaîne"),
             (_raw(tmp_path / "b.rekafx", {"format": 99}, {"fx": []}), "plus récente"),
             (_raw(tmp_path / "c.rekafx"), "pas une chaîne"),
             (_raw(tmp_path / "d.rekafx", chain="[[["), "abîmé"),
             (_raw(tmp_path / "e.rekafx", chain={"fx": "non"}), "aucun effet"),
             (_raw(tmp_path / "f.rekafx", chain="[" * 100_000), "abîmé")]
    for path, message in cases:
        with pytest.raises(ChainFileError, match=message):
            read_chain(path)
    # Une sauvegarde complète et une chaîne ne se confondent pas, dans les deux sens
    backup.export_backup(cfg, tmp_path / "tout.reka")
    with pytest.raises(ChainFileError, match="Importer"):
        read_chain(tmp_path / "tout.reka")
    write_chain(tmp_path / "voix.rekafx", [EQ], "reka")
    with pytest.raises(backup.BackupError, match="chaîne d'effets"):
        backup.read_backup(tmp_path / "voix.rekafx")


def test_hostile_content_is_cleaned(tmp_path):
    good = {"kind": "VST3", "name": "Bon", "file": r"C:\x\..\Bon.vst3", "state": STATE}
    path = _raw(tmp_path / "x.rekafx", {"name": "Nom\nsur deux lignes"}, {"fx": [
        good, {"kind": "EXE", "name": "virus"}, "texte", None, {"kind": "VST2"},
        {"kind": "VST2", "name": "Tab\tu\nlé", "state": "pas du base64 !", "enabled": "non",
         "reaper": ['<VST "a" b.dll 0 "" 1 ""', "><SOURCE", ">"]}]})
    chain = read_chain(path)
    assert chain.name == "Nomsur deux lignes"
    assert [(fx.name, fx.file, fx.state, fx.reaper) for fx in chain.effects] == [
        ("Bon", "Bon.vst3", STATE, ()), ("Tabulé", "", "", ())]
    assert "4 effets illisibles" in chain.notes[0]


# --------------------------------------------------------------- blocs REAPER
def _chain_text():
    vst3 = struct.pack("<II", 5, 1) + b"COMP!" + struct.pack("<II", 3, 1) + b"UI!"
    lines = ["<FXCHAIN", "  WNDRECT 0 0 1 1", "  SHOW 0", "  BYPASS 0 0 0"]
    lines += vst_block('"VST3: Pro-Q 4 (FabFilter)" "FabFilter Pro-Q 4.vst3" 0 "" '
                       '1975462432{72C4DB717A4D459AB97E51745D84B39D} ""', reaper_blob(vst3))
    lines += ["  PRESETNAME \"Voix\"", "  FLOATPOS 1 2 3 4", "  FXID {X}", "  WET 0.5 0",
              "  <PARMENV 0 0 1 0.5", "    PT 0 0 0", "  >", "  <COMMENT", "    c2VjcmV0", "  >", "  WAK 0 0",
              "  BYPASS 1 0 0", '  <CONTAINER Container "" ""', "    BYPASS 0 0 0"]
    lines += vst_block('"VST: ReaComp (Cockos)" reacomp.dll 0 "Comp voix" 42 ""', reaper_blob(b"XYZ"))
    lines += ["  >", "  BYPASS 0 0 0", '  <JS "utility/volume" "Mon volume"', "    -3 0 -", "  >",
              "  BYPASS 0 0 0", '  <VIDEO_EFFECT "" ""', "    <CODE", "      | rm()", "    >", "  >",
              "  BYPASS 0 0 0", '  <JS "REKA/reka_spectrum.jsfx" ""', "  >", ">"]
    return "\n".join(lines)


def test_reaper_chain_is_split_and_rebuilt():
    effects, notes = split_effects(_chain_text())
    assert [(fx.kind, fx.name, fx.enabled) for fx in effects] == [
        ("VST3", "Pro-Q 4", True), ("VST2", "Comp voix", False), ("JS", "Mon volume", True)]
    eq, comp, volume = effects
    assert eq.reaper[-3:] == ('PRESETNAME "Voix"', "WET 0.5 0", "WAK 0 0")
    assert eq.uid == "72C4DB717A4D459AB97E51745D84B39D" and eq.file == "FabFilter Pro-Q 4.vst3"
    assert eq.state_bytes() == b"RK31" + struct.pack("<I", 5) + b"COMP!" + struct.pack("<I", 3) + b"UI!"
    assert comp.state_bytes() == b"RKC2XYZ" and not volume.state
    text = " ".join(line for fx in effects for line in fx.reaper)
    assert not any(word in text for word in ("COMMENT", "c2VjcmV0", "PARMENV", "FLOATPOS", "WNDRECT"))
    assert any("conteneurs" in note for note in notes) and any("vidéo" in note for note in notes)
    # Reconstruit, puis relu : les mêmes effets
    again, notes = split_effects(build_fxchain(effects))
    assert not notes and [dataclasses.replace(fx, reaper=()) for fx in again] == \
        [dataclasses.replace(fx, reaper=()) for fx in effects]
    assert split_effects("<FXCHAIN\n>") == ([], [])


def test_blocks_from_a_file_are_checked():
    header = '<VST "VST: A (B)" a.dll 0 "" 1 ""'
    assert clean_block([header, "  QUJD", ">", "WET 0.5 0"], "VST2") == (header, "QUJD", ">", "WET 0.5 0")
    for lines, kind in (([header, "QUJD"], "VST2"),                          # jamais fermé
                        ([header, ">"], "JS"),                               # pas le type annoncé
                        ([header, "ACT 0 echo", ">"], "VST2"),               # pas du base64
                        ([header, ">", "<SOURCE WAVE", ">"], "VST2"),        # second bloc
                        ([header, ">", ">", "<ITEM", ">"], "VST2"),          # sort de la chaîne
                        ([header, ">", "FXID {X}"], "VST2"),
                        ([header + "\n>", ">"], "VST2"), ([header, 3, ">"], "VST2"), ([], "VST2")):
        assert clean_block(lines, kind) == (), lines
    # Un plugin est désigné par son fichier, jamais par un chemin (ni celui d'un inconnu,
    # ni le mien dans une chaîne que j'envoie)
    for path in (r"\\serveur\partage\a.dll", r"C:\Users\moi\VST\a.dll", "../../a.dll"):
        assert clean_block([header.replace("a.dll", f'"{path}"'), ">"], "VST2") == \
            (header.replace("a.dll", '"a.dll"'), ">")
    assert clean_block([header.replace("a.dll", '"..\\.."'), ">"], "VST2") == ()


def test_settings_converted_for_reaper():
    def chunk(state):
        return base64.b64decode(vst_chunk(ChainFx("VST2", "x", state=base64.b64encode(state).decode())))

    assert chunk(b"RKC2ABC") == b"ABC"
    params = struct.pack("<2f", 0.25, 1.0)
    assert chunk(b"RKP2" + struct.pack("<ii", 0, 2) + params) == params
    vst3 = b"RK31" + struct.pack("<I", 3) + b"ABC" + struct.pack("<I", 2) + b"UI"
    data = chunk(vst3)
    assert data == struct.pack("<II", 3, 1) + b"ABC" + struct.pack("<II", 2, 1) + b"UI"
    from core.rpp_import import vst3_state
    assert vst3_state(data) == vst3                             # aller-retour exact
    assert chunk(b"????rien") == b"" and chunk(b"RK31\x01") == b"" and chunk(b"RKP2\0") == b""


def test_installed_plugins_are_recognised():
    volume = ChainFx("JS", "volume", reaper=('<JS "utility/volume" ""', ">"))
    ghost = ChainFx("VST3", "Clarity", "Waves", "Clarity.vst3", state=STATE)
    fake = ChainFx("VST2", "Pro-Q 4", file="FabFilter Pro-Q 4.vst3")          # VST3 installé, VST2 demandé
    checks = check_effects([EQ, volume, ghost, fake], INSTALLED)
    assert [check.status for check in checks] == [PRESENT, PRESENT, MISSING, MISSING]
    assert "convertis" in checks[0].detail and checks[1].detail == ""
    assert missing_names([EQ, volume, ghost, ghost], [*checks[:3], checks[2]]) == ["Clarity (Waves)"]
    # Liste de REAPER indisponible : on tente ce que REAPER sait relire seul
    assert [check.status for check in check_effects([volume, EQ], None)] == [UNKNOWN, MISSING]


# -------------------------------------------------------------- moteur REKA
def test_reka_engine_shares_a_chain(qapp, cfg, tmp_path, monkeypatch):
    from core import reka_host
    from core.reka_host import RekaHostController
    from test_reka_host import Launcher, _plugin, _wait

    eq, comp = _plugin(tmp_path, "Pro-Q 4"), _plugin(tmp_path, "Comp", "VST2")
    monkeypatch.setattr(reka_host, "default_vst3_dirs", lambda extra=None: [eq.parent])
    monkeypatch.setattr(reka_host, "default_vst2_dirs", lambda extra=None: [eq.parent])
    cfg["effects"]["host"] = "reka"
    host = RekaHostController(cfg, launcher=Launcher(), chains_file=tmp_path / "chains.json")
    replies = []
    host.chain_ready.connect(replies.append)
    try:
        host.request_chain(0)                                # hôte pas lancé : dernières chaînes connues
        assert _wait(qapp, lambda: replies) and replies.pop().effects == ()
        host.start()
        assert _wait(qapp, lambda: host.is_connected)
        host.add_fx(0, f"VST3:{eq}")
        host.add_fx(0, f"VST2:{comp}")
        host.set_fx_enabled(0, 1, False)
        assert _wait(qapp, lambda: [fx.enabled for fx in host.strip_tracks[0].fx] == [True, False])
        request = host.request_chain(0)
        assert _wait(qapp, lambda: replies)
        assert (replies[0].request, replies[0].strip, replies[0].error) == (request, 0, "")
        effects = list(replies[0].effects)
        assert [(fx.kind, fx.name, fx.file, fx.enabled) for fx in effects] == [
            ("VST3", "Pro-Q 4", "Pro-Q 4.vst3", True), ("VST2", "Comp", "Comp.dll", False)]
        assert effects[0].state and effects[1].state

        others = [dataclasses.replace(EQ, file="Absent.vst3"), ChainFx("JS", "volume")]
        assert [check.status for check in host.check_chain(effects + others)] == \
            [PRESENT, PRESENT, MISSING, UNSUPPORTED]
        host.load_chain(2, effects)
        assert _wait(qapp, lambda: host.strip_tracks[2] is not None and [
            (fx.display_name, fx.enabled) for fx in host.strip_tracks[2].fx] == [("Pro-Q 4", True), ("Comp", False)])
        host.load_chain(2, effects[1:], replace=True)
        assert _wait(qapp, lambda: [fx.display_name for fx in host.strip_tracks[2].fx] == ["Comp"])
        replies.clear()
        host.request_chain(2)
        assert _wait(qapp, lambda: replies) and replies[0].effects[0].state == effects[1].state
    finally:
        host.close(save_project=False)


# ------------------------------------------------------------ Equalizer APO
def test_apo_shares_a_chain(qapp, cfg, tmp_path):
    from core.apo_ctrl import ApoController, Endpoint
    from test_engines import _dll

    config_dir = tmp_path / "EqualizerAPO" / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "config.txt").write_text("Preamp: 0 dB\n")
    (tmp_path / "vst").mkdir()
    cfg["effects"]["host"] = "apo"
    cfg["apo"]["config_dir"] = str(config_dir)
    cfg.setdefault("vst", {})["extra_dirs"] = [str(tmp_path / "vst")]
    comp = _dll(tmp_path / "vst" / "Comp x64.dll", 0x8664)
    host = ApoController(cfg, endpoints=[Endpoint("Micro", "{11111111-2222-3333-4444-555555555555}", True)])
    replies = []
    host.chain_ready.connect(replies.append)
    host.start()
    host.set_device(0, "Micro")
    chain = [ChainFx("VST2", "Comp", file="Comp_x64.dll", state=STATE), EQ, ChainFx("VST2", "Zut", file="z.dll")]
    assert [check.status for check in host.check_chain(chain)] == [PRESENT, UNSUPPORTED, MISSING]
    host.load_chain(0, chain)
    text = (config_dir / "reka.txt").read_text(encoding="utf-8")
    chunk = base64.b64encode(b"reglages").decode()
    assert f'VSTPlugin: Library "{comp}" ChunkData "{chunk}"' in text
    host.request_chain(0)
    assert wait_for(qapp, lambda: replies)
    assert [(fx.file, fx.state) for fx in replies[0].effects] == [("Comp x64.dll", STATE)]
    host.load_chain(0, [ChainFx("VST2", "Comp", file="Comp x64.dll", enabled=False)], replace=True)
    text = (config_dir / "reka.txt").read_text(encoding="utf-8")
    assert chunk not in text and text.count("Comp x64.dll") == 1


# ------------------------------------------------------------- interface
def _auto(monkeypatch, accept=True, replace=False, seen=None):
    """Répond à la fenêtre de chargement à la place de l'utilisateur."""
    from ui.chain_dialog import ChainDialog

    def run(dialog):
        if seen is not None:
            seen.append((dialog.warning.text(), dialog.load_button.text(), dialog.load_button.isEnabled(),
                         [dialog.list.item(i).text() for i in range(dialog.list.count())]))
        dialog.replace_choice.setChecked(replace)
        return int(accept)

    monkeypatch.setattr(ChainDialog, "exec", run)


def test_menu_offers_to_save_and_load(qapp, mixer):
    window, _vm, reaper = mixer
    section = window.strips[0].fx_section
    assert section.chain_button.isVisible() and section.chain_button.isEnabled()
    save, load = section.chain_menu().actions()
    assert "Enregistrer" in save.text() and save.isEnabled() and "Charger" in load.text()
    empty = next(strip for strip in window.strips if not strip.fx_names())
    assert not empty.fx_section.chain_menu().actions()[0].isEnabled()
    asked = []
    window.strips[3].chainSaveRequested.connect(asked.append)
    window._chains.save = lambda index: asked.append(("save", index))
    window.strips[3].fx_section.chainSaveRequested.emit()
    assert asked == [("save", 3), 3] or asked == [3, ("save", 3)]
    window._on_reaper_connection(False)
    assert not section.chain_button.isEnabled()
    # Moteur sans effets à partager : pas de bouton
    section.set_fx_abilities(True, True, False)
    assert not section.chain_button.isVisible()


def test_save_then_load_from_the_window(qapp, mixer, tmp_path, monkeypatch):
    window, _vm, reaper = mixer
    names = window.strips[0].fx_names()
    window._chains.save_to(0, tmp_path / "Voix radio.rekafx")
    assert wait_for(qapp, lambda: "« Voix radio » enregistrée" in window.toast.text())
    chain = read_chain(tmp_path / "Voix radio.rekafx")
    assert len(chain.effects) == len(names)

    # Un plugin que l'ami n'a pas : nommé dans la fenêtre, puis dans le message
    write_chain(tmp_path / "ami.rekafx", [*chain.effects[:2], ChainFx("VST3", "Clarity Vx", "Waves")], "reaper")
    seen = []
    _auto(monkeypatch, seen=seen)
    window._chains.load_from(2, tmp_path / "ami.rekafx")
    assert wait_for(qapp, lambda: seen and window.strips[2].fx_names() == names[:2])
    warning, button, enabled, rows = seen[0]
    assert "Absent sur ce PC : Clarity Vx (Waves)" in warning and "relance REKA" in warning
    assert button == "Charger 2 effets" and enabled and "absent sur ce PC" in rows[2]
    assert "Clarity Vx (Waves)" in window.toast.text()
    # Annulé : rien ne change
    _auto(monkeypatch, accept=False)
    window._chains.load_from(2, tmp_path / "ami.rekafx")
    pump(qapp, 0.1)
    assert window.strips[2].fx_names() == names[:2]
    # Fichier illisible : dit clairement
    (tmp_path / "faux.rekafx").write_text("x")
    window._chains.load_from(2, tmp_path / "faux.rekafx")
    assert "pas une chaîne d'effets" in window.toast.text()


def test_replaced_effects_are_kept_aside(qapp, mixer, tmp_path, monkeypatch):
    window, _vm, reaper = mixer
    monkeypatch.setattr(window, "_persist", True)
    monkeypatch.setattr(window, "_save_config", lambda: None)
    names = window.strips[0].fx_names()
    write_chain(tmp_path / "un.rekafx", [ChainFx("VST2", "ReaLimit", "Cockos", reaper=(
        '<VST "VST: ReaLimit (Cockos)" realimit.dll 0 "" 1 ""', ">"))], "reaper")
    _auto(monkeypatch, replace=True)
    window._chains.load_from(0, tmp_path / "un.rekafx")
    assert wait_for(qapp, lambda: window.strips[0].fx_names() == ["ReaLimit (Cockos)"])
    kept = read_chain(config.app_data_dir() / "avant-chargement.rekafx")
    assert len(kept.effects) == len(names) and "avant-chargement" in window.toast.text()
    # Copie impossible : rien n'est remplacé
    from ui import chain_share

    def refuse(*_args, **_kwargs):
        raise ChainFileError("disque plein")

    monkeypatch.setattr(chain_share, "write_chain", refuse)
    before = window.strips[1].fx_names()
    reaper.load_chain(1, list(kept.effects))
    assert wait_for(qapp, lambda: len(window.strips[1].fx_names()) == len(before) + len(names))
    current = window.strips[1].fx_names()
    window._chains.load_from(1, tmp_path / "un.rekafx")
    assert wait_for(qapp, lambda: "Rien n'a été remplacé" in window.toast.text())
    assert window.strips[1].fx_names() == current


def test_dialog_choices(qapp):
    from ui.chain_dialog import ChainDialog
    from PySide6.QtCore import Qt

    chain = ChainFile("<b>Voix</b>", (EQ, ChainFx("VST2", "Zut")), notes=("Une note.",))
    dialog = ChainDialog(chain, [ChainCheck(UNKNOWN), ChainCheck(MISSING)], "Micro")
    assert dialog.selected() == [EQ] and not dialog.replace
    assert dialog.add_choice.isHidden() and "Une note." in dialog.notes.text()
    dialog.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.selected() == [] and not dialog.load_button.isEnabled()
    dialog.deleteLater()


def test_pulse_offers_the_same_menu(qapp, mixer, monkeypatch):
    from core import pulse_model as pm

    window, _vm, _reaper = mixer
    window.set_view("pulse")
    pulse = window.pulse
    row = dict(pulse.fx_sections())[0]
    assert row.chain_button.isVisibleTo(row)
    called = []
    monkeypatch.setattr(window._chains, "save", lambda index: called.append(("save", index)))
    monkeypatch.setattr(window._chains, "load", lambda index: called.append(("load", index)))
    row.chainSaveRequested.emit()
    pulse._strip_action(1, "load_chain")
    assert called == [("save", 0), ("load", 1)]
    items = {entry.key: entry for entry in pm.strip_menu("Micro", False, False, [], chain=(False, True))}
    assert not items["save_chain"].enabled and items["load_chain"].enabled
    assert "save_chain" not in {entry.key for entry in pm.strip_menu("Micro", False, False, [])}
    window.set_view("console")
