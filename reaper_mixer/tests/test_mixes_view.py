"""Vue « Mixes » (façon Elgato Wave Link) : colonnes des sources, panneau des mix,
choix de la vue au démarrage, et lecture des bus côté Voicemeeter."""

import sys
import types

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from conftest import pump


# --------------------------------------------------------------------------- #
# Réglages de la vue
# --------------------------------------------------------------------------- #
def test_view_helpers():
    from ui import interfaces

    assert interfaces.view({}) == interfaces.CONSOLE
    assert interfaces.view({"view": "mixes"}) == interfaces.MIXES
    assert interfaces.view({"view": "nimporte"}) == interfaces.CONSOLE
    assert interfaces.should_ask_view({})                       # jamais choisie
    assert not interfaces.should_ask_view({"view": "console"})
    assert interfaces.should_ask_view({"view": "mixes", "ask_view_on_start": True})
    assert interfaces.shown_mixes({}, 4) == [0, 1, 2, 3]
    assert interfaces.shown_mixes({"mixes_shown": [3, 1, 9, "x", 1]}, 4) == [1, 3]
    assert interfaces.shown_mixes({"mixes_shown": [9]}, 4) == [0, 1, 2, 3]


def test_mix_helpers():
    from core.voicemeeter_ctrl import SILENCE_DB, StripParams
    from ui.mixes_view import card_width, mix_infos, mix_levels

    mixes = mix_infos(["Monitor", "Mic Out", "Discord", "Obs"], ("A1", "B1", "B2", "A2"))
    assert [m.glyph for m in mixes] == ["headphones", "mic", "chat", "broadcast"]
    assert [m.bus for m in mixes] == ["A1", "B1", "B2", "A2"]
    assert mix_infos(["Sortie"], ("B3",))[0].glyph == "cable"
    assert card_width(4, True) > card_width(4, False)
    params = StripParams(0.0, False, (True, False), (-6.0, 0.0))
    assert mix_levels((-10.0, -12.0), params, 0, True) == (-16.0, -18.0)
    assert mix_levels((-10.0, -12.0), params, 1, True) == (SILENCE_DB, SILENCE_DB)   # pas routée
    assert mix_levels((-10.0, -12.0), params, 0, False) == (-10.0, -12.0)            # Banana


# --------------------------------------------------------------------------- #
# Vue dans la console (démo)
# --------------------------------------------------------------------------- #
def test_mixes_view_in_demo(qapp, mixer):
    from ui import interfaces
    from ui.fader import FADER_MIN_DB

    window, vm, _reaper = mixer
    assert window.view() == interfaces.CONSOLE and window.mixes is None
    window.set_view(interfaces.MIXES)
    pump(qapp, 0.3)
    view = window.mixes
    assert window.view() == interfaces.MIXES and window._cfg["ui"]["view"] == interfaces.MIXES
    assert view.isVisible() and not window.console_area.isVisible()
    assert len(view.cards) == len(window.strips)
    assert window.master.view_switch.view() == interfaces.MIXES
    assert [card.strip_name() for card in view.cards] == [s.strip_name() for s in window.strips]
    assert len(view.panel.faders) == len(window._route_labels)

    # Paramètres de la démo : micro coupé et envoyé partout, le reste vers le casque à 0 dB
    mic, music = view.cards[0], view.cards[1]
    assert mic.mute.isChecked() and all(b.isChecked() for b in mic.route_buttons.values())
    assert music.route_buttons[0].isChecked() and not music.route_buttons[1].isChecked()
    assert music.faders[1].value() == pytest.approx(-18.0)
    # Niveaux : le mix casque de la musique bouge, ses mix non routés restent muets
    assert music.vus[0]._shown[0] > FADER_MIN_DB and music.vus[1]._shown[0] <= FADER_MIN_DB
    assert view.panel.vus[0]._shown[0] > FADER_MIN_DB

    # Curseur d'un mix → niveau d'envoi ; bouton → routing ; Muet → strip
    music.faders[0]._user_set(-6.0)
    music.route_buttons[2].click()
    music.mute.click()
    pump(qapp, 0.1)
    strip = vm._strips[1]
    assert strip.sends[0] == pytest.approx(-6.0) and strip.routes[2] and strip.mute
    assert window.strips[1].mute.isChecked()            # la console suit (cachée)

    # Curseurs liés : les autres mix bougent du même écart (bornés)
    assert music.link is not None and not music.is_linked()
    music.link.click()
    assert window._cfg["ui"]["mix_links"][1] is True
    before = vm._strips[1].sends
    music.faders[0]._user_set(-10.0)                    # -6 → -10 : -4 dB pour tous
    pump(qapp, 0.1)
    after = vm._strips[1].sends
    assert after[0] == pytest.approx(-10.0)
    assert after[1] == pytest.approx(before[1] - 4.0) and after[3] == pytest.approx(before[3] - 4.0)

    # Panneau des mix → volume et Muet de chaque bus (A1 = knob Casque du Master)
    view.panel.faders[1]._user_set(-12.0)
    view.panel.mutes[2].click()
    view.panel.faders[0]._user_set(-3.0)
    pump(qapp, 0.1)
    assert vm._bus_gains["B1"] == pytest.approx(-12.0) and vm._bus_mutes["B2"]
    assert vm._headphone == pytest.approx(-3.0)
    assert window.master.knob.value() == pytest.approx(-3.0)
    assert view.panel.mutes[2].isChecked() and view.panel.faders[2]._muted

    # Renommage depuis une colonne : toutes les vues suivent
    music.renamed.emit(1, "Spotify")
    pump(qapp, 0.05)
    assert window.strips[1].strip_name() == "Spotify"

    # Retour à la console par l'interrupteur du Master
    switch = window.master.view_switch
    QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=QPoint(4, switch.height() // 2))
    pump(qapp, 0.1)
    assert window.view() == interfaces.CONSOLE and window.console_area.isVisible()
    assert not window.mixes.isVisible()


def test_mixes_view_follows_settings(qapp, mixer):
    from ui import interfaces
    from ui.settings_dialog import SettingsDialog

    window, vm, reaper = mixer
    dialog = SettingsDialog(window._cfg, None, reaper, vm, window, persist=False)
    dialog.appearanceChanged.connect(window.apply_appearance)
    assert not dialog.mixes_row.isEnabled()
    dialog.view_choice.setCurrentIndex(dialog.view_choice.findData(interfaces.MIXES))
    pump(qapp, 0.2)
    assert window.view() == interfaces.MIXES and dialog.mixes_row.isEnabled()
    first = window.mixes

    # Mix affichés : Discord masqué → la vue est refaite avec trois mix
    dialog.mix_checks[2].setChecked(False)
    pump(qapp, 0.2)
    assert window._cfg["ui"]["mixes_shown"] == [0, 1, 3]
    assert window.mixes is not first
    assert [m.route for m in window.mixes.mixes] == [0, 1, 3]
    assert set(window.mixes.cards[0].faders) == {0, 1, 3}
    # Il en reste toujours au moins un
    for check in dialog.mix_checks:
        check.setChecked(False)
    assert window._cfg["ui"]["mixes_shown"] == [3]
    dialog.mix_checks[0].setChecked(True)
    dialog.mix_checks[1].setChecked(True)
    dialog.mix_checks[2].setChecked(True)
    assert window._cfg["ui"]["mixes_shown"] == []           # tous : liste vide

    dialog.ask_view.setChecked(True)
    assert window._cfg["ui"]["ask_view_on_start"] is True
    dialog.close()


def test_mixes_view_styles(qapp, mixer):
    """Chaque style d'interface dessine la vue Mixes (couleurs, décor, densité)."""
    from ui import interfaces, styles

    window, _vm, _reaper = mixer
    window.set_view(interfaces.MIXES)
    ui_cfg = window._cfg.setdefault("ui", {})
    for key in interfaces.INTERFACES:
        interfaces.apply_interface(ui_cfg, key)
        window.apply_appearance()
        pump(qapp, 0.02)
        assert styles.INTERFACE.key == key and not window.mixes.grab().isNull()
        assert window.mixes.isVisible()


def test_mixes_view_banana(qapp, cfg):
    """Banana (sans niveaux d'envoi) : un seul curseur par source, les mix en boutons."""
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from core.media import DemoMedia
    from ui import interfaces
    from ui.main_window import MainWindow

    cfg["voicemeeter"]["kind"] = "banana"
    cfg.setdefault("ui", {})["view"] = interfaces.MIXES
    vm, reaper = DemoVoicemeeter(cfg), DemoReaper(cfg)
    window = MainWindow(cfg=cfg, vm=vm, reaper=reaper, processes=DemoProcesses(), persist=False,
                        apps=DemoAppVolumes(), media=DemoMedia())
    window.show()
    pump(qapp, 0.2)
    try:
        assert window.view() == interfaces.MIXES and window.mixes.isVisible()
        card = window.mixes.cards[1]
        assert set(card.faders) == {-1} and card.link is None and card.gain_knob is None
        assert len(card.route_buttons) == len(window.mixes.mixes)
        card.faders[-1]._user_set(-7.5)
        card.route_buttons[1].click()
        pump(qapp, 0.1)
        assert vm._strips[1].gain == pytest.approx(-7.5) and vm._strips[1].routes[1]
        assert window.strips[1].fader.value() == pytest.approx(-7.5)
    finally:
        window.close()


# --------------------------------------------------------------------------- #
# Choix de la vue au démarrage
# --------------------------------------------------------------------------- #
def test_view_dialog(qapp, cfg):
    from ui import interfaces
    from ui.view_dialog import ViewDialog

    dialog = ViewDialog(cfg, first_run=True)
    assert set(dialog.cards) == set(interfaces.VIEWS)
    assert all(card.has_preview() for card in dialog.cards.values())
    assert dialog.cards[interfaces.CONSOLE].isChecked()
    dialog.cards[interfaces.MIXES].click()
    dialog.ask_again.setChecked(True)
    dialog.accept()
    assert cfg["ui"]["view"] == interfaces.MIXES and cfg["ui"]["ask_view_on_start"] is True
    assert interfaces.should_ask_view(cfg["ui"])

    # Double-clic sur une vue : choisie et validée
    dialog = ViewDialog(cfg, previews=False)
    assert dialog.cards[interfaces.MIXES].isChecked() and dialog.ask_again.isChecked()
    dialog.show()
    QTest.mouseDClick(dialog.cards[interfaces.CONSOLE], Qt.MouseButton.LeftButton)
    assert dialog.result() == dialog.DialogCode.Accepted
    assert cfg["ui"]["view"] == interfaces.CONSOLE

    # Fermée sans choisir au premier lancement : console, et on ne redemande plus
    fresh = {"ui": {}}
    ViewDialog(fresh, first_run=True, previews=False).reject()
    assert fresh["ui"]["view"] == interfaces.CONSOLE
    assert not interfaces.should_ask_view(fresh["ui"])


def test_view_dialog_banana_preview(qapp, cfg):
    from ui import interface_preview, interfaces
    from ui.view_dialog import BANANA_NOTE, ViewDialog

    cfg["voicemeeter"]["kind"] = "banana"
    dialog = ViewDialog(cfg, previews=False)
    assert dialog.cards[interfaces.MIXES].description.endswith(BANANA_NOTE)
    for view in interfaces.VIEWS:
        for sends in (True, False):
            assert not interface_preview.render_view(cfg["ui"], view, sends).isNull()


def test_view_flag(appdata):
    import main

    assert main.parse_args(["REKA", "--view", "mixes"]).view == "mixes"
    assert main.parse_args(["REKA"]).view is None
    with pytest.raises(SystemExit):
        main.parse_args(["REKA", "--view", "autre"])


# --------------------------------------------------------------------------- #
# Moteurs : bus des mix
# --------------------------------------------------------------------------- #
def test_demo_bus_levels(qapp, cfg):
    from core.demo import DemoVoicemeeter

    vm = DemoVoicemeeter(cfg)
    params = []
    vm.params_changed.connect(params.append)
    vm.start_polling()
    try:
        assert vm.route_buses == ("A1", "B1", "B2", "A2")
        assert len(params[-1].buses) == 4
        levels = vm.levels_at(1.0)
        assert len(levels.buses) == 4
        assert levels.buses[0][0] > -100                 # casque : toutes les sources y vont
        vm.set_bus_mute(0, True)
        assert vm.levels_at(1.0).buses[0][0] <= -100 and params[-1].buses[0].mute
        vm.set_bus_gain(1, -20.0)
        assert params[-1].buses[1].gain == -20.0
        vm.set_bus_gain(0, -4.0)                          # A1 = bus du casque
        assert params[-1].headphone_gain == -4.0 and params[-1].buses[0].gain == -4.0
        assert params[-1].to_state()["buses"][1] == {"gain": -20.0, "mute": False}
    finally:
        vm.close()


def test_voicemeeter_controller_buses(qapp, cfg, monkeypatch):
    from core.voicemeeter_ctrl import VoicemeeterController
    from test_logic import FakeRemote

    remote = FakeRemote()
    remote.fail_login = 0
    remote.params.update({"Bus[5].Gain": -12.0, "Bus[6].Mute": 1.0, "Bus[1].Gain": -1.5})
    fake = types.ModuleType("voicemeeterlib")
    fake.api = lambda kind, **kwargs: remote
    monkeypatch.setitem(sys.modules, "voicemeeterlib", fake)

    vm = VoicemeeterController(cfg)
    assert vm.route_buses == ("A1", "B1", "B2", "A2")
    params = []
    vm.params_changed.connect(params.append)
    vm.login()
    vm.start_polling()
    pump(qapp, 0.3)
    buses = params[-1].buses
    assert [b.gain for b in buses] == [-3.0, -12.0, 0.0, -1.5]      # A1 = Bus[0], B1 = Bus[5]…
    assert [b.mute for b in buses] == [False, False, True, False]
    vm.set_bus_gain(1, -6.0)
    vm.set_bus_mute(3, True)
    vm.apply_state({"buses": [{"gain": -2.0, "mute": False}]})
    pump(qapp, 0.2)
    sets = dict(remote.sets)
    assert sets["Bus[5].Gain"] == -6.0 and sets["Bus[1].Mute"] == 1.0
    assert sets["Bus[0].Gain"] == -2.0
    vm.close()
