"""L'écran Pulse (repris de VoiceConnector) dans la fenêtre de REKA, en démo (Voicemeeter simulé).

On agit comme l'utilisateur (clics, glisser sur le patchbay, presets, menus) et on vérifie ce que
le moteur en retient : un écran qui ne commande rien serait le pire des bugs."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from conftest import pump  # noqa: E402
from core import config  # noqa: E402
from core import pulse_model as pm  # noqa: E402
from ui import interfaces  # noqa: E402
from ui import pulse_settings  # noqa: E402
from ui import pulse_widgets as pw  # noqa: E402


@pytest.fixture
def pulse(qapp, pulse_cfg):
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from ui.main_window import MainWindow

    vm, reaper = DemoVoicemeeter(pulse_cfg), DemoReaper(pulse_cfg)
    window = MainWindow(cfg=pulse_cfg, vm=vm, reaper=reaper, processes=DemoProcesses(), persist=False,
                        apps=DemoAppVolumes())
    window.resize(1500, 900)
    window.show()
    pump(qapp, 0.3)
    yield window.pulse, window, vm
    window.close()


def strip_of(vm, index):
    return vm._strips[index]


# --------------------------------------------------------------------------- #
# Construction et onglets
# --------------------------------------------------------------------------- #
def test_pulse_is_the_central_widget_and_settings_is_a_tab(pulse):
    view, window, _vm = pulse
    assert window.centralWidget() is window.views and window.views.currentWidget() is view
    assert window.view() == "pulse"
    assert view.pages[pm.TAB_SETTINGS] is view.settings
    assert "console" not in view.pages                  # la console d'origine n'a plus d'onglet
    assert list(view.pages) == [pm.TAB_PATCH, pm.TAB_FX, pm.TAB_SETTINGS]    # plus de mixeur ni de matrice
    assert not any(hasattr(view, name) for name in ("dash", "mixer", "matrix"))
    assert not window.background.isVisible()            # la console tourne derrière, sans être affichée


def test_console_view_keeps_the_original_window(qapp, cfg):
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from ui.main_window import MainWindow

    window = MainWindow(cfg=cfg, vm=DemoVoicemeeter(cfg), reaper=DemoReaper(cfg), processes=DemoProcesses(),
                        persist=False, apps=DemoAppVolumes())
    assert window.pulse is None
    assert window.views.currentWidget() is window.background
    window.close()


def test_every_tab_shows_and_is_remembered(pulse, qapp):
    view, window, _vm = pulse
    for tab, _label in pm.TABS:
        view.show_tab(tab)
        pump(qapp, 0.05)
        assert view.current_tab() == tab
        assert view.stack.currentWidget() is view.pages[tab]
        assert not view.grab().isNull()
    assert window._cfg["pulse"]["tab"] == pm.TAB_SETTINGS


def test_unknown_or_removed_tab_falls_back_to_the_patchbay(pulse):
    view, _window, _vm = pulse
    for old in ("n'importe quoi", "dash", "mix", "matrix"):      # y compris les onglets d'une ancienne config
        view.show_tab(old)
        assert view.current_tab() == pm.TAB_PATCH


def test_hidden_console_still_drives_the_engine(pulse, qapp):
    _view, window, vm = pulse
    pump(qapp, 0.1)
    assert window.strips
    window.strips[0].mute.setChecked(not strip_of(vm, 0).mute)
    pump(qapp, 0.1)
    assert strip_of(vm, 0).mute == window.strips[0].mute.isChecked()


def test_patchbay_has_one_row_per_strip(pulse):
    view, window, _vm = pulse
    count = len(window.strips)
    assert count > 0
    assert len(view.patch.rows) == count
    assert view.patch.patch.geo.inputs == count
    assert len(view.settings._name_edits) == count


# --------------------------------------------------------------------------- #
# Commandes
# --------------------------------------------------------------------------- #
def test_mute_button_reaches_the_engine(pulse, qapp):
    view, _window, vm = pulse
    before = strip_of(vm, 1).mute
    view.patch.rows[1].controls.mute.click()
    pump(qapp, 0.1)
    assert strip_of(vm, 1).mute is (not before)
    assert view.patch.rows[1].controls.mute.isChecked() is (not before)
    view.patch.rows[1].controls.mute.click()
    pump(qapp, 0.1)
    assert strip_of(vm, 1).mute is before


def test_fader_sets_the_gain_and_engine_changes_move_the_fader(pulse, qapp):
    """Le fader de la ligne est celui de la console (glisser, molette, double-clic : 0 dB)."""
    from ui.fader import Fader

    view, _window, vm = pulse
    controls = view.patch.rows[0].controls
    assert isinstance(controls.fader, Fader) and controls.fader.horizontal
    controls.fader._user_set(-12.0)                                     # même chemin qu'un geste
    pump(qapp, 0.1)
    assert strip_of(vm, 0).gain == pytest.approx(-12.0, abs=0.2)
    vm.set_gain(0, -3.0)
    pump(qapp, 0.1)
    assert controls.fader.value() == pytest.approx(-3.0, abs=0.2)
    assert controls.value_label.text().startswith("-3.0<span")


def test_engine_sync_does_not_send_commands_back(pulse, qapp):
    view, _window, vm = pulse
    sent = []
    original = vm.set_gain
    vm.set_gain = lambda *args, **kwargs: (sent.append(args), original(*args, **kwargs))[1]
    view.on_params(view._params)
    pump(qapp, 0.1)
    assert sent == []


def test_inspector_route_buttons_and_cables_agree(pulse, qapp):
    view, _window, vm = pulse
    assert view.ctx.routing and view.ctx.outputs
    view.patch.select(0)
    button = view.patch.inspector._routes[0]
    before = bool(strip_of(vm, 0).routes[0])
    button.click()
    pump(qapp, 0.1)
    assert bool(strip_of(vm, 0).routes[0]) is (not before)
    assert ((0, 0) in view.patch.patch.routes()) is (not before)       # le câble apparaît (ou disparaît) sur le patchbay
    view.set_route(0, 0, before)
    pump(qapp, 0.1)
    assert button.isChecked() is before


def test_solo_mutes_the_others(pulse, qapp):
    view, window, vm = pulse
    before = [strip_of(vm, i).mute for i in range(len(window.strips))]
    view.patch.rows[2].controls.solo.click()
    pump(qapp, 0.1)
    assert view.is_solo(2) and view.patch.rows[2].controls.solo.isChecked()
    assert [strip_of(vm, i).mute for i in range(len(window.strips))] == [i != 2 for i in range(len(window.strips))]
    view.patch.rows[2].controls.solo.click()
    pump(qapp, 0.1)
    assert not view.is_solo(2)
    assert [strip_of(vm, i).mute for i in range(len(window.strips))] == before    # muets d'avant le solo


def test_headphone_slider_drives_the_engine(pulse, qapp):
    view, _window, vm = pulse
    master = view.patch.master.controls
    master.fader._user_set(-9.0)
    pump(qapp, 0.1)
    assert vm._headphone == pytest.approx(-9.0, abs=0.2)


# --------------------------------------------------------------------------- #
# Lignes façon Cantabile : VST, VU-mètre, égaliseur du casque
# --------------------------------------------------------------------------- #
def test_each_row_shows_its_vst_like_the_console(pulse, qapp):
    """Les VST de chaque entrée sont dans sa ligne, à côté du volume : les mêmes que dans la console."""
    view, window, _vm = pulse
    for row, strip in zip(view.patch.rows, window.strips):
        assert row.fx is not None and row.fx.isVisible()
        assert row.fx.fx_names() == strip.fx_names()
    assert view.patch.rows[0].fx.fx_names()                                 # démo : des plugins sur le micro
    window._reaper.set_fx_enabled(0, 0, False)                              # bypass venu de REAPER
    pump(qapp, 0.3)
    assert view.patch.rows[0].fx.fx_list._pills[0]._enabled is False
    window._reaper.set_fx_enabled(0, 0, True)
    pump(qapp, 0.3)
    assert view.patch.rows[0].fx.fx_list._pills[0]._enabled is True


def test_vst_actions_in_a_row_reach_reka(pulse, qapp, monkeypatch):
    view, window, _vm = pulse
    calls = []
    monkeypatch.setattr(window, "add_effect", lambda i: calls.append(("add", i)))
    monkeypatch.setattr(window, "_open_effect", lambda i, k: calls.append(("open", i, k)))
    monkeypatch.setattr(window, "_remove_effect", lambda i, k: calls.append(("remove", i, k)))
    monkeypatch.setattr(window, "move_effect", lambda *args: calls.append(("move", *args)))
    monkeypatch.setattr(window, "measure_effect", lambda i, k: calls.append(("measure", i, k)))
    row = view.patch.rows[2].fx
    row.addRequested.emit()
    row.openRequested.emit(1)
    row.removeRequested.emit(0)
    row.measureRequested.emit(0)
    row.moveRequested.emit(0, 1, 0, True)                                  # pill du micro copiée ici
    assert calls == [("add", 2), ("open", 2, 1), ("remove", 2, 0), ("measure", 2, 0),
                     ("move", 0, 1, 2, 0, True)]
    view.patch.rows[0].fx.bypassRequested.emit(0, False)
    pump(qapp, 0.3)
    assert window._tracks[0].fx[0].enabled is False
    assert any("en bypass" in line for line in view.log_model.lines())
    view.patch.rows[0].fx.bypassRequested.emit(0, True)
    view.patch.rows[0].fx.chainToggled.emit(False)
    pump(qapp, 0.3)
    assert window._tracks[0].fx_enabled is False
    view.patch.rows[0].fx.chainToggled.emit(True)


def test_rows_follow_the_effects_engine(qapp, pulse_cfg):
    """FL Studio : mêmes textes que la console dans les lignes ; Voicemeeter seul : pas de VST à afficher."""
    import main
    from core.demo import DemoProcesses, DemoVoicemeeter
    from ui.main_window import MainWindow

    for kind in ("flstudio", "none"):
        session = dict(pulse_cfg)
        session["effects"] = {"host": kind}
        processes = DemoProcesses()
        host = main.demo_host(session, kind, processes)
        window = MainWindow(cfg=session, vm=DemoVoicemeeter(session), reaper=host,
                            processes=processes, persist=False)
        window.resize(1500, 900)
        window.show()
        host.start()
        pump(qapp, 0.2)
        rows = window.pulse.patch.rows
        if kind == "none":
            assert not any(row.fx.isVisible() for row in rows)
        else:
            assert all(row.fx.isVisible() for row in rows)
            assert rows[2].fx.fx_list._add_label == window.strips[2].fx_list._add_label == "+ Ouvrir FL Studio"
        window.close()


def test_rows_have_the_console_vu_meter(pulse, qapp):
    """Le VU-mètre stéréo de la console, couché sous le fader, suit le son de l'entrée."""
    from ui.fader import FADER_MIN_DB
    from ui.vu_meter import VuMeter

    view, _window, _vm = pulse
    pump(qapp, 0.6)
    meters = [row.controls.vu for row in view.patch.rows]
    assert all(isinstance(vu, VuMeter) and vu.orientation() == Qt.Orientation.Horizontal for vu in meters)
    assert any(max(vu._shown) > FADER_MIN_DB for vu in meters)           # démo : du son sur les entrées


def test_headphone_row_shows_the_animated_equalizer(pulse, qapp):
    from ui import styles

    view, window, _vm = pulse
    visualizer = view.patch.master.visualizer
    assert view.patch.master.fx is None and visualizer is not None
    pump(qapp, 0.4)
    assert visualizer.isVisible() and visualizer.running()
    assert any(bar > 0 for bar in visualizer.bars())                        # il danse au niveau du casque
    window.set_view(interfaces.CONSOLE)                                     # écran caché : plus d'animation
    pump(qapp, 0.1)
    assert not visualizer.running()
    window.set_view(interfaces.PULSE)
    before = styles.ANIMATIONS
    try:
        window._cfg["ui"]["animations"] = "off"
        window.apply_appearance()
        assert not visualizer.isVisible() and not visualizer.running()
    finally:
        window._cfg["ui"]["animations"] = before
        window.apply_appearance()
    pump(qapp, 0.1)
    assert visualizer.isVisible() and visualizer.running()


def test_rows_show_the_spectrum_of_each_entry(pulse, qapp):
    """Le même analyseur de spectre que la console, entre les VST et le volume de chaque ligne : réglage
    commun aux deux écrans, analyse arrêtée quand la fenêtre est cachée."""
    from core.effects import SPECTRUM_FLOOR_DB
    from ui.main_window import PULSE_MIN_SIZE
    from ui.pulse_pages import SPECTRUM_EXTRA_WIDTH

    view, window, _vm = pulse
    host = window._reaper
    rows = view.patch.rows
    assert not any(row.spectrum_shown() for row in rows) and not host._spectrum_timer.isActive()
    check = view.settings.spectrum_check
    assert check.isEnabled() and not check.isChecked()          # la démo (REAPER simulé) a un analyseur
    try:
        check.setChecked(True)
        assert window._cfg["ui"]["spectrum"] and view.extra_width() == SPECTRUM_EXTRA_WIDTH
        pump(qapp, 0.05)
        assert all(row.spectrum_shown() and row.spectrum_section.isVisible() for row in rows)
        assert view.patch.master.spectrum is None                # le casque garde son égaliseur animé
        assert all(row.fx.x() < row.spectrum_section.x() < row.controls.fader.mapTo(row, QPoint()).x()
                   for row in rows)
        assert window.minimumWidth() == min(PULSE_MIN_SIZE[0] + SPECTRUM_EXTRA_WIDTH,
                                            window._screen_area().width())
        assert all(strip.spectrum_shown() for strip in window.strips)   # la console aussi (même réglage)
        assert host._spectrum_timer.isActive()
        assert _wait_for(qapp, lambda: max(rows[0].spectrum.bands()) > -60)
        assert max(rows[0].spectrum.bands()) > max(window.strips[0].spectrum.bands())   # seul l'écran affiché
        assert max(rows[5].spectrum.bands()) <= SPECTRUM_FLOOR_DB      # entrée sans son : à plat
        window.hide()                                                  # fenêtre cachée : plus d'analyse
        assert not host._spectrum_timer.isActive()
        window.show()
        assert host._spectrum_timer.isActive()
        view.rebuild()                                                 # « Actualiser » : les spectres restent
        assert all(row.spectrum_shown() for row in view.patch.rows)
    finally:
        check.setChecked(False)
    assert not any(row.spectrum_shown() for row in view.patch.rows) and not host._spectrum_timer.isActive()
    assert view.extra_width() == 0


def test_spectrum_option_needs_an_engine_that_analyses(qapp, pulse_cfg):
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoVoicemeeter
    from core.effects import NoEffects
    from ui.main_window import MainWindow

    pulse_cfg["ui"]["spectrum"] = True
    window = MainWindow(cfg=pulse_cfg, vm=DemoVoicemeeter(pulse_cfg), reaper=NoEffects(pulse_cfg),
                        processes=DemoProcesses(), persist=False, apps=DemoAppVolumes())
    try:
        view = window.pulse
        assert not view.settings.spectrum_check.isEnabled()
        assert not any(row.spectrum_shown() for row in view.patch.rows) and view.extra_width() == 0
    finally:
        window.close()


def _wait_for(app, predicate, timeout=5.0):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_mute_all_button(pulse, qapp):
    view, window, vm = pulse
    view.mute_all()
    pump(qapp, 0.2)
    assert all(strip_of(vm, i).mute for i in range(len(window.strips)))


def test_restart_engine_button(pulse):
    view, _window, vm = pulse
    before = vm.restarts
    view.restart_engine()
    assert vm.restarts == before + 1


# --------------------------------------------------------------------------- #
# Patchbay
# --------------------------------------------------------------------------- #
def drag_cable(patch, strip, output):
    geo = patch.geo
    x0, y0 = geo.in_port(strip)
    x1, y1 = geo.out_port(output)
    QTest.mousePress(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x0), int(y0)))
    QTest.mouseMove(patch, QPoint(int((x0 + x1) / 2), int((y0 + y1) / 2)))
    QTest.mouseRelease(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x1), int(y1)))


def test_patchbay_drag_creates_a_cable_and_click_cuts_it(pulse, qapp):
    view, _window, vm = pulse
    view.show_tab(pm.TAB_PATCH)
    patch = view.patch.patch
    view.set_route(0, 0, False)
    pump(qapp, 0.1)
    assert (0, 0) not in patch.routes()
    drag_cable(patch, 0, 0)
    pump(qapp, 0.1)
    assert strip_of(vm, 0).routes[0]
    assert (0, 0) in patch.routes()
    # clic au milieu du câble : il est coupé
    (x0, y0), _c1, _c2, (x1, y1) = patch.geo.cable(0, 0)
    point = pm.bezier_point(patch.geo.cable(0, 0), 0.5)
    pos = QPoint(int(point[0]), int(point[1]))
    QTest.mouseClick(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    pump(qapp, 0.1)
    assert not strip_of(vm, 0).routes[0]
    assert (0, 0) not in patch.routes()


def test_patchbay_release_in_the_void_creates_nothing(pulse, qapp):
    view, _window, vm = pulse
    view.show_tab(pm.TAB_PATCH)
    patch = view.patch.patch
    view.set_route(0, 0, False)
    pump(qapp, 0.1)
    x0, y0 = patch.geo.in_port(0)
    QTest.mousePress(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x0), int(y0)))
    QTest.mouseRelease(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x0) + 20, int(y0)))
    pump(qapp, 0.1)
    assert not strip_of(vm, 0).routes[0]


# --------------------------------------------------------------------------- #
# Presets
# --------------------------------------------------------------------------- #
def test_preset_save_change_and_load(pulse, qapp):
    view, _window, vm = pulse
    vm.set_gain(0, -6.0)
    vm.set_mute(1, True)
    pump(qapp, 0.1)
    view.save_preset("soirée")
    assert "soirée" in view.presets.names()
    vm.set_gain(0, 0.0)
    vm.set_mute(1, False)
    pump(qapp, 0.1)
    view.load_preset("soirée")
    pump(qapp, 0.2)
    assert strip_of(vm, 0).gain == pytest.approx(-6.0, abs=0.2)
    assert strip_of(vm, 1).mute
    view.delete_preset("soirée")
    assert "soirée" not in view.presets.names()


def test_preset_without_name_is_refused(pulse):
    view, _window, _vm = pulse
    view.save_preset("   ")
    assert view.presets.names() == []


def test_presets_survive_in_the_config(pulse):
    view, window, _vm = pulse
    view.save_preset("a")
    assert "a" in window._cfg["pulse"]["presets"]


def test_unknown_preset_loads_nothing(pulse):
    view, _window, _vm = pulse
    view.load_preset("fantôme")
    view.load_preset("")
    assert "Aucun preset" in view.log_model.text()


def test_there_is_no_bottom_bar_any_more(pulse):
    view, _window, _vm = pulse
    for name in ("footer", "preset_name", "preset_combo"):
        assert not hasattr(view, name)
    assert view.stack.geometry().bottom() >= view.height() - 2          # les pages vont jusqu'en bas de la fenêtre


# --------------------------------------------------------------------------- #
# Menus (remplacés : un vrai menu bloquerait la boucle)
# --------------------------------------------------------------------------- #
@pytest.fixture
def choose(monkeypatch):
    """Remplace le menu : `choose("mute")` fait « cliquer » cette entrée au prochain menu."""
    state = {"key": None, "seen": []}

    def fake(_parent, items, _pos):
        state["seen"].append(pm.clean_menu(items))
        return state["key"]

    monkeypatch.setattr(pw, "run_menu", fake)

    def pick(key):
        state["key"] = key
        return state["seen"]
    return pick


def test_strip_menu_mute_and_cut_all(pulse, qapp, choose):
    view, _window, vm = pulse
    before = strip_of(vm, 0).mute
    seen = choose("mute")
    view.strip_menu(0, QPoint(0, 0))
    pump(qapp, 0.1)
    assert seen and strip_of(vm, 0).mute is (not before)
    view.set_route(0, 0, True)
    pump(qapp, 0.1)
    choose("cut_all")
    view.strip_menu(0, QPoint(0, 0))
    pump(qapp, 0.1)
    assert not any(strip_of(vm, 0).routes[:len(view.ctx.outputs)])


def test_cable_and_output_menus(pulse, qapp, choose):
    view, _window, vm = pulse
    view.set_route(0, 0, True)
    view.set_route(1, 0, True)
    pump(qapp, 0.1)
    choose("cut")
    view.cable_menu(0, 0, QPoint(0, 0))
    pump(qapp, 0.1)
    assert not strip_of(vm, 0).routes[0] and strip_of(vm, 1).routes[0]
    choose("cut_output")
    view.output_menu(0, QPoint(0, 0))
    pump(qapp, 0.1)
    assert not strip_of(vm, 1).routes[0]


def test_presets_menu_loads_saves_and_deletes(pulse, qapp, choose, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    view, _window, vm = pulse
    vm.set_gain(0, -9.0)
    pump(qapp, 0.1)
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("scène", True))
    seen = choose("save")
    view.presets_menu()
    assert "scène" in view.presets.names()
    labels = [entry.text for entry in seen[-1]]
    assert "Enregistrer l'état actuel…" in labels
    seen = choose("load:scène")
    vm.set_gain(0, 0.0)
    pump(qapp, 0.1)
    view.presets_menu()
    pump(qapp, 0.2)
    assert any(entry.key == "load:scène" for entry in seen[-1])
    assert strip_of(vm, 0).gain == pytest.approx(-9.0, abs=0.2)
    choose("delete:scène")
    view.presets_menu()
    assert "scène" not in view.presets.names()


def test_presets_menu_cancelled_dialog_saves_nothing(pulse, choose, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    view, _window, _vm = pulse
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("jamais", False))
    choose("save")
    view.presets_menu()
    assert view.presets.names() == []


def test_menu_with_nothing_chosen_changes_nothing(pulse, qapp, choose):
    view, _window, vm = pulse
    before = (strip_of(vm, 0).mute, tuple(strip_of(vm, 0).routes))
    choose(None)
    view.strip_menu(0, QPoint(0, 0))
    view.output_menu(0, QPoint(0, 0))
    view.cable_menu(0, 0, QPoint(0, 0))
    assert (strip_of(vm, 0).mute, tuple(strip_of(vm, 0).routes)) == before


def test_out_of_range_indexes_are_ignored(pulse, choose):
    view, _window, _vm = pulse
    choose("mute")
    for call in (lambda: view.strip_menu(99, QPoint()), lambda: view.output_menu(99, QPoint()),
                 lambda: view.cable_menu(99, 0, QPoint()), lambda: view.set_mute(99, True),
                 lambda: view.set_gain(-1, 0.0), lambda: view.set_route(0, 99, True)):
        call()


# --------------------------------------------------------------------------- #
# Journal, barre d'état, effets, robustesse
# --------------------------------------------------------------------------- #
def test_actions_are_logged_and_the_log_can_be_cleared(pulse, qapp):
    view, _window, _vm = pulse
    view.set_mute(0, True)
    pump(qapp, 0.3)
    assert "muet" in view.patch.log_view.toPlainText()
    view.clear_log()
    pump(qapp, 0.3)
    assert "muet" not in view.patch.log_view.toPlainText()


def test_stats_bar_follows_the_routes(pulse, qapp):
    view, _window, _vm = pulse
    view.set_route(0, 0, True)
    pump(qapp, 0.2)
    assert "câble" in view.stats_label.text()


def test_effects_page_lists_tracks_and_filters(pulse, qapp):
    view, _window, _vm = pulse
    view.show_tab(pm.TAB_FX)
    pump(qapp, 0.5)
    panel = view.effects.panel
    panel.filter.setText("zzz-introuvable")
    pump(qapp, 0.1)
    panel.filter.setText("")
    pump(qapp, 0.1)
    assert not view.grab().isNull()


def test_rename_reaches_every_page(pulse):
    view, _window, _vm = pulse
    view.on_renamed(0, "Studio")
    assert view.ctx.names[0] == "Studio"
    assert "Studio" in view.patch.rows[0].name_label.toolTip()
    assert view.patch.patch._names[0] == "Studio"
    view.patch.select(0)
    assert view.patch.inspector.title.text() == "Studio"


def test_rebuild_twice_does_not_crash_or_leak_pages(pulse, qapp):
    view, _window, _vm = pulse
    for _ in range(3):
        view.rebuild()
        pump(qapp, 0.05)
    assert len(view.patch.rows) == len(view.ctx.names)
    assert view.patch.master is not None


def test_a_failing_pulse_hook_never_breaks_the_console(pulse, qapp, monkeypatch):
    view, window, vm = pulse

    def boom(*_args, **_kwargs):
        raise RuntimeError("panne simulée")

    monkeypatch.setattr(view, "on_params", boom)
    vm.set_gain(0, -4.0)
    pump(qapp, 0.2)
    assert window.isVisible()


def test_reka_engine_has_presets_and_no_compressor(pulse, qapp):
    """REKA pilote toujours Voicemeeter : presets et patchbay, mais ni compresseur ni gate."""
    view, _window, _vm = pulse
    assert view.presets_button.isVisible()
    assert view.ctx.routing and not view.ctx.dynamics
    assert view.patch.engine_title.text() == "Voicemeeter"
    assert view._tab_buttons[pm.TAB_PATCH].text() == "Routing"
    view.patch.select(0)
    pump(qapp, 0.05)
    assert not view.patch.inspector.comp.group.isVisible()

def test_broken_pulse_view_falls_back_to_the_console(qapp, pulse_cfg, monkeypatch):
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from ui import main_window

    def boom(_window):
        raise RuntimeError("panne simulée")

    monkeypatch.setattr(main_window, "PulseView", boom)
    window = main_window.MainWindow(cfg=pulse_cfg, vm=DemoVoicemeeter(pulse_cfg), reaper=DemoReaper(pulse_cfg),
                                    processes=DemoProcesses(), persist=False, apps=DemoAppVolumes())
    window.show()
    pump(qapp, 0.2)
    assert window.pulse is None and window.view() == "console"
    assert window.views.currentWidget() is window.background
    window.close()


# --------------------------------------------------------------------------- #
# Onglet PARAMÈTRES
# --------------------------------------------------------------------------- #
def test_settings_page_shows_every_section(pulse):
    view, _window, _vm = pulse
    for key, _title in pulse_settings.SECTIONS:
        view.settings.show_section(key)
        assert view.settings.current_section() == key
    view.settings.show_section("n'importe quoi")
    assert view.settings.current_section() == pulse_settings.SECTION_APP


def test_open_settings_goes_to_the_settings_tab(pulse):
    view, _window, _vm = pulse
    view.open_settings(pulse_settings.SECTION_AUDIO)
    assert view.current_tab() == pm.TAB_SETTINGS
    assert view.settings.current_section() == pulse_settings.SECTION_AUDIO


def test_settings_option_is_written_to_the_config(pulse):
    view, window, _vm = pulse
    view.settings.tray_check.setChecked(True)
    assert window._cfg["ui"]["minimize_to_tray"] is True
    view.settings.tray_check.setChecked(False)
    assert window._cfg["ui"]["minimize_to_tray"] is False
    view.settings.update_check.setChecked(False)
    assert window._cfg["update"]["check_on_start"] is False


def test_renaming_an_input_from_the_settings_reaches_the_app(pulse, qapp):
    view, window, _vm = pulse
    assert len(view.settings._name_edits) == len(window.strips)
    edit = view.settings._name_edits[0]
    edit.setText("Micro studio")
    edit.editingFinished.emit()
    pump(qapp, 0.1)
    assert window.strips[0].strip_name() == "Micro studio"
    assert view.ctx.names[0] == "Micro studio"


# --------------------------------------------------------------------------- #
# Fond d'écran, apparence
# --------------------------------------------------------------------------- #
@pytest.fixture
def picture(tmp_path):
    """Une vraie image (dégradé 320×180) à choisir comme fond."""
    from PySide6.QtGui import QColor, QImage

    path = tmp_path / "paysage.png"
    image = QImage(320, 180, QImage.Format.Format_RGB32)
    image.fill(QColor("#c0392b"))
    assert image.save(str(path))
    return path


def test_wallpaper_is_painted_behind_the_pages(pulse, qapp, picture):
    view, window, _vm = pulse
    assert not view.has_wallpaper()
    assert view.set_wallpaper(str(picture))
    pump(qapp, 0.1)
    assert view.has_wallpaper()
    assert window._cfg["ui"]["background_image"] == "background.png"
    view.set_look("background_darkness", 0.0)                       # image telle quelle : le rouge de l'image
    shot = view.grab().toImage()
    pixel = shot.pixelColor(shot.width() // 2, shot.height() - 3)   # sous les pages, en bas : le fond seul
    assert pixel.red() > pixel.blue() + 40


def test_choosing_a_first_wallpaper_makes_panels_translucent(pulse, picture):
    view, window, _vm = pulse
    assert window._cfg["ui"]["panel_opacity"] == 1.0
    view.set_wallpaper(str(picture))
    assert window._cfg["ui"]["panel_opacity"] == pytest.approx(0.78)
    view.set_look("panel_opacity", 0.55)
    assert window._cfg["ui"]["panel_opacity"] == pytest.approx(0.55)
    from ui import pulse_style as style
    from ui import styles

    card = style.rgba(styles.BG_COLUMN, 0.55 * styles.INTERFACE.panel_alpha)   # cartes à 55 %, comme la console
    assert card in view.patch.styleSheet()


def test_unreadable_image_is_refused_and_changes_nothing(pulse, tmp_path):
    view, window, _vm = pulse
    fake = tmp_path / "pas_une_image.png"
    fake.write_bytes(b"ceci n'est pas un PNG")
    assert not view.set_wallpaper(str(fake))
    assert not view.has_wallpaper()
    assert not window._cfg["ui"].get("background_image")


def test_clearing_the_wallpaper_restores_the_default_background(pulse, picture, appdata):
    view, window, _vm = pulse
    view.set_wallpaper(str(picture))
    view.clear_wallpaper()
    assert not view.has_wallpaper()
    assert window._cfg["ui"]["background_image"] == ""
    assert not list(appdata.rglob("background.*"))                  # la copie est supprimée
    assert not view.grab().isNull()


def test_wallpaper_settings_follow_the_config(pulse, picture):
    view, _window, _vm = pulse
    page = view.settings
    assert not page.wallpaper_clear.isEnabled() and not page.darkness_slider.isEnabled()
    view.set_wallpaper(str(picture))
    assert page.wallpaper_clear.isEnabled() and page.darkness_slider.isEnabled()
    page.darkness_slider.setValue(70)                               # comme un déplacement du curseur
    assert view._darkness == pytest.approx(0.70)
    assert page.darkness_value.text() == "70 %"
    page.opacity_slider.setValue(60)
    assert view._opacity == pytest.approx(0.60)
    view.clear_wallpaper()
    assert not page.wallpaper_clear.isEnabled() and not page.darkness_slider.isEnabled()


def test_wallpaper_chosen_in_the_full_settings_reaches_the_screen(pulse, qapp, picture):
    from core import wallpaper

    view, window, _vm = pulse
    window._cfg["ui"]["background_image"] = wallpaper.install(picture)
    window.apply_appearance()                                       # ce que fait la fenêtre « Réglages »
    assert view.has_wallpaper()


# --------------------------------------------------------------------------- #
# Mise en page fusionnée : lignes de mixage et patchbay
# --------------------------------------------------------------------------- #
def test_mixing_rows_line_up_with_the_patchbay_ports(pulse, qapp):
    view, window, _vm = pulse
    window.resize(1500, 900)
    view.show_tab(pm.TAB_PATCH)
    pump(qapp, 0.3)
    patch = view.patch
    for index, row in enumerate(patch.rows):
        top = row.mapTo(patch.board, QPoint(0, 0)).y()
        middle = top + row.height() / 2
        assert abs(middle - patch.patch.geo.in_port(index)[1]) <= 1.5     # le port est à hauteur de sa ligne


def test_clicking_a_row_selects_it_and_shows_its_settings(pulse, qapp):
    view, _window, _vm = pulse
    view.show_tab(pm.TAB_PATCH)
    pump(qapp, 0.1)
    QTest.mouseClick(view.patch.rows[2], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(8, 8))
    assert view.patch.selected() == 2
    assert view.patch.rows[2].property("selected") is True
    assert view.patch.rows[0].property("selected") is False
    assert view.patch.inspector.title.text() == view.ctx.names[2]
    view.patch.select(99)                                                 # hors limites : ignoré
    assert view.patch.selected() == 2


def test_inspector_intellipan_reaches_the_engine_and_is_undoable(pulse, qapp):
    """L'Intellipan de la console (voix, position, effets) dans l'inspecteur : il règle Voicemeeter, garde le mode
    choisi (le même que la console) et chaque geste s'annule."""
    from ui.intellipan import IntelliPad

    view, window, vm = pulse
    view.patch.select(0)
    pump(qapp, 0.1)
    inspector = view.patch.inspector
    pad = inspector.pad
    assert isinstance(pad, IntelliPad) and pad.isVisible()
    assert pad.modes() == tuple(vm.pad_modes(0)) and len(pad.modes()) == 3      # entrée physique : trois modes
    assert pad.value("color") == pytest.approx((0.18, 0.62))                    # démo : un peu de couleur sur le micro
    pad.set_mode("pan")
    assert window._cfg["ui"]["pad_modes"][0] == "pan" and window.strips[0].pad.mode() == "pan"
    pad._set_value(0.3, 0.0)                                                    # comme un glisser du cube
    pump(qapp, 0.1)
    assert strip_of(vm, 0).pad("pan") == pytest.approx((0.3, 0.0))
    view.undo()
    pump(qapp, 0.1)
    assert strip_of(vm, 0).pad("pan") == pytest.approx((0.0, 0.0))
    virtual = next(i for i in range(len(window.strips)) if not vm.is_physical(i))
    view.patch.select(virtual)
    pump(qapp, 0.05)
    assert inspector.pad is not pad and inspector.pad.modes() == ("pan",)     # entrée virtuelle : position seule
    assert not inspector.comp.group.isVisible() and not inspector.gate.group.isVisible()
    assert not view.grab().isNull()


def test_journal_plays_the_reka_logo_at_launch(pulse, qapp):
    """Au lancement, le logo REKA en ASCII s'anime en tête du journal, puis y reste."""
    view, _window, _vm = pulse
    pump(qapp, 2.5)
    assert not view.logo_playing()
    assert view.patch.banner() == pm.logo_final(f"mixage tout-en-un · {config.APP_VERSION}")
    text = view.patch.log_view.toPlainText()
    assert pm.LOGO[3].rstrip() in text.replace("\u00a0", " ")
    assert text.index("REKA Pulse prêt") > text.index("mixage tout-en-un")    # le journal sous le logo
    view.play_logo()                                                        # rejoué : il s'anime
    assert view.logo_playing() and view.patch.banner() != pm.logo_final("x")
    view.clear_log()                                                        # « Vider » efface tout
    pump(qapp, 0.15)
    assert not view.logo_playing() and view.patch.banner() is None
    assert view.patch.log_view.toPlainText().strip() == ""


def test_journal_logo_without_animations(pulse, qapp):
    from ui import styles

    view, window, _vm = pulse
    before = styles.ANIMATIONS
    try:
        window._cfg["ui"]["animations"] = "off"
        window.apply_appearance()
        view.play_logo()
        assert not view.logo_playing()
        assert view.patch.banner() == pm.logo_final(f"mixage tout-en-un · {config.APP_VERSION}")
    finally:
        window._cfg["ui"]["animations"] = before
        window.apply_appearance()


def test_side_column_can_be_hidden_from_the_settings(pulse, qapp):
    view, window, _vm = pulse
    view.show_tab(pm.TAB_PATCH)
    pump(qapp, 0.1)
    assert view.patch.log_card.isVisible()
    view.settings.log_check.setChecked(False)
    pump(qapp, 0.05)
    assert window._cfg["pulse"]["show_log"] is False
    assert not view.patch.log_card.isVisible()
    view.settings.log_check.setChecked(True)
    view.settings.effects_check.setChecked(False)
    pump(qapp, 0.05)
    assert view.patch.log_card.isVisible()
    assert not any(row.fx.isVisible() for row in view.patch.rows)             # VST des lignes masqués
    view.settings.effects_check.setChecked(True)
    pump(qapp, 0.05)
    assert all(row.fx.isVisible() for row in view.patch.rows)


# --------------------------------------------------------------------------- #
# Paramètres : recherche, accent, latence
# --------------------------------------------------------------------------- #
def test_settings_search_filters_cards_and_headings(pulse, qapp):
    view, _window, _vm = pulse
    page = view.settings
    view.show_tab(pm.TAB_SETTINGS)
    pump(qapp, 0.1)
    page.search.setText("tampon")                       # sans accent ni casse : « Tampon audio »
    pump(qapp, 0.05)
    assert page.buffer_choice.isVisible()
    assert not page.tray_check.isVisible()
    assert page._headings[pulse_settings.SECTION_AUDIO].isVisible()
    assert not page._headings[pulse_settings.SECTION_APP].isVisible()
    page.search.setText("zzz-introuvable")
    pump(qapp, 0.05)
    assert page.empty_label.isVisible() and "zzz-introuvable" in page.empty_label.text()
    page.search.setText("")
    pump(qapp, 0.05)
    assert page.tray_check.isVisible() and not page.empty_label.isVisible()


def test_pulse_follows_the_reka_theme(pulse):
    """Pas d'accent à part : l'écran Pulse prend le thème de la console (⚙ → Apparence)."""
    from ui import pulse_style as style
    from ui import styles

    view, window, _vm = pulse
    before = styles.current_theme()
    try:
        window._cfg["ui"]["theme"] = "orange"
        window.apply_appearance()
        assert style.ACCENT == styles.GREEN_NEON and style.BG == styles.BG_WINDOW
        assert styles.GREEN_NEON in view.patch.styleSheet()
        assert style.rgba(styles.BG_COLUMN, styles.INTERFACE.panel_alpha) in view.patch.styleSheet()
        assert view.settings.theme_label.text().startswith("Thème en cours")
    finally:
        window._cfg["ui"]["theme"] = before
        window.apply_appearance()
    assert style.ACCENT == styles.GREEN_NEON


def test_custom_colours_of_the_console_are_used_in_pulse(pulse, qapp):
    """⚙ → Couleurs : la couleur d'un envoi colore ses câbles et son bouton, le fader, le Muet et le nom
    d'une entrée sont les mêmes que dans la console."""
    from ui import pulse_style as style

    view, window, _vm = pulse
    window._cfg["ui"]["colors"] = {"send0@0": "#ff8800", "fader@1": "#11aa55", "mute@1": "#dd22cc",
                                   "name@1": "#eeee00", "send1": "#3355ff"}
    try:
        window.apply_appearance()
        pump(qapp, 0.05)
        patch = view.patch.patch
        outputs = view.ctx.outputs
        assert patch._cable_color(0, outputs[0], False).name() == "#ff8800"   # câble de l'entrée 1 → A1
        assert patch._cable_color(2, outputs[0], False).name() != "#ff8800"   # les autres gardent le thème
        assert patch._cable_color(2, outputs[1], False).name() == "#3355ff"   # envoi coloré partout
        assert style.send_color(1, 4) == "#3355ff"
        from ui import styles

        row = view.patch.rows[1]
        assert "#dd22cc" in row.styleSheet() and "#eeee00" in row.styleSheet()   # Muet et nom
        assert styles.accent("fader", row.controls.fader.color_scope) == "#11aa55"  # fader de la console
        assert styles.accent("fader", view.patch.rows[0].controls.fader.color_scope) != "#11aa55"
        assert row.fx.fx_list.color_scope == 1 and row.controls.vu.color_scope == 1
        view.patch.select(0)
        pump(qapp, 0.05)
        assert "#ff8800" in view.patch.inspector._routes[0].styleSheet()
    finally:
        window._cfg["ui"]["colors"] = {}
        window.apply_appearance()
    assert "#ff8800" not in view.patch.inspector._routes[0].styleSheet()


def test_console_button_goes_back_to_the_console(pulse, qapp):
    view, window, _vm = pulse
    view.console_button.click()
    pump(qapp, 0.1)
    assert window.view() == interfaces.CONSOLE


def test_buffer_setting_is_saved_and_sent_to_the_engine(pulse):
    view, window, _vm = pulse
    index = view.settings.buffer_choice.findData(256)
    view.settings.buffer_choice.setCurrentIndex(index)
    view.settings.buffer_apply.click()
    assert window._cfg["voicemeeter"]["buffer"] == 256
    assert view.buffer_samples() == 256
    view.apply_buffer(0)
    assert view.buffer_samples() == 0


def test_engine_option_checkbox_is_written_to_the_config(pulse):
    view, window, _vm = pulse
    view.settings.insert_check.setChecked(False)
    assert window._cfg["voicemeeter"]["manage_insert"] is False
    view.settings.insert_check.setChecked(True)
    assert window._cfg["voicemeeter"]["manage_insert"] is True


def test_settings_section_buttons_follow_the_page(pulse, qapp):
    view, _window, _vm = pulse
    view.show_tab(pm.TAB_SETTINGS)
    pump(qapp, 0.1)
    view.settings.show_section(pulse_settings.SECTION_ADVANCED)
    pump(qapp, 0.1)
    assert view.settings._buttons[pulse_settings.SECTION_ADVANCED].isChecked()


# --------------------------------------------------------------------------- #
# Câbles vivants
# --------------------------------------------------------------------------- #
def test_cables_come_alive_with_the_sound(pulse, qapp):
    """Une entrée qui a du son fait circuler un flux sur ses câbles et allume ses ports ; une entrée muette
    reste au repos ; le flux s'arrête quand l'écran est caché."""
    view, window, vm = pulse
    patch = view.patch.patch
    view.set_route(1, 0, True)
    view.set_mute(1, False)
    pump(qapp, 0.6)
    assert strip_of(vm, 0).mute                                              # démo : le micro est coupé
    assert patch.activity(1) > 0 and patch.activity(0) == 0
    assert patch.output_activity(0) > 0                                      # Monitor reçoit le son de l'entrée 2
    assert patch.flowing()
    before = patch.phase(1)
    pump(qapp, 0.3)
    assert patch.phase(1) != before and patch.phase(0) == 0                  # le flux avance, pas sur l'entrée muette
    assert patch._flow_pen(1, view.ctx.outputs[0]) is not None and patch._flow_pen(0, view.ctx.outputs[0]) is None
    assert not patch.grab().isNull()
    window.set_view(interfaces.CONSOLE)
    pump(qapp, 0.1)
    assert not patch.flowing()
    window.set_view(interfaces.PULSE)
    pump(qapp, 0.3)
    assert patch.flowing()


def test_cables_without_animations_keep_their_halos(pulse, qapp):
    from ui import styles

    view, window, _vm = pulse
    patch = view.patch.patch
    view.set_route(1, 0, True)
    view.set_mute(1, False)
    before = styles.ANIMATIONS
    try:
        window._cfg["ui"]["animations"] = "off"
        window.apply_appearance()
        pump(qapp, 0.4)
        assert not patch.flowing() and patch.flow_interval() == 0
        assert patch.activity(1) > 0                                         # les halos suivent toujours le son
        assert patch._flow_pen(1, view.ctx.outputs[0]) is None
        window._cfg["ui"]["animations"] = "reduced"
        window.apply_appearance()
        pump(qapp, 0.3)
        assert patch.flowing() and patch.flow_interval() == pm.FLOW_FRAME_MS["reduced"]
    finally:
        window._cfg["ui"]["animations"] = before
        window.apply_appearance()


# --------------------------------------------------------------------------- #
# Niveaux d'envoi
# --------------------------------------------------------------------------- #
def wheel(widget, point, notches):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    pos = QPointF(*point)
    event = QWheelEvent(pos, QPointF(widget.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, int(120 * notches)),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event


def test_inspector_send_levels_reach_the_engine(pulse, qapp):
    """Potato : chaque envoi de l'inspecteur a son curseur de niveau (le knob de la console)."""
    view, _window, vm = pulse
    assert vm.supports_sends and view.ctx.sends
    view.patch.select(1)
    pump(qapp, 0.1)
    inspector = view.patch.inspector
    slider = inspector.send_slider(1)
    assert slider is not None and slider.isVisible()
    assert slider.value() == pm.gain_to_slider(strip_of(vm, 1).sends[1])
    slider.setValue(pm.gain_to_slider(-7.3))                                # arrondi au demi-dB
    pump(qapp, 0.1)
    assert strip_of(vm, 1).sends[1] == pytest.approx(-7.5)
    assert inspector._sends[1][1].text() == "−7.5 dB"
    vm.set_send(1, 1, -3.0)                                                 # venu de la console : le curseur suit
    pump(qapp, 0.1)
    assert slider.value() == pm.gain_to_slider(-3.0)
    assert inspector.send_slider(99) is None


def test_wheel_on_a_cable_sets_its_send_level(pulse, qapp):
    view, _window, vm = pulse
    patch = view.patch.patch
    view.set_route(1, 2, True)
    vm.set_send(1, 2, -6.0)
    pump(qapp, 0.2)
    assert patch.send_level(1, 2) == -6.0
    width = patch.cable_width(1, 2)
    point = pm.bezier_point(patch.geo.cable(1, 2), 0.5)
    patch._hover_cable = patch.geo.hit_cable(*point, patch.routes())
    assert patch._hover_cable == (1, 2)
    event = wheel(patch, point, 2)
    pump(qapp, 0.1)
    assert event.isAccepted() and strip_of(vm, 1).sends[2] == pytest.approx(-5.0)
    assert patch.cable_width(1, 2) > width                                  # le câble s'épaissit
    assert "−5.0 dB" in patch._hover_tip()
    off = wheel(patch, (2.0, 2.0), 1)                                       # hors d'un câble : la zone défile
    assert not off.isAccepted()


def test_banana_has_switches_without_levels(qapp, pulse_cfg):
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from ui.main_window import MainWindow

    pulse_cfg["voicemeeter"]["kind"] = "banana"
    vm = DemoVoicemeeter(pulse_cfg)
    window = MainWindow(cfg=pulse_cfg, vm=vm, reaper=DemoReaper(pulse_cfg), processes=DemoProcesses(),
                        persist=False, apps=DemoAppVolumes())
    try:
        view = window.pulse
        assert not vm.supports_sends and not view.ctx.sends
        assert view.patch.inspector._routes and view.patch.inspector.send_slider(0) is None
        assert view.patch.patch.send_level(0, 0) is None and view.patch.patch.cable_width(0, 0) == 3.0
        view.nudge_send(0, 0, 3)                                            # rien à régler : rien ne casse
    finally:
        window.close()


# --------------------------------------------------------------------------- #
# Patchbay : câble tiré depuis une sortie
# --------------------------------------------------------------------------- #
def test_patchbay_drag_from_an_output_to_an_input(pulse, qapp):
    view, _window, vm = pulse
    patch = view.patch.patch
    view.set_route(3, 1, False)
    pump(qapp, 0.1)
    x0, y0 = patch.geo.out_port(1)
    x1, y1 = patch.geo.in_port(3)
    QTest.mousePress(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x0), int(y0)))
    QTest.mouseMove(patch, QPoint(int((x0 + x1) / 2), int((y0 + y1) / 2)))
    assert patch._drag == ("out", 1)
    QTest.mouseRelease(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x1), int(y1)))
    pump(qapp, 0.1)
    assert strip_of(vm, 3).routes[1] and (3, 1) in patch.routes()


# --------------------------------------------------------------------------- #
# Annuler / Rétablir
# --------------------------------------------------------------------------- #
def test_a_cut_cable_comes_back_with_undo(pulse, qapp):
    view, _window, vm = pulse
    patch = view.patch.patch
    view.set_route(2, 0, True)
    pump(qapp, 0.1)
    view.history.clear()
    assert not view.undo_button.isEnabled() and not view.redo_button.isEnabled()
    point = pm.bezier_point(patch.geo.cable(2, 0), 0.5)
    QTest.mouseClick(patch, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(point[0]), int(point[1])))
    pump(qapp, 0.1)
    assert not strip_of(vm, 2).routes[0]
    assert view.undo_button.isEnabled() and "✕" in view.undo_button.toolTip()
    view.undo_button.click()
    pump(qapp, 0.1)
    assert strip_of(vm, 2).routes[0] and (2, 0) in patch.routes()
    assert view.redo_button.isEnabled() and "Annulé" in view.log_model.text()
    view.redo()
    pump(qapp, 0.1)
    assert not strip_of(vm, 2).routes[0]
    view.undo()
    view.undo()                                                             # plus rien : un mot dans le journal
    assert "Rien à annuler" in view.log_model.text()


def test_a_fader_drag_is_undone_in_one_step(pulse, qapp):
    view, _window, vm = pulse
    view.history.clear()
    fader = view.patch.rows[1].controls.fader
    for db in (-2.0, -5.0, -9.5):
        fader._user_set(db)
        pump(qapp, 0.05)
    assert strip_of(vm, 1).gain == pytest.approx(-9.5, abs=0.2) and len(view.history) == 1
    view.undo()
    pump(qapp, 0.1)
    assert strip_of(vm, 1).gain == pytest.approx(0.0, abs=0.2)
    assert not view.history.can_undo() and view.history.can_redo()


def test_mute_all_solo_and_presets_can_be_undone(pulse, qapp):
    view, window, vm = pulse
    count = len(window.strips)
    before = [strip_of(vm, i).mute for i in range(count)]
    view.mute_all()
    pump(qapp, 0.1)
    assert all(strip_of(vm, i).mute for i in range(count))
    view.undo()
    pump(qapp, 0.1)
    assert [strip_of(vm, i).mute for i in range(count)] == before
    view.set_solo(2, True)
    pump(qapp, 0.1)
    view.undo()                                                             # le solo s'annule : muets d'avant
    pump(qapp, 0.1)
    assert not view.is_solo(2) and [strip_of(vm, i).mute for i in range(count)] == before
    view.redo()
    pump(qapp, 0.1)
    assert view.is_solo(2) and view.patch.rows[2].controls.solo.isChecked()
    view.set_solo(2, False)
    pump(qapp, 0.1)
    vm.set_gain(0, -12.0)
    pump(qapp, 0.1)
    view.save_preset("calme")
    vm.set_gain(0, 0.0)
    vm.set_route(1, 2, True)
    pump(qapp, 0.1)
    view.load_preset("calme")
    pump(qapp, 0.2)
    assert strip_of(vm, 0).gain == pytest.approx(-12.0, abs=0.2) and not strip_of(vm, 1).routes[2]
    assert view.history.undo_label() == "preset « calme »"
    view.undo()                                                             # preset chargé par erreur
    pump(qapp, 0.2)
    assert strip_of(vm, 0).gain == pytest.approx(0.0, abs=0.2) and strip_of(vm, 1).routes[2]


def test_cutting_every_cable_of_an_input_is_one_step(pulse, qapp, choose):
    view, _window, vm = pulse
    for output in range(len(view.ctx.outputs)):
        view.set_route(3, output, True)
    pump(qapp, 0.1)
    view.history.clear()
    choose("cut_all")
    view.strip_menu(3, QPoint(0, 0))
    pump(qapp, 0.1)
    assert not any(strip_of(vm, 3).routes[:len(view.ctx.outputs)]) and len(view.history) == 1
    view.undo()
    pump(qapp, 0.1)
    assert all(strip_of(vm, 3).routes[:len(view.ctx.outputs)])


def test_engine_changes_are_not_in_the_history(pulse, qapp):
    view, _window, vm = pulse
    view.history.clear()
    vm.set_gain(0, -20.0)                                                   # venu de Voicemeeter ou de la console
    vm.set_mute(2, True)
    pump(qapp, 0.2)
    assert not view.history.can_undo()


# --------------------------------------------------------------------------- #
# Raccourcis clavier
# --------------------------------------------------------------------------- #
def key(window, qapp, code, modifiers=Qt.KeyboardModifier.NoModifier, text=""):
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    target = QApplication.focusWidget() or window
    if text:
        QApplication.sendEvent(target, QKeyEvent(QKeyEvent.Type.KeyPress, code, modifiers, text))
    else:
        QTest.keyClick(target, code, modifiers)
    pump(qapp, 0.1)


def test_keyboard_drives_the_selected_input(pulse, qapp):
    view, window, vm = pulse
    window.activateWindow()
    view.show_tab(pm.TAB_PATCH)
    view.patch.select(1)
    view.focus_keys()
    pump(qapp, 0.1)
    mute = strip_of(vm, 1).mute
    key(window, qapp, Qt.Key.Key_M)
    assert strip_of(vm, 1).mute is (not mute)
    key(window, qapp, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert strip_of(vm, 1).mute is mute
    key(window, qapp, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert strip_of(vm, 1).mute is (not mute)
    key(window, qapp, Qt.Key.Key_Down)
    assert view.patch.selected() == 2
    key(window, qapp, Qt.Key.Key_Up)
    key(window, qapp, Qt.Key.Key_Up)
    key(window, qapp, Qt.Key.Key_Up)                                       # bloqué sur la première entrée
    assert view.patch.selected() == 0
    gain = strip_of(vm, 0).gain
    key(window, qapp, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    key(window, qapp, Qt.Key.Key_Left)
    assert strip_of(vm, 0).gain == pytest.approx(gain + 2.5, abs=0.01)
    key(window, qapp, Qt.Key.Key_S)
    assert view.is_solo(0)
    key(window, qapp, Qt.Key.Key_S)
    assert not view.is_solo(0)


def test_keyboard_tabs_presets_and_help(pulse, qapp):
    view, window, vm = pulse
    window.activateWindow()
    view.focus_keys()
    key(window, qapp, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert view.current_tab() == pm.TAB_FX
    key(window, qapp, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    assert view.current_tab() == pm.TAB_PATCH
    vm.set_gain(0, -9.0)
    pump(qapp, 0.1)
    view.save_preset("b")
    vm.set_gain(0, -3.0)
    pump(qapp, 0.1)
    view.save_preset("a")                                                   # « a » vient avant « b » dans le menu
    key(window, qapp, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
    pump(qapp, 0.1)
    assert strip_of(vm, 0).gain == pytest.approx(-9.0, abs=0.2)
    key(window, qapp, Qt.Key.Key_7, Qt.KeyboardModifier.AltModifier)
    assert "Aucun preset n° 7" in view.log_model.text()
    view.focus_keys()
    key(window, qapp, Qt.Key.Key_Question, Qt.KeyboardModifier.ShiftModifier, text="?")
    assert view.shortcuts_card.isVisible()
    key(window, qapp, Qt.Key.Key_Escape)
    assert not view.shortcuts_card.isVisible()
    key(window, qapp, Qt.Key.Key_F1)
    assert view.shortcuts_card.isVisible()
    QTest.mouseClick(view.shortcuts_card, Qt.MouseButton.LeftButton)
    assert not view.shortcuts_card.isVisible()


def test_shortcuts_sleep_while_the_console_is_shown(pulse, qapp):
    view, window, vm = pulse
    window.set_view(interfaces.CONSOLE)
    window.activateWindow()
    pump(qapp, 0.1)
    view.patch.select(2)
    mute = strip_of(vm, 2).mute
    key(window, qapp, Qt.Key.Key_M)
    key(window, qapp, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    assert strip_of(vm, 2).mute is mute and view.current_tab() != pm.TAB_SETTINGS
    window.set_view(interfaces.PULSE)


def test_typing_in_a_field_is_not_a_shortcut(pulse, qapp):
    view, window, vm = pulse
    window.activateWindow()
    view.show_tab(pm.TAB_FX)
    pump(qapp, 0.1)
    field = view.effects.panel.filter
    field.setFocus()
    pump(qapp, 0.05)
    mute = strip_of(vm, view.patch.selected()).mute
    QTest.keyClicks(field, "ms")
    pump(qapp, 0.1)
    assert field.text() == "ms" and strip_of(vm, view.patch.selected()).mute is mute
    field.clear()


# --------------------------------------------------------------------------- #
# Comme le Master : EQ / 3D du casque, charge CPU, mise à jour
# --------------------------------------------------------------------------- #
def test_headphone_row_has_the_eq_and_3d_toggles(pulse, qapp, monkeypatch):
    from core import listening

    view, window, _vm = pulse
    toggles = view.patch.master.listen
    assert set(toggles) == {"eq", "surround"} and all(t.isVisible() for t in toggles.values())
    toggles["surround"].click()
    pump(qapp, 0.05)
    assert listening.settings(window._cfg)["surround"]["enabled"] is True
    assert window.master.listen_buttons["surround"].isChecked()              # le Master suit
    assert toggles["surround"].isChecked()
    toggles["surround"].click()
    assert listening.settings(window._cfg)["surround"]["enabled"] is False
    opened = []
    monkeypatch.setattr(window, "open_settings", lambda tab=None: opened.append(tab))
    toggles["eq"].click()                                                   # pas encore de casque : on le choisit
    assert opened == ["Écoute"] and not toggles["eq"].isChecked()


def test_header_shows_the_engine_load_like_the_master(qapp, pulse_cfg):
    from core.demo import DemoLoad, DemoReaper
    from core.engine_load import EngineLoadMonitor

    reaper = DemoReaper(pulse_cfg)
    window = window_with_load(qapp, pulse_cfg, reaper, EngineLoadMonitor(DemoLoad(reaper)))
    try:
        view = window.pulse
        assert _wait_for(qapp, lambda: view.load_meter.isVisible() and view.load_meter.rows())
        assert view.load_meter.rows()[0][0] == "CPU"
        window._cfg["ui"]["show_load"] = False
        window.apply_appearance()
        assert not view.load_meter.isVisible()
    finally:
        window.close()


def window_with_load(qapp, cfg, reaper, load):
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoProcesses, DemoVoicemeeter
    from ui.main_window import MainWindow

    window = MainWindow(cfg=cfg, vm=DemoVoicemeeter(cfg), reaper=reaper, processes=DemoProcesses(), persist=False,
                        apps=DemoAppVolumes(), load=load)
    window.resize(1500, 900)
    window.show()
    pump(qapp, 0.2)
    return window


def test_header_update_pill_like_the_master(pulse, qapp, monkeypatch):
    from core.updater import UpdateInfo

    view, window, _vm = pulse
    assert not view.update_button.isVisible()
    window._on_update_available(UpdateInfo("9.9.9", 999, "abc", "https://example.invalid/REKA.exe", "", 0, "", ""))
    pump(qapp, 0.05)
    assert view.update_button.isVisible() and "9.9.9" in view.update_button.text()
    opened = []
    monkeypatch.setattr(window, "open_update", lambda: opened.append(True))
    view.update_button.click()
    assert opened == [True]


# --------------------------------------------------------------------------- #
# Presets : remplacer, preset en cours, solo
# --------------------------------------------------------------------------- #
def test_replacing_a_preset_asks_first(pulse, qapp, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    view, _window, vm = pulse
    vm.set_gain(0, -6.0)
    pump(qapp, 0.1)
    view.save_preset("live")
    vm.set_gain(0, -1.0)
    pump(qapp, 0.1)
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("live", True))
    asked = []
    monkeypatch.setattr(pw, "confirm", lambda _parent, _title, text: asked.append(text) or False)
    view.ask_preset_name()
    assert asked and view.presets.get("live")["strips"][0]["gain"] == pytest.approx(-6.0)   # gardé
    monkeypatch.setattr(pw, "confirm", lambda *_args: True)
    view.ask_preset_name()
    assert view.presets.get("live")["strips"][0]["gain"] == pytest.approx(-1.0, abs=0.2)    # remplacé


def test_presets_button_names_the_current_preset(pulse, qapp):
    view, _window, vm = pulse
    assert view.presets_button.text().startswith("Presets")
    view.save_preset("Stream")
    pump(qapp, 0.1)
    assert view.current_preset() == "Stream" and view.presets_button.text().startswith("Stream")
    assert view.presets_button.property("current") is True
    vm.set_gain(2, -15.0)                                                   # un réglage change : plus le preset
    pump(qapp, 0.2)
    assert view.current_preset() is None and view.presets_button.text().startswith("Presets")
    view.load_preset("Stream")
    pump(qapp, 0.2)
    assert view.current_preset() == "Stream"


def test_loading_a_preset_ends_the_solo(pulse, qapp):
    view, window, vm = pulse
    view.save_preset("tous")
    view.set_solo(1, True)
    pump(qapp, 0.1)
    view.load_preset("tous")
    pump(qapp, 0.2)
    assert not view.is_solo(1) and not view.patch.rows[1].controls.solo.isChecked()
    assert [strip_of(vm, i).mute for i in range(len(window.strips))] == \
        [s["mute"] for s in view.presets.get("tous")["strips"]]
