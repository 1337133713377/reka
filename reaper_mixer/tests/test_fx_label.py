"""
Surnom et couleur par plugin (core/fx_label.py) : moteur REKA, Equalizer APO, fichiers
.rekafx / .reka / .rpp, et fenêtre « Surnom et couleur » de la console et de l'écran Pulse.
REAPER est testé dans test_bridge.py, le vrai reka-host dans test_reka_host_native.py.
"""

import base64
import json

from conftest import pump, wait_for
from core.chain_file import ChainFx, clean_fx, read_chain, write_chain
from core.fx_label import MAX_ALIAS, clean_alias, clean_color, label_fields, pack_label, unpack_label
from core.reaper_ctrl import FxInfo, parse_state
from test_reka_host import host_factory  # noqa: F401  (fixture)

VOICE, BLUE = "Ma voix claire", "#3b82f6"


def labels(host, strip):
    return [(fx.label, fx.color) for fx in host.strip_tracks[strip].fx]


# ------------------------------------------------------------------- valeurs
def test_values_are_cleaned():
    assert clean_alias("  Ma\tvoix\n claire\x00 ") == VOICE
    assert clean_alias("é" * 500) == "é" * MAX_ALIAS
    assert clean_alias("\u202eabc") == "abc"                 # sens d'écriture inversé : retiré
    assert [clean_alias(value) for value in (None, 3, ["x"], "", " \n ")] == [""] * 5
    from PySide6.QtGui import Qt
    trap = clean_alias('<img src="\\\\1.2.3.4\\x">')             # une image distante dans une info-bulle
    assert trap.startswith("‹img") and not Qt.mightBeRichText(trap)
    assert clean_color(" #3B82F6 ") == BLUE
    assert [clean_color(value) for value in (None, 3, "", "bleu", "#fff", "#3b82f6; x: y")] == [""] * 6
    assert label_fields("", "nul") == {} and label_fields(VOICE, "") == {"alias": VOICE}


def test_label_in_a_reaper_project():
    for alias, color in ((VOICE, BLUE), ("L'été « 100 % » 🎤", ""), ("", BLUE), ("", "")):
        packed = pack_label(alias, color)
        assert unpack_label(packed) == (alias, color)
        assert packed == "" or set(packed) <= set("0123456789abcdef_")      # rien à échapper
    for broken in (None, "", "_", "zz_zz", "3b82f6", "3b82f6_4", "_ff", "a_b_c"):
        assert unpack_label(broken)[0] == ""
    assert unpack_label("3b82f6_zz") == ("", BLUE)


def test_name_shown():
    fx = FxInfo("VST3: Pro-Q 4 (FabFilter)", True, False)
    assert fx.label == fx.display_name == "Pro-Q 4 (FabFilter)"
    fx = FxInfo("VST3: Pro-Q 4 (introuvable)", False, False, alias=VOICE)
    assert fx.label == f"{VOICE} (introuvable)" and fx.display_name == "Pro-Q 4 (introuvable)"


def test_state_of_an_older_bridge_is_still_read():
    """Le pont installé dans REAPER est remplacé à son prochain démarrage : l'ancien n'envoie pas
    d'étiquette."""
    head, end = ["STATE 1", "TRACK\t0\tMicro\t1\t1"], "END 1"
    old = parse_state("\n".join([*head, "FX\t0\t0\tVST: A\t1\t0\t12", end])).tracks[0].fx[0]
    assert (old.label, old.color, old.latency) == ("A", "", 12)
    new = parse_state("\n".join([*head, f"FX\t0\t0\tVST: A\t1\t0\t12\t{pack_label(VOICE, BLUE)}", end]))
    assert (new.tracks[0].fx[0].label, new.tracks[0].fx[0].color) == (VOICE, BLUE)


# -------------------------------------------------------------------- moteurs
def test_label_follows_the_plugin_with_reka(qapp, cfg, host_factory, tmp_path):  # noqa: F811
    from test_reka_host import _plugin

    cfg.setdefault("vst", {})["extra_dirs"] = [str(tmp_path / "plugins")]
    host = host_factory()
    host.start()
    assert wait_for(qapp, lambda: host.is_connected)
    eq, comp = _plugin(tmp_path, "Pro-Q 4"), _plugin(tmp_path, "Comp", "VST2")
    for name in (f"VST3:{eq}", f"VST3:{eq}", f"VST2:{comp}"):
        host.add_fx(0, name)
    assert wait_for(qapp, lambda: len(host.strip_tracks[0].fx) == 3)
    host.set_fx_label(0, 1, f" {VOICE} ", BLUE.upper())      # un seul des deux Pro-Q
    voice, plain, other = (VOICE, BLUE), ("Pro-Q 4", ""), ("Comp", "")
    assert wait_for(qapp, lambda: labels(host, 0) == [plain, voice, other])
    assert host.strip_tracks[0].fx[1].display_name == "Pro-Q 4"
    host.move_fx(0, 1, 0, 2)
    assert wait_for(qapp, lambda: labels(host, 0) == [plain, other, voice])
    host.move_fx(0, 2, 2, 0, copy=True)
    assert wait_for(qapp, lambda: labels(host, 2) == [voice])
    host.set_fx_label(2, 0, "", BLUE)                        # la copie a la sienne
    assert wait_for(qapp, lambda: labels(host, 2) == [("Pro-Q 4", BLUE)])
    assert labels(host, 0) == [plain, other, voice]

    # Chaîne partagée puis chargée ailleurs
    replies = []
    host.chain_ready.connect(replies.append)
    host.request_chain(0)
    assert wait_for(qapp, lambda: replies)
    write_chain(tmp_path / "voix", replies[0].effects, "reka")
    host.load_chain(3, list(read_chain(tmp_path / "voix.rekafx").effects))
    assert wait_for(qapp, lambda: labels(host, 3) == [plain, other, voice]), host.errors

    # Prochain démarrage : visibles avant même que le moteur réponde, puis renvoyés par lui
    host.close(save_project=True)
    saved = json.loads(host.chains_file.read_text(encoding="utf-8"))["strips"][0]["fx"]
    assert (saved[2]["alias"], saved[2]["color"]) == voice and saved[2]["name"] == "Pro-Q 4"
    again = host_factory(chains_file=host.chains_file)
    assert labels(again, 0) == [plain, other, voice]
    again.start()
    assert wait_for(qapp, lambda: again.is_connected and len(again.launcher.last.strips[0]["fx"]) == 3)
    assert again.launcher.last.strips[0]["fx"][2]["alias"] == VOICE
    assert wait_for(qapp, lambda: labels(again, 0) == [plain, other, voice]) and not again.errors


def test_label_with_equalizer_apo(qapp, cfg, tmp_path):
    from core.apo_ctrl import ApoController, Endpoint
    from test_fx_tools import _dll

    (tmp_path / "apo").mkdir()
    cfg["effects"]["host"] = "apo"
    cfg["apo"]["config_dir"] = str(tmp_path / "apo")
    cfg.setdefault("vst", {})["extra_dirs"] = [str(tmp_path)]
    endpoints = [Endpoint("Voicemeeter Input (VB-Audio Voicemeeter VAIO)",
                          "{aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}", False),
                 Endpoint("Voicemeeter AUX Input (VB-Audio Voicemeeter AUX VAIO)",
                          "{bbbbbbbb-cccc-dddd-eeee-ffffffffffff}", False)]
    host = ApoController(cfg, endpoints=endpoints)
    host.start()
    for name in ("Eq", "Comp"):
        host.add_fx(2, str(_dll(tmp_path / f"{name}.dll")))
    host.set_fx_label(2, 0, VOICE, BLUE)
    host.set_fx_label(2, 9, "Personne", "")                  # index invalide : ignoré
    assert labels(host, 2) == [(VOICE, BLUE), ("Comp", "")]
    host.move_fx(2, 0, 3, 0, copy=True)
    host.move_fx(2, 0, 2, 1)
    host.set_fx_label(3, 0, "Copie", "")
    assert labels(host, 2) == [("Comp", ""), (VOICE, BLUE)] and labels(host, 3) == [("Copie", "")]
    replies = []
    host.chain_ready.connect(replies.append)
    host.request_chain(2)
    assert wait_for(qapp, lambda: replies)
    host.load_chain(3, list(replies[0].effects), replace=True)
    assert labels(host, 3) == labels(host, 2)
    # Dans la config de REKA, jamais dans le fichier d'Equalizer APO
    again = ApoController(json.loads(json.dumps(cfg)), endpoints=endpoints)
    assert labels(again, 2) == [("Comp", ""), (VOICE, BLUE)]
    assert "alias" not in cfg["apo"]["strips"][2]["plugins"][0]
    assert VOICE not in (tmp_path / "apo" / "reka.txt").read_text(encoding="utf-8")


def test_engine_without_labels(qapp, cfg):
    from core.effects import HOST_FLSTUDIO, create_host

    cfg["effects"]["host"] = HOST_FLSTUDIO
    host = create_host(cfg)
    assert not host.can_label_fx
    host.set_fx_label(0, 0, VOICE, BLUE)                     # sans effet, sans erreur


# ------------------------------------------------------------------- fichiers
def test_label_in_a_shared_chain(tmp_path):
    effect = ChainFx("VST3", "Pro-Q 4", "FabFilter", "Pro-Q 4.vst3", alias=VOICE, color=BLUE)
    plain = ChainFx("VST2", "Comp", file="comp.dll")
    write_chain(tmp_path / "voix", [effect, plain], "reka")
    assert read_chain(tmp_path / "voix.rekafx").effects == (effect, plain)
    assert not {"alias", "color"} & set(plain.to_json())     # fichier inchangé sans surnom
    # Fichier d'un inconnu : du texte court et une couleur, rien d'autre
    hostile = clean_fx({**plain.to_json(), "alias": "<b>x</b>\n" * 100, "color": "red; image: url(x)"})
    assert len(hostile.alias) <= MAX_ALIAS and "\n" not in hostile.alias and hostile.color == ""
    hostile = clean_fx({**plain.to_json(), "alias": {"a": 1}, "color": ["#ffffff"]})
    assert hostile.alias == hostile.color == ""


def test_label_kept_when_a_reaper_project_becomes_a_reka(cfg, tmp_path):
    from core.reaper_ctrl import strip_channels
    from core.rpp_import import convert_project
    from test_rpp_import import PLUGINS, make_project

    channels = strip_channels(cfg)
    ident = "{CAFE9A57-0000-4000-8000-000000000001}"
    text = make_project(channels[0], channels[1]).replace("FXID {X}", f"FXID {ident}")
    state = ["  <EXTSTATE", "    <AUTRE", f"      {ident} 1", "    >", "    <REKA_FX",
             f"      {ident.lower()} {pack_label(VOICE, BLUE)}", "      {INCONNU} zz", "      seul", "    >", "  >"]
    head, rest = text.split("\n", 1)
    (tmp_path / "live.rpp").write_text("\n".join([head, *state, rest]), encoding="utf-8")
    effects = convert_project(tmp_path / "live.rpp", cfg, PLUGINS).chains["strips"][0]["fx"]
    assert [(fx["name"], fx.get("alias", ""), fx.get("color", "")) for fx in effects] == [
        ("ReaGate", "", ""), ("Pro-Q 3", VOICE, BLUE), ("Comp voix", "", ""), ("Inconnu", "", "")]


def test_label_in_a_full_backup(cfg, tmp_path):
    from core import backup, config
    from core.reka_host import CHAINS_FILENAME, load_chains_file

    cfg["effects"]["host"] = "reka"
    chains = config.app_data_dir() / CHAINS_FILENAME
    chains.write_text(json.dumps({"format": 1, "strips": [{"enabled": True, "fx": [
        {"format": "VST3", "path": "C:/x/Pro-Q 4.vst3", "name": "Pro-Q 4", "alias": VOICE, "color": BLUE,
         "state": base64.b64encode(b"r").decode()}]}]}))
    cfg["apo"]["strips"] = [{"plugins": [{"path": "C:/x/comp.dll", "enabled": True, "alias": VOICE}]}]
    backup.export_backup(cfg, tmp_path / "tout.reka", chains=chains)
    chains.unlink()
    fresh = config.default_config()
    backup.import_backup(fresh, backup.read_backup(tmp_path / "tout.reka"), keep_previous=False)
    effect = load_chains_file(chains, 1)["strips"][0]["fx"][0]
    assert (effect["name"], effect["alias"], effect["color"]) == ("Pro-Q 4", VOICE, BLUE)
    assert fresh["apo"]["strips"][0]["plugins"][0]["alias"] == VOICE


# ------------------------------------------------------------------ interface
def _answer(monkeypatch, act, accept=True):
    """Remplit la fenêtre « Surnom et couleur » à la place de l'utilisateur."""
    from ui.fx_label_dialog import FxLabelDialog

    def run(dialog):
        act(dialog)
        return int(accept)

    monkeypatch.setattr(FxLabelDialog, "exec", run)


def test_label_chosen_from_the_console(qapp, mixer, monkeypatch):
    window, _vm, reaper = mixer
    strip = window.strips[0]
    names = strip.fx_names()
    pill = strip.fx_list._pills[0]

    def fill(dialog):
        assert dialog.edit.text() == "" and dialog.preview.label == names[0]
        dialog.edit.setText(VOICE)
        dialog.swatches[BLUE].click()
        assert (dialog.preview.label, dialog.preview.color) == (VOICE, BLUE)
        assert dialog.swatches[BLUE].isChecked()

    _answer(monkeypatch, fill)
    pill.run_menu_action("label")
    assert wait_for(qapp, lambda: pill.label == VOICE and pill.color == BLUE)
    assert strip.fx_names() == names and strip.fx_label(0) == VOICE       # le vrai nom ne change pas
    assert pill.toolTip().startswith(f"{VOICE}\n{names[0]} — ")
    assert not pill.grab().isNull()

    # Déplacé sur une autre entrée : la pill de là-bas les porte
    window.move_effect(0, 0, 1, 0)
    other = window.strips[1]
    assert wait_for(qapp, lambda: other.fx_label(0) == VOICE and other.fx_list._pills[0].color == BLUE)
    assert f"« {VOICE} » déplacé" in window.toast.text()

    # Suppression : la question nomme les deux
    asked = []
    from ui import main_window
    monkeypatch.setattr(main_window.QMessageBox, "question", lambda *args: asked.append(args[2]))
    window._remove_effect(1, 0)
    assert f"« {VOICE} » ({names[0]})" in asked[0]

    # Annulé : rien ; tout effacé : le vrai nom revient
    _answer(monkeypatch, lambda dialog: dialog.edit.setText("Autre"), accept=False)
    window.label_effect(1, 0)
    assert other.fx_label(0) == VOICE
    _answer(monkeypatch, lambda dialog: dialog.reset_button.click())
    window.label_effect(1, 0)
    assert wait_for(qapp, lambda: other.fx_label(0) == names[0] and not other.fx_list._pills[0]._color)
    window.label_effect(1, 99)                               # plugin parti : ignoré


def test_chain_changed_while_the_window_is_open(qapp, mixer, monkeypatch):
    window, _vm, reaper = mixer
    names = window.strips[0].fx_names()

    def fill(dialog):
        dialog.edit.setText(VOICE)
        reaper.remove_fx(0, 0)
        assert wait_for(qapp, lambda: window.strips[0].fx_names() == names[1:])

    _answer(monkeypatch, fill)
    window.label_effect(0, 0)
    pump(qapp, 0.1)
    assert window.strips[0].fx_label(0) == names[1] and "non enregistrés" in window.toast.text()


def test_dialog(qapp, monkeypatch):
    from PySide6.QtGui import QColor

    from ui import fx_label_dialog
    from ui.fx_label_dialog import FxLabelDialog

    dialog = FxLabelDialog("Pro-Q 4", VOICE, "#123456")
    assert (dialog.alias, dialog.color) == (VOICE, "#123456")
    assert dialog.custom.color == "#123456" and not any(s.isChecked() for s in dialog.swatches.values())
    dialog.edit.setText("x" * 200)
    assert len(dialog.alias) == MAX_ALIAS
    dialog.edit.setText(" Pro-Q 4 ")                         # le vrai nom n'est pas un surnom
    assert dialog.alias == ""
    monkeypatch.setattr(fx_label_dialog.QColorDialog, "getColor", lambda *_args: QColor())
    dialog.custom.click()                                    # palette annulée
    assert dialog.color == "#123456"
    monkeypatch.setattr(fx_label_dialog.QColorDialog, "getColor", lambda *_args: QColor(1, 2, 3))
    dialog.custom.click()
    assert dialog.color == "#010203"
    dialog.no_color.click()
    assert dialog.color == "" and not dialog.no_color.isEnabled() and dialog.custom.color is None
    dialog.reset()
    assert not dialog.reset_button.isEnabled()
    dialog.deleteLater()


def test_pill_menu_follows_the_engine(qapp):
    from ui.fx_pill import FxPill

    pill = FxPill("Pro-Q 4")
    texts = [action.text() for action in pill.context_menu().actions()]
    assert "Surnom et couleur…" not in texts and "Supprimer" in texts
    pill.set_abilities(True, True, True)
    seen = []
    pill.clicked.connect(lambda: seen.append("open"))
    pill.bypassRequested.connect(lambda on: seen.append(on))
    pill.labelRequested.connect(lambda: seen.append("label"))
    pill.measureRequested.connect(lambda: seen.append("measure"))
    pill.removeRequested.connect(lambda: seen.append("remove"))
    menu = pill.context_menu()
    assert "Surnom et couleur…" in [action.text() for action in menu.actions()]
    for action in menu.actions():
        if not action.isSeparator():
            pill.run_menu_action(action.data())
    assert seen == ["open", False, "label", "measure", "remove"]


def test_label_on_the_pulse_screen(qapp, pulse_cfg, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    from core import pulse_model as pm
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from ui import pulse_widgets as pw
    from ui.fx_pill import FxPill
    from ui.main_window import MainWindow

    window = MainWindow(cfg=pulse_cfg, vm=DemoVoicemeeter(pulse_cfg), reaper=DemoReaper(pulse_cfg),
                        processes=DemoProcesses(), persist=False, apps=DemoAppVolumes())
    window.resize(1500, 900)
    window.show()
    try:
        assert wait_for(qapp, lambda: window.strips[0].fx_names())
        view, name = window.pulse, window.strips[0].fx_names()[0]
        seen = []

        def choose(_parent, items, _pos):
            seen.append([entry.text for entry in items if entry is not None])
            return "label"

        def fill(dialog):
            dialog.edit.setText(VOICE)
            dialog.set_color(BLUE)

        monkeypatch.setattr(pw, "run_menu", choose)
        _answer(monkeypatch, fill)
        view.fx_menu(0, 0, None)
        assert seen[0][0] == name and "Surnom et couleur…" in seen[0]
        assert wait_for(qapp, lambda: window.strips[0].fx_label(0) == VOICE)

        # Ligne du mixage : même pill que la console ; onglet des effets : sa ligne, à sa couleur
        view.show_tab(pm.TAB_FX)
        assert wait_for(qapp, lambda: any(b.property("kind") == "fxrow" and VOICE in b.text()
                                          for b in view.findChildren(QPushButton)))
        row = next(b for b in view.findChildren(QPushButton)
                   if b.property("kind") == "fxrow" and VOICE in b.text())
        assert BLUE in row.styleSheet() and row.toolTip().startswith(f"{VOICE} — {name}\n")
        assert any(pill.label == VOICE and pill.color == BLUE and pill.name == name
                   for pill in view.findChildren(FxPill))
        view.fx_menu(0, 0, None)
        assert seen[1][0] == f"{VOICE} — {name}"
    finally:
        window.close()


def test_chain_window_shows_both_names(qapp):
    from core.chain_file import PRESENT, ChainCheck, ChainFile
    from ui.chain_dialog import ChainDialog

    effects = (ChainFx("VST3", "Pro-Q 4", "FabFilter", alias=VOICE), ChainFx("VST2", "Comp"))
    dialog = ChainDialog(ChainFile("Voix", effects), [ChainCheck(PRESENT)] * 2, "Micro")
    texts = [dialog.list.item(i).text() for i in range(dialog.list.count())]
    assert texts[0].startswith(f"{VOICE}  ·  Pro-Q 4 (FabFilter)") and texts[1].startswith("Comp  ·  VST2")
    dialog.deleteLater()
