"""Conversion d'un projet REAPER (.rpp) en .reka pour le moteur intégré."""

import base64
import struct

import pytest

from core import backup, config
from core.rpp_import import (RppError, convert_project, decode_base64_lines, parse_rpp,
                             project_tracks, reaper_plugin_data, split_display_name, tokenize,
                             write_reka)
from core.voicemeeter_ctrl import strip_channels
from core.vst_scanner import PluginInfo


def reaper_blob(data: bytes, ident: bytes = b"tseT", magic: int = 0xFEED5EEE) -> bytes:
    """Réglages d'un effet tels que REAPER les écrit : en-tête, données, nom du preset."""
    header = ident + struct.pack("<I", magic)
    header += struct.pack("<I", 2) + struct.pack("<QQ", 1, 2)       # entrées
    header += struct.pack("<I", 2) + struct.pack("<QQ", 1, 2)       # sorties
    header += struct.pack("<III", len(data), 1, 0x00100000)
    return header + data + b"\x00Preset\x00\x10\x00\x00\x00"


def b64_lines(blob: bytes, separate_header: bool = True) -> list[str]:
    """Comme REAPER : l'en-tête encodé à part, puis le reste coupé en lignes."""
    head = 8 + 4 + 16 + 4 + 16 + 12
    parts = [blob[:head], blob[head:]] if separate_header else [blob]
    lines = []
    for part in parts:
        text = base64.b64encode(part).decode()
        lines += [text[i:i + 128] for i in range(0, len(text), 128)]
    return lines


def vst_block(header: str, blob: bytes | None, indent: str = "      ") -> list[str]:
    lines = [f"{indent}<VST {header}"]
    if blob is not None:
        lines += [indent + "  " + line for line in b64_lines(blob)]
    return lines + [f"{indent}>"]


def make_project(channel_mic: int, channel_music: int) -> str:
    vst3_data = struct.pack("<I", 5) + b"COMP!" + struct.pack("<I", 3) + b"UI!"
    lines = ['<REAPER_PROJECT 0.1 "7.27/win64" 1700000000', "  RIPPLE 0",
             "  <TRACK {AAAA}", '    NAME "Micro Live"', "    FX 1",
             f"    REC 1 {1024 + channel_mic} 1 0 0 0 0 0",
             "    <FXCHAIN_REC", "      BYPASS 0 0 0"]
    lines += vst_block('"VST: ReaGate (Cockos)" reagate.dll 0 "" 1919248244<565354726167617265616774> ""',
                       reaper_blob(b"GATE"))
    lines += ["    >", "    <FXCHAIN", "      SHOW 0", "      BYPASS 0 0 0"]
    lines += vst_block('"VST3: Pro-Q 3 (FabFilter)" "FabFilter Pro-Q 3.vst3" 0 "" '
                       '1975462432{72C4DB717A4D459AB97E51745D84B39D} ""', reaper_blob(vst3_data))
    lines += ["      FXID {X}", "      WAK 0 0", "      BYPASS 1 0 0"]
    lines += vst_block('"VST: ReaComp (Cockos)" reacomp.dll 0 "Comp voix" 1919247213 ""',
                       reaper_blob(b"\x01\x02\x03" * 50))
    lines += ["      BYPASS 0 0 0", '      <JS "loser/3BandEQ" ""', "        0 200 0 2000 -", "      >",
              "      BYPASS 0 0 0", "      <CONTAINER Container \"\" \"\"", "        BYPASS 0 1 0"]
    lines += vst_block('"VST: Inconnu (Moi)" inconnu.dll 0 "" 12345 ""', None, "        ")
    lines += ["      >", "    >", "  >",
              "  <TRACK {BBBB}", "    NAME Zik", "    FX 0",
              f"    REC 0 {1024 + channel_music} 1 0 0 0 0 0", "    <FXCHAIN", "      BYPASS 0 0 0"]
    lines += vst_block('"VST: Brisé (Moi)" brise.dll 0 "" 42 ""', None)
    lines[-1:-1] = ["        pas du base64 !!!"]
    lines += ["    >", "  >",
              "  <TRACK {CCCC}", "    NAME Ailleurs", "    REC 0 -1 1 0 0 0 0 0",
              "    <FXCHAIN", "      BYPASS 0 0 0"]
    lines += vst_block('"VST: ReaEQ (Cockos)" reaeq.dll 0 "" 1 ""', reaper_blob(b"EQ"))
    lines += ["    >", "  >", ">"]
    return "\n".join(lines) + "\n"


PLUGINS = [
    PluginInfo("ReaGate", r"VST2:C:\REAPER\Plugins\FX\reagate.dll", "VST2", "Cockos"),
    PluginInfo("ReaComp", r"VST2:C:\REAPER\Plugins\FX\reacomp.dll", "VST2", "Cockos"),
    PluginInfo("Pro-Q 3", r"VST3:C:\Program Files\Common Files\VST3\FabFilter Pro-Q 3.vst3",
               "VST3", ""),
]


@pytest.fixture
def project(cfg, tmp_path):
    channels = strip_channels(cfg)
    path = tmp_path / "Mon live.rpp"
    path.write_text(make_project(channels[0], channels[1]), encoding="utf-8")
    return path


def test_tokenize_quotes():
    assert tokenize('VST "VST3: A (B)" \'it"s\' `x y` 0 ""') == ["VST", "VST3: A (B)", 'it"s',
                                                                  "x y", "0", ""]


def test_display_name():
    assert split_display_name("VST3: Pro-Q 3 (FabFilter)") == ("Pro-Q 3", "FabFilter", False)
    assert split_display_name("VSTi: Serum (Xfer Records)") == ("Serum", "Xfer Records", True)
    assert split_display_name("Sans éditeur") == ("Sans éditeur", "", False)


def test_reaper_header_is_removed():
    assert reaper_plugin_data(reaper_blob(b"DATA")) == b"DATA"
    assert reaper_plugin_data(reaper_blob(b"DATA", magic=0xFEED5EEF)) == b"DATA"
    assert reaper_plugin_data(reaper_blob(b"DATA", magic=0x12345678)) is None
    assert reaper_plugin_data(reaper_blob(b"DATA")[:30]) is None          # tronqué
    assert reaper_plugin_data(b"") is None


def test_base64_lines_separate_or_wrapped():
    blob = reaper_blob(b"x" * 300)
    assert decode_base64_lines(b64_lines(blob)) == blob
    text = base64.b64encode(blob).decode()
    assert decode_base64_lines([text[i:i + 70] for i in range(0, len(text), 70)]) == blob
    assert decode_base64_lines(["pas du base64 !!!"]) is None


def test_not_a_project(cfg, tmp_path):
    path = tmp_path / "faux.rpp"
    path.write_text("bonjour", encoding="utf-8")
    with pytest.raises(RppError, match="pas un projet REAPER"):
        convert_project(path, cfg, PLUGINS)
    with pytest.raises(RppError):
        parse_rpp("<TRACK\n>\n")


def test_tracks_are_read(project):
    root = parse_rpp(project.read_text(encoding="utf-8"))
    tracks = project_tracks(root)
    assert [t.name for t in tracks] == ["Micro Live", "Zik", "Ailleurs"]
    mic = tracks[0]
    assert mic.fx_enabled and not tracks[1].fx_enabled
    assert [(f.kind, f.name, f.enabled) for f in mic.fx] == [
        ("VST2", "ReaGate", True), ("VST3", "Pro-Q 3", True), ("VST2", "Comp voix", False),
        ("JS", "3BandEQ", True), ("VST2", "Inconnu", False)]
    assert mic.fx[0].uid == "1919248244" and mic.fx[0].file == "reagate.dll"
    assert mic.fx[1].uid == "72C4DB717A4D459AB97E51745D84B39D" and mic.fx[1].vendor == "FabFilter"
    assert mic.fx[0].state == b"RKC2GATE"
    # VST3 : composant puis contrôleur, chacun précédé de sa taille (format de reka-host)
    assert mic.fx[1].state == b"RK31" + struct.pack("<I", 5) + b"COMP!" + struct.pack("<I", 3) + b"UI!"
    assert mic.fx[4].state is None and not mic.fx[4].state_error
    assert tracks[1].fx[0].state is None and tracks[1].fx[0].state_error


def test_convert_maps_tracks_to_strips(cfg, project):
    conversion = convert_project(project, cfg, PLUGINS)
    strips = conversion.chains["strips"]
    assert len(strips) == len(strip_channels(cfg))
    mic, music = strips[0], strips[1]
    assert [fx["name"] for fx in mic["fx"]] == ["ReaGate", "Pro-Q 3", "Comp voix", "Inconnu"]
    assert mic["fx"][0]["path"] == r"C:\REAPER\Plugins\FX\reagate.dll"
    assert mic["fx"][1]["path"].endswith("FabFilter Pro-Q 3.vst3") and mic["fx"][1]["format"] == "VST3"
    assert mic["fx"][3]["path"] == "inconnu.dll"                  # pas installé : nom gardé
    assert base64.b64decode(mic["fx"][0]["state"]) == b"RKC2GATE"
    assert [fx["enabled"] for fx in mic["fx"]] == [True, True, False, False]
    assert mic["enabled"] and not music["enabled"]              # bouton FX de la piste
    assert [fx["name"] for fx in music["fx"]] == ["Brisé"] and music["fx"][0]["state"] == ""
    assert all(not s["fx"] for s in strips[2:])
    assert conversion.missing == ["Inconnu", "Brisé"]
    text = conversion.summary()
    assert "3BandEQ (JS)" in text and "Ailleurs" in text and "Brisé" in text
    assert "piste « Micro Live »" in text


def test_track_found_by_strip_name(cfg, project):
    cfg["ui"]["strip_names"] = ["Voix", "Musique", "Ailleurs"]
    conversion = convert_project(project, cfg, PLUGINS)
    assert [fx["name"] for fx in conversion.chains["strips"][2]["fx"]] == ["ReaEQ"]
    assert "sans strip" not in conversion.summary()


def test_project_without_effects(cfg, tmp_path):
    path = tmp_path / "vide.rpp"
    path.write_text('<REAPER_PROJECT 0.1 "7.0/win64" 0\n  <TRACK\n    NAME A\n  >\n>\n')
    with pytest.raises(RppError, match="Aucun effet"):
        convert_project(path, cfg, PLUGINS)


def test_write_reka_then_import(cfg, appdata, project, tmp_path):
    cfg["ui"]["theme"] = "synthwave"
    target = tmp_path / "sortie" / "converti"
    target.parent.mkdir()
    saved, conversion = write_reka(cfg, project, target, PLUGINS)
    path = target.with_name("converti.reka")
    assert path.is_file()
    assert [p.name for p in target.parent.iterdir()] == ["converti.reka"]   # pas de fichier temporaire
    assert saved.host == "reka" and saved.project is not None
    assert saved.effect_count == conversion.effect_count == 5

    data = backup.read_backup(path)
    fresh = config.default_config()
    report = backup.import_backup(fresh, data, keep_previous=False)
    assert report.chains
    assert fresh["effects"]["host"] == "reka" and fresh["ui"]["theme"] == "synthwave"
    from core.reka_host import load_chains_file
    chains = load_chains_file(appdata / "REKA" / "chains.json", len(strip_channels(fresh)))
    assert [fx["name"] for fx in chains["strips"][0]["fx"]][:2] == ["ReaGate", "Pro-Q 3"]


def test_current_config_untouched(cfg, project, tmp_path):
    cfg.setdefault("effects", {})["host"] = "reaper"
    write_reka(cfg, project, tmp_path / "x.reka", PLUGINS)
    assert cfg["effects"]["host"] == "reaper"


def test_settings_convert_button(qapp, mixer, project, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from core import rpp_import
    from ui.settings_dialog import SettingsDialog

    window, vm, reaper = mixer
    monkeypatch.setattr(rpp_import, "installed_plugins", lambda cfg: list(PLUGINS))
    dialog = SettingsDialog(window._cfg, None, reaper, vm, window, persist=True)
    asked, imported = [], []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *args: asked.append(args[2]) or QMessageBox.StandardButton.Yes)
    dialog.importRequested.connect(imported.append)
    assert dialog.convert_button.text() == "Convertir un projet REAPER…"

    assert dialog.convert_project(str(project), str(tmp_path / "live"))
    assert (tmp_path / "live.reka").is_file()
    assert "live.reka" in dialog.backup_status.text() and dialog.backup_status.objectName() == "hint"
    assert asked and "Micro Live" in asked[0] and "L'importer maintenant" in asked[0]
    assert len(imported) == 1 and imported[0].host == "reka" and imported[0].effect_count == 5

    broken = tmp_path / "casse.rpp"
    broken.write_text("rien", encoding="utf-8")
    assert not dialog.convert_project(str(broken), str(tmp_path / "casse.reka"))
    assert dialog.backup_status.objectName() == "warning"
    assert not (tmp_path / "casse.reka").exists()
    dialog.deleteLater()
