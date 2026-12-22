"""Knobs d'envoi d'un canal : renommage sur place, pourcentage pendant un réglage, clic droit = 0 dB."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from conftest import pump

LEFT, RIGHT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
NAMES = ["Monitor", "Mic Out", "Discord", "Obs"]


def send(widget, kind, button=LEFT):
    pos = QPointF(widget.rect().center())
    QApplication.sendEvent(widget, QMouseEvent(kind, pos, widget.mapToGlobal(pos), button, button,
                                               Qt.KeyboardModifier.NoModifier))


def wheel(widget, delta):
    pos = QPointF(widget.rect().center())
    QApplication.sendEvent(widget, QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta), NONE,
                                               Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def edit(label, text):
    """Double-clic sur le nom, puis saisie (sans valider)."""
    send(label, QEvent.Type.MouseButtonDblClick)
    assert label.is_editing() and label._edit.selectedText() == label.text()
    label._edit.clear()
    QTest.keyClicks(label._edit, text)


def names(window):
    return [[label.text() for label in strip.routing_section.labels] for strip in window.strips]


def config_names(window):
    return [route["label"] for route in window._cfg["voicemeeter"]["routing"]]


def test_rename_applies_to_every_strip_and_the_config(qapp, mixer):
    window, _, _ = mixer
    assert names(window) == [NAMES] * len(window.strips)
    label = window.strips[1].routing_section.labels[2]
    edit(label, "  Vocal  ")
    QTest.keyClick(label._edit, Qt.Key.Key_Return)
    assert not label.is_editing()
    expected = ["Monitor", "Mic Out", "Vocal", "Obs"]
    assert names(window) == [expected] * len(window.strips)      # le même bus partout
    assert config_names(window) == expected
    assert [route["bus"] for route in window._cfg["voicemeeter"]["routing"]] == ["A1", "B1", "B2", "A2"]


def test_escape_cancels_and_empty_name_is_refused(qapp, mixer):
    window, _, _ = mixer
    label = window.strips[0].routing_section.labels[0]
    edit(label, "Casque")
    QTest.keyClick(label._edit, Qt.Key.Key_Escape)
    assert not label.is_editing() and label.text() == "Monitor"
    for blank in ("", "   "):
        edit(label, blank)
        QTest.keyClick(label._edit, Qt.Key.Key_Return)
        assert not label.is_editing() and label.text() == "Monitor"
    assert config_names(window) == NAMES


@pytest.mark.parametrize("target", ["fader", "routing_section", "name"])
def test_click_elsewhere_validates(qapp, mixer, target):
    """Même sur un élément qui ne prend pas le focus (fader, fond du panneau)."""
    window, _, _ = mixer
    label = window.strips[0].routing_section.labels[3]
    edit(label, "Stream")
    send(label._edit, QEvent.Type.MouseButtonPress)              # dans le champ : on continue
    assert label.is_editing()
    send(getattr(window.strips[1], target), QEvent.Type.MouseButtonPress)
    send(getattr(window.strips[1], target), QEvent.Type.MouseButtonRelease)
    assert not label.is_editing()
    assert config_names(window)[3] == "Stream"


def test_strip_name_follows_the_same_rules(qapp, mixer):
    window, _, _ = mixer
    name = window.strips[1].name
    old = name.text()
    edit(name, "Voix")
    QTest.keyClick(name._edit, Qt.Key.Key_Escape)
    assert not name.is_editing() and name.text() == old == window._cfg["ui"]["strip_names"][1]
    edit(name, "Spotify")
    send(window.strips[0].fader, QEvent.Type.MouseButtonPress)
    send(window.strips[0].fader, QEvent.Type.MouseButtonRelease)
    assert not name.is_editing() and window._cfg["ui"]["strip_names"][1] == "Spotify"


def test_names_and_values_survive_a_restart(qapp, appdata):
    from core import config
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from core.media import DemoMedia
    from ui.main_window import MainWindow

    def open_window():
        cfg = config.load_config()
        vm = DemoVoicemeeter(cfg)
        window = MainWindow(cfg=cfg, vm=vm, reaper=DemoReaper(cfg), processes=DemoProcesses(), persist=True,
                            apps=DemoAppVolumes(), media=DemoMedia())
        window.show()
        pump(qapp, 0.1)
        return window, vm

    window, _ = open_window()
    label = window.strips[0].routing_section.labels[1]
    edit(label, "Micro")
    QTest.keyClick(label._edit, Qt.Key.Key_Return)
    assert config.load_config()["voicemeeter"]["routing"][1] == {"label": "Micro", "bus": "B1"}   # tout de suite
    window.strips[2].knobs[1]._user_set(-4.0)
    pump(qapp, 0.1)
    window.close()

    window, vm = open_window()
    assert names(window) == [["Monitor", "Micro", "Discord", "Obs"]] * len(window.strips)
    assert vm._strips[2].sends[1] == -4.0 and window.strips[2].knobs[1].value() == -4.0
    window.close()


def test_rename_does_not_touch_the_default_routing(qapp, cfg):
    """Config sans section « routing » : les noms par défaut du programme restent intacts."""
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from core.media import DemoMedia
    from core.voicemeeter_ctrl import DEFAULT_ROUTING
    from ui.main_window import MainWindow

    del cfg["voicemeeter"]["routing"]
    window = MainWindow(cfg=cfg, vm=DemoVoicemeeter(cfg), reaper=DemoReaper(cfg), processes=DemoProcesses(),
                        persist=False, apps=DemoAppVolumes(), media=DemoMedia())
    window.strips[0].routeRenamed.emit(0, "Casque")
    assert config_names(window)[0] == "Casque" and DEFAULT_ROUTING[0]["label"] == "Monitor"
    window.close()


def test_rename_reaches_the_pulse_outputs(qapp, mixer):
    window, _, _ = mixer
    window.set_view("pulse")
    pump(qapp, 0.1)
    window.set_view("console")
    window.strips[0].routeRenamed.emit(3, "Stream")
    assert [output.label for output in window.pulse.ctx.outputs] == ["Monitor", "Mic Out", "Discord", "Stream"]


def test_long_name_keeps_the_layout(qapp, mixer):
    window, _, _ = mixer
    grid = window.strips[0].routing_section
    before = [knob.geometry() for knob in grid.knobs], window.strips[0].size()
    grid.set_name(0, "WWWWWWWWWWWWWWWW")
    pump(qapp, 0.05)
    assert ([knob.geometry() for knob in grid.knobs], window.strips[0].size()) == before
    assert "WWWWWWWWWWWWWWWW" in grid.labels[0]._label.toolTip()     # nom complet au survol


def test_percentage_replaces_the_name_while_adjusting(qapp, mixer, monkeypatch):
    window, vm, _ = mixer
    grid = window.strips[1].routing_section
    knob, label = grid.knobs[0], grid.labels[0]
    assert knob.percent() == 85                                   # 0 dB
    label._timer.setInterval(60)
    wheel(knob, -120 * 12)
    assert vm._strips[1].sends[0] == -6.0
    assert label._label.text() == f"{knob.percent()} %" and label.text() == "Monitor"
    assert f"-6.0 dB ({knob.percent()} %)" in knob.toolTip()
    pump(qapp, 0.15)
    assert label._label.text() == "Monitor"
    knob._user_set(-60.0)
    assert knob.percent() == 0
    knob._user_set(12.0)
    assert knob.percent() == 100


def test_right_click_resets_the_send_without_toggling(qapp, mixer):
    window, vm, _ = mixer
    strip = window.strips[1]
    knob, active = strip.knobs[1], strip.knobs[1].isActive()
    wheel(knob, 120 * 4)
    pump(qapp, 0.05)
    stale = window._params
    assert vm._strips[1].sends[1] == knob.value() != 0.0
    send(knob, QEvent.Type.MouseButtonPress, RIGHT)
    send(knob, QEvent.Type.MouseButtonRelease, RIGHT)
    window._on_params(stale)                                      # relecture antérieure : ignorée
    assert vm._strips[1].sends[1] == 0.0 and knob.value() == 0.0
    assert knob.isActive() == active == vm._strips[1].routes[1]
    # Casque : le double-clic suffit, un clic droit ne change pas le volume
    window.master.knob._user_set(-20.0)
    send(window.master.knob, QEvent.Type.MouseButtonPress, RIGHT)
    assert vm._headphone == -20.0


def test_banana_knobs_stay_switches(qapp):
    from ui.knob_grid import KnobGrid

    grid = KnobGrid(NAMES, 28, adjustable=False)
    values = []
    grid.valueChanged.connect(lambda *args: values.append(args))
    send(grid.knobs[0], QEvent.Type.MouseButtonPress, RIGHT)
    wheel(grid.knobs[0], -120)
    assert values == []
