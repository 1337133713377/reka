"""Écran principal : console REKA ou écran Pulse — choix au lancement et bascule à chaud."""

from __future__ import annotations

import pytest

from conftest import pump
from ui import interfaces


# --------------------------------------------------------------------------- #
# Règles du choix
# --------------------------------------------------------------------------- #
def test_view_defaults_to_the_console_and_ignores_unknown_values():
    assert interfaces.view({}) == interfaces.CONSOLE
    assert interfaces.view({"view": "pulse"}) == interfaces.PULSE
    assert interfaces.view({"view": "wavelink"}) == interfaces.CONSOLE


def test_question_is_asked_until_a_view_is_chosen_then_only_on_request():
    assert interfaces.should_ask_view({})                                  # jamais choisi
    assert interfaces.should_ask_view({"view": "autre"})
    assert not interfaces.should_ask_view({"view": "console", "ask_view_on_start": False})
    assert interfaces.should_ask_view({"view": "pulse", "ask_view_on_start": True})


def test_default_config_does_not_choose_for_the_user(cfg):
    assert "view" not in cfg["ui"]                                          # la question sera posée
    assert cfg["ui"]["ask_view_on_start"] is False


# --------------------------------------------------------------------------- #
# Dialogue du lancement
# --------------------------------------------------------------------------- #
def test_view_dialog_stores_the_chosen_screen(qapp, cfg):
    from ui.view_dialog import ViewDialog

    dialog = ViewDialog(cfg)
    assert dialog.chosen == interfaces.CONSOLE
    assert set(dialog.view_radios) == set(interfaces.VIEWS)
    dialog.view_radios[interfaces.PULSE].setChecked(True)
    dialog.ask_check.setChecked(True)
    dialog.continue_button.click()
    assert cfg["ui"]["view"] == interfaces.PULSE
    assert cfg["ui"]["ask_view_on_start"] is True
    assert not interfaces.should_ask_view({**cfg["ui"], "ask_view_on_start": False})


def test_closing_the_view_dialog_keeps_the_current_screen(qapp, cfg):
    from ui.view_dialog import ViewDialog

    dialog = ViewDialog(cfg)
    dialog.view_radios[interfaces.PULSE].setChecked(True)
    dialog.reject()                                                         # croix : rien de choisi
    assert cfg["ui"]["view"] == interfaces.CONSOLE
    assert not interfaces.should_ask_view(cfg["ui"])                        # plus redemandé


def test_choose_view_follows_the_command_line_and_the_option(qapp, cfg, monkeypatch):
    import main
    from ui import view_dialog

    asked = []

    class FakeDialog:
        def __init__(self, cfg):
            asked.append(cfg)
            cfg["ui"]["view"] = interfaces.PULSE

        def exec(self):
            return 1

    monkeypatch.setattr(view_dialog, "ViewDialog", FakeDialog)
    assert main.choose_view(cfg, None, ask=False) == interfaces.CONSOLE    # relance : pas de question
    assert not asked
    assert main.choose_view(cfg, None) == interfaces.PULSE                  # premier choix : question
    assert len(asked) == 1
    assert main.choose_view(cfg, None) == interfaces.PULSE                  # déjà choisi : pas de question
    assert len(asked) == 1
    assert main.choose_view(cfg, "console") == interfaces.CONSOLE          # --view console
    assert len(asked) == 1


def test_view_option_is_parsed():
    import main

    assert main.parse_args(["REKA", "--view", "pulse"]).view == "pulse"
    assert main.parse_args(["REKA"]).view is None
    with pytest.raises(SystemExit):
        main.parse_args(["REKA", "--view", "wavelink"])


# --------------------------------------------------------------------------- #
# Bascule à chaud dans la fenêtre
# --------------------------------------------------------------------------- #
def test_master_button_opens_pulse_and_pulse_settings_bring_the_console_back(mixer, qapp):
    window, vm, _reaper = mixer
    assert window.view() == interfaces.CONSOLE and window.pulse is None
    assert window.views.currentWidget() is window.background
    window.master.pulse_button.click()
    pump(qapp, 0.2)
    assert window.view() == interfaces.PULSE
    assert window.views.currentWidget() is window.pulse
    assert window._cfg["ui"]["view"] == interfaces.PULSE
    assert len(window.pulse.patch.rows) == len(window.strips)

    pulse = window.pulse
    vm.set_gain(0, -12.0)                      # la console continue de suivre le moteur derrière
    pump(qapp, 0.2)
    choice = pulse.settings.view_choice
    assert choice.currentData() == interfaces.PULSE
    choice.setCurrentIndex(choice.findData(interfaces.CONSOLE))
    choice.activated.emit(choice.currentIndex())
    pump(qapp, 0.2)
    assert choice.currentData() == interfaces.PULSE          # prête pour le prochain passage sur Pulse
    assert window.view() == interfaces.CONSOLE
    assert window.views.currentWidget() is window.background
    assert window._cfg["ui"]["view"] == interfaces.CONSOLE
    assert window.strips[0].fader.value() == pytest.approx(-12.0, abs=0.1)

    window.master.pulse_button.click()         # retour sur Pulse : la même vue, pas une copie
    pump(qapp, 0.1)
    assert window.pulse is pulse and window.views.currentWidget() is pulse


def test_ask_on_start_option_from_the_pulse_settings(mixer, qapp):
    window, _vm, _reaper = mixer
    window.set_view(interfaces.PULSE)
    pump(qapp, 0.1)
    window.pulse.settings.ask_view_check.setChecked(True)
    assert window._cfg["ui"]["ask_view_on_start"] is True
    assert interfaces.should_ask_view(window._cfg["ui"])
    window.pulse.settings.ask_view_check.setChecked(False)
    assert window._cfg["ui"]["ask_view_on_start"] is False


def test_toasts_are_mirrored_in_the_pulse_journal(mixer, qapp):
    window, _vm, _reaper = mixer
    window.set_view(interfaces.PULSE)
    pump(qapp, 0.1)
    window.toast.show_message("Projet enregistré")
    pump(qapp, 0.05)
    assert any("Projet enregistré" in line for line in window.pulse.log_model.lines())


def test_console_settings_choose_the_main_screen(mixer, qapp):
    """⚙ → Interface → Écran principal : la fenêtre bascule tout de suite, dans les deux sens."""
    from ui.settings_dialog import SettingsDialog

    window, vm, reaper = mixer
    dialog = SettingsDialog(window._cfg, window._processes, reaper, vm, window, persist=False)
    dialog.viewChanged.connect(window.set_view)
    dialog.show_tab("Interface")
    assert dialog.view_radios[interfaces.CONSOLE].isChecked()
    assert not dialog.ask_view.isChecked()

    dialog.view_radios[interfaces.PULSE].click()
    pump(qapp, 0.2)
    assert window.view() == interfaces.PULSE
    assert window.views.currentWidget() is window.pulse
    assert window._cfg["ui"]["view"] == interfaces.PULSE

    dialog.ask_view.setChecked(True)
    assert window._cfg["ui"]["ask_view_on_start"] is True

    dialog.view_radios[interfaces.CONSOLE].click()
    pump(qapp, 0.2)
    assert window.view() == interfaces.CONSOLE
    assert window.views.currentWidget() is window.background
    dialog.close()


def test_console_settings_show_the_current_screen(pulse_cfg, qapp):
    """Ouvertes depuis l'écran Pulse (Réglages détaillés), les réglages cochent « Écran Pulse »."""
    from core.demo import DemoReaper, DemoVoicemeeter
    from ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(pulse_cfg, None, DemoReaper(pulse_cfg), DemoVoicemeeter(pulse_cfg), persist=False)
    assert dialog.view_radios[interfaces.PULSE].isChecked()
    assert set(dialog.view_radios) == set(interfaces.VIEWS)
    dialog.close()


def test_main_window_wires_the_settings_choice(mixer, qapp, monkeypatch):
    """open_settings relie le choix d'écran des réglages à la fenêtre."""
    from ui import main_window

    window, _vm, _reaper = mixer

    def fake_exec(dialog):
        dialog.view_radios[interfaces.PULSE].click()
        return 1

    monkeypatch.setattr(main_window.SettingsDialog, "exec", fake_exec)
    window.open_settings()
    pump(qapp, 0.2)
    assert window.view() == interfaces.PULSE
    assert window.views.currentWidget() is window.pulse
