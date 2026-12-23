"""
Thème qui suit la musique, profil Discord vivant et mode léger en jeu : ce que
REKA montre change tout seul, sans jamais toucher à la config ni au son.
"""

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

from conftest import pump, wait_for
from core.discord_rpc import (DEFAULT_LINES, LIVE_MUSIC, LIVE_TEXT, LIVE_VST, DiscordClient, DiscordSettings,
                              Presence, live_mode, presence_from_config, shows_music)
from core.game_mode import NOT_GAMES, Foreground, GameWatcher, is_game, read_foreground
from core.media import MediaInfo
from ui import cover_theme, styles
from ui.cover_theme import cover_accent

SCREEN = (0, 0, 1920, 1080)
GAME = Foreground(SCREEN, SCREEN, r"D:\Jeux\eldenring.exe", "ELDEN RING")


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(cover_theme, "COVER_DELAY_MS", 10)
    monkeypatch.setattr(cover_theme, "NO_COVER_DELAY_MS", 30)
    yield
    styles.set_cover_accent(None)
    styles.set_light_mode(False, {})


def _png(paint, size=300) -> bytes:
    image = QImage(size, size, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    paint(painter, image.rect())
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def _flat(color, spot=None, share=0.2) -> bytes:
    def paint(p, rect):
        p.fillRect(rect, QColor(color))
        if spot:
            p.fillRect(QRect(0, 0, rect.width(), round(rect.height() * share)), QColor(spot))
    return _png(paint)


def _hue(value: str) -> float:
    return QColor(value).getHslF()[0] * 360


# -------------------------------------------------------- couleur de la pochette
def test_cover_accent(qapp):
    assert abs(_hue(cover_accent(_flat("#1040c0"))) - _hue("#1040c0")) < 4
    # Une tache de couleur sur du noir, du blanc ou du gris : c'est elle qu'on retient
    for background in ("#000000", "#ffffff", "#808080"):
        accent = cover_accent(_flat(background, "#e0301a"))
        assert min(_hue(accent), 360 - _hue(accent)) < 12, (background, accent)      # le rouge fait le tour
    assert abs(_hue(cover_accent(_flat("#20a040", "#e0301a", 0.15))) - _hue("#20a040")) < 6
    # Sans couleur, ou illisible : les couleurs de l'utilisateur restent
    for cover in (_flat("#777777"), _flat("#050505"), _flat("#ffffff"), _flat("#111111", "#ff0000", 0.01),
                  b"", b"pas une image", b"\x89PNG\r\n\x1a\n" + b"\0" * 40):
        assert cover_accent(cover) is None

    def gradient(p, rect):
        colors = QLinearGradient(0, 0, rect.width(), 0)
        colors.setColorAt(0, QColor("#0a5f6b"))
        colors.setColorAt(1, QColor("#1bb0c4"))
        p.fillRect(rect, colors)
    assert 170 < _hue(cover_accent(_png(gradient, 1200))) < 205


def test_cover_palette_stays_readable(qapp):
    """Toutes les teintes, sur chaque thème sombre ou clair : accent et textes lisibles."""
    themes = [*styles.THEMES, *styles.PALETTES, "#ff00aa"]
    for theme in themes:
        original = styles.theme_palette(theme)[1]
        for accent in ("#0a0aa0", "#f2e600", "#e01020", "#10c040", "#f5f5ff", "#301008"):
            palette = styles.cover_palette(original, accent)
            assert set(styles._THEMED) <= set(palette)
            column = QColor(palette["BG_COLUMN"])
            assert styles.contrast(QColor(palette["GREEN_NEON"]), column) >= 4.4, (theme, accent)
            assert styles.contrast(QColor(palette["ON_ACCENT"]), QColor(palette["GREEN_NEON"])) >= 4.4
            before = styles.contrast(QColor(original["TEXT_PRIMARY"]), QColor(original["BG_COLUMN"]))
            assert styles.contrast(QColor(palette["TEXT_PRIMARY"]), column) >= min(before * 0.85, 7), (theme, accent)
            # Un thème clair reste clair, un thème sombre reste sombre
            assert (styles.luminance(column) > 0.4) == (styles.luminance(QColor(original["BG_COLUMN"])) > 0.4)


# --------------------------------------------------------- thème et musique
def test_theme_follows_the_music(qapp, mixer):
    window, _vm, _reaper = mixer
    window._cfg["ui"]["theme"] = "studio"
    window.apply_appearance()
    own = styles.GREEN_NEON
    saved = json.dumps(window._cfg["ui"], sort_keys=True)
    window._media.next()                              # sans l'option : rien ne change
    pump(qapp, 0.1)
    assert styles.GREEN_NEON == own

    window._cfg["ui"]["music_theme"] = True
    window.apply_appearance()                         # allumée : la pochette en cours, tout de suite
    first = styles.GREEN_NEON
    assert first != own and first in qapp.styleSheet()
    window._media.next()
    assert wait_for(qapp, lambda: styles.GREEN_NEON not in (own, first))
    second = styles.GREEN_NEON
    # Pause : la pochette est encore affichée, ses couleurs aussi
    window._media.play_pause()
    pump(qapp, 0.1)
    assert styles.GREEN_NEON == second
    # Plus rien ne joue : les couleurs de l'utilisateur reviennent
    window._on_media(None)
    assert wait_for(qapp, lambda: styles.GREEN_NEON == own) and styles.current_theme() == "studio"
    window._on_media(MediaInfo("Noir et blanc", cover=_flat("#888888")))
    pump(qapp, 0.1)
    assert styles.GREEN_NEON == own
    window._on_media(MediaInfo("Rouge", cover=_flat("#d02020")))
    assert wait_for(qapp, lambda: styles.GREEN_NEON != own)
    # Autre thème choisi pendant ce temps : retenu, et montré dès que l'option est éteinte
    window._cfg["ui"]["theme"] = "nord" if "nord" in styles.PALETTES else "violet"
    window.apply_appearance()
    assert styles.GREEN_NEON != own
    window._cfg["ui"]["theme"] = "studio"
    window._cfg["ui"]["music_theme"] = False
    window.apply_appearance()
    assert styles.GREEN_NEON == own
    window._cfg["ui"].pop("music_theme")
    before = json.loads(saved)
    before.pop("music_theme", None)
    assert window._cfg["ui"] == before                # rien d'écrit dans la config


def test_cover_that_comes_late_does_not_flash(qapp):
    seen = []
    theme = cover_theme.CoverTheme()
    theme.changed.connect(lambda: seen.append(theme.accent))
    theme.configure(True, _flat("#1040c0"))
    blue = theme.accent
    assert blue and not seen                          # à l'allumage, l'appelant réapplique lui-même
    theme.set_cover(b"")                              # titre suivant : pochette pas encore là
    theme.set_cover(_flat("#d02020"))
    assert wait_for(qapp, lambda: seen)
    pump(qapp, 0.1)
    assert len(seen) == 1 and seen[0] not in (None, blue)
    theme.hold(True)
    theme.set_cover(_flat("#20a040"))
    pump(qapp, 0.06)
    assert len(seen) == 1                             # mode léger : pas de recoloriage
    theme.hold(False)
    assert wait_for(qapp, lambda: len(seen) == 2) and 120 < _hue(seen[1]) < 150


def test_music_is_read_even_when_the_player_is_hidden(qapp, mixer, monkeypatch):
    window, _vm, _reaper = mixer
    calls = []
    monkeypatch.setattr(window._media, "start", lambda: calls.append("start"))
    monkeypatch.setattr(window._media, "stop", lambda: calls.append("stop"))

    def last(**changes):
        window._cfg["ui"].update(show_media=False, music_theme=changes.get("theme", False))
        window._cfg["discord"].update(live=changes.get("live", ""), rich_presence=changes.get("presence", True))
        calls.clear()
        window._update_media()
        return calls[-1]

    assert last() == "stop" and last(theme=True) == "start" and last(live=LIVE_MUSIC) == "start"
    assert last(live=LIVE_MUSIC, presence=False) == "stop"        # Rich Presence éteinte : rien n'est lu
    assert window.master.media.isHidden()


# ------------------------------------------------------------ profil Discord
def test_live_mode_choice(cfg):
    from core import config

    assert {key: config.default_config()["discord"][key] for key in DEFAULT_LINES} == DEFAULT_LINES
    assert live_mode(cfg) == LIVE_VST and not shows_music(cfg)     # la musique : seulement si on la choisit
    cfg["discord"]["details"] = "En live"
    assert live_mode(cfg) == LIVE_TEXT                             # texte écrit par l'utilisateur : gardé
    cfg["discord"]["live"] = LIVE_MUSIC
    assert live_mode(cfg) == LIVE_MUSIC and shows_music(cfg)
    cfg["discord"]["rich_presence"] = False
    assert not shows_music(cfg)
    cfg["discord"]["live"] = "n'importe quoi"
    assert live_mode(cfg) == LIVE_TEXT and live_mode({}) == LIVE_VST


def test_live_lines(cfg):
    song = MediaInfo("Néons de minuit", "Les Ondes", playing=True)

    def lines(**values):
        presence = presence_from_config(cfg, "Voicemeeter", 5, **values)
        assert presence.start == 5
        return presence.details, presence.state

    assert lines(effects=5) == ("5 VST actifs", "talking") and lines(effects=1)[0] == "1 VST actif"
    assert lines(effects=0) == ("Vst", "talking") and lines(music=song, effects=2)[0] == "2 VST actifs"
    cfg["discord"]["live"] = LIVE_MUSIC
    assert lines(music=song, effects=2) == ("♪ Néons de minuit", "Les Ondes")
    assert lines(music=MediaInfo("Vidéo", playing=True)) == ("♪ Vidéo", "talking")
    assert lines(music=MediaInfo("Vidéo", "X"), effects=2) == ("2 VST actifs", "talking")       # en pause
    assert len(lines(music=MediaInfo("a" * 500, "b" * 500, playing=True))[0]) == 128
    cfg["discord"]["live"] = LIVE_TEXT
    assert lines(music=song, effects=2) == ("Vst", "talking")


def test_profile_follows_effects_and_music(qapp, mixer):
    from core.discord_rpc import DemoDiscord

    window, _vm, reaper = mixer
    window._discord = discord = DemoDiscord()
    reaper.set_chain_enabled(0, True)
    assert wait_for(qapp, lambda: window.active_effects() > 1)
    count = window.active_effects()
    assert count == sum(fx.enabled for track in reaper.strip_tracks if track for fx in track.fx) > 1
    assert discord.presence.details == f"{count} VST actifs"
    reaper.set_fx_enabled(0, 0, not reaper.strip_tracks[0].fx[0].enabled)
    assert wait_for(qapp, lambda: window.active_effects() != count)
    assert discord.presence.details == f"{window.active_effects()} VST actifs" != f"{count} VST actifs"
    reaper.set_chain_enabled(0, False)                # chaîne coupée : plus rien d'actif
    assert wait_for(qapp, lambda: window.active_effects() == 0) and discord.presence.details == "Vst"
    window._cfg["discord"]["live"] = LIVE_MUSIC
    window.apply_discord()
    song = window._media.current
    assert (discord.presence.details, discord.presence.state) == (f"♪ {song.title}", song.artist)
    window._media.next()
    assert discord.presence.details == f"♪ {window._media.current.title}" != f"♪ {song.title}"
    window._media.play_pause()
    assert discord.presence.details == "Vst"


def test_presence_respects_discord_rate_limit(monkeypatch):
    from core import discord_rpc

    clock = [100.0]
    monkeypatch.setattr(discord_rpc.time, "monotonic", lambda: clock[0])
    client, sent = DiscordClient(DiscordSettings("1")), []

    class Session:
        def request(self, _command, args):
            sent.append(args.get("activity", {}).get("details"))

    last = None
    for n in range(12):                               # douze morceaux passés d'affilée
        client.set_presence(Presence(details=f"Titre {n}"))
        last = client._send_presence(Session(), last)
    assert sent == ["Titre 0", "Titre 1", "Titre 2", "Titre 3"]
    client.set_presence(None)                         # effacer l'activité n'attend pas
    last = client._send_presence(Session(), last)
    assert sent[-1] is None and last is None
    client.set_presence(Presence(details="Titre 11"))
    assert client._send_presence(Session(), last) is None
    clock[0] += 21                                    # plus tard : le dernier morceau, et lui seul
    client._send_presence(Session(), last)
    assert sent[-1] == "Titre 11" and len(sent) == 6


# ------------------------------------------------------------- mode léger
def test_what_is_a_game():
    from dataclasses import replace

    assert is_game(GAME) and is_game(replace(GAME, program=""))    # anti-triche : programme inconnu
    assert is_game(replace(GAME, window=(-1, -1, 1921, 1081)))
    second = (1920, 0, 4480, 1440)
    assert is_game(replace(GAME, window=second, screen=second))
    for front in (None, replace(GAME, window=(0, 0, 1920, 1040)),  # s'arrête à la barre des tâches
                  replace(GAME, window=(100, 100, 1380, 820)), replace(GAME, framed=True),
                  replace(GAME, own=True), replace(GAME, own=True, exclusive=True),
                  replace(GAME, window_class="WorkerW"), replace(GAME, program=r"C:\Chrome\chrome.EXE"),
                  replace(GAME, program="VLC.exe"), replace(GAME, window=(0, 0, 0, 0), screen=(0, 0, 0, 0))):
        assert not is_game(front), front
    assert is_game(replace(GAME, exclusive=True, framed=True, window=(0, 0, 10, 10)))
    assert all(name == name.lower() and not name.endswith(".exe") for name in NOT_GAMES)


def test_watcher_reports_changes_only(qapp):
    front, seen = [None], []

    def read():
        if isinstance(front[0], Exception):
            raise front[0]
        return front[0]

    watcher = GameWatcher(read)
    watcher.changed.connect(seen.append)
    for state in (None, GAME, GAME, OSError("fenêtre fermée"), OSError("encore"), GAME):
        front[0] = state
        watcher.check()
    assert seen == [True, False, True]
    watcher.stop()
    assert seen[-1] is False and not watcher.playing
    import sys
    if sys.platform == "win32":                       # la vraie fenêtre au premier plan : sans erreur
        read_foreground()
    else:
        assert read_foreground() is None


def test_light_mode_slows_the_display_only(qapp, mixer, monkeypatch):
    window, vm, reaper = mixer
    window._cfg["ui"].update(interface="winamp", animations="on")
    window.apply_appearance()
    drawn, spectrum = [], []
    monkeypatch.setattr(window.strips[0], "set_levels", lambda levels: drawn.append(levels))
    monkeypatch.setattr(window.strips[0], "spectrum_shown", lambda: True)
    monkeypatch.setattr(window.strips[0].spectrum, "set_bands", lambda bands: spectrum.append(bands))
    front = [GAME]
    window._games._read = lambda: front[0]
    window._games.check()
    assert styles.LIGHT_MODE and not styles.animations("reduced")
    drawn.clear()
    from core.voicemeeter_ctrl import MixerLevels
    from ui import main_window

    monkeypatch.setattr(main_window, "LIGHT_DISPLAY_S", 60.0)     # même sur une machine très lente
    levels = MixerLevels(strips=[(-10.0, -10.0)] * 6, master=(-10.0, -10.0))
    window._drawn_at.clear()
    for _ in range(20):                               # vingt relevés d'un coup : un seul dessin
        window._on_levels(levels)
        window._on_spectrum([[-10.0] * 24] * 6)
    assert len(drawn) == 1 and len(spectrum) == 1
    # Les commandes et l'état des strips passent sans attendre
    vm.set_mute(1, True)
    assert wait_for(qapp, window.strips[1].mute.isChecked)
    window.apply_appearance()                         # un réglage changé en jeu ne rallume rien
    assert not styles.animations("reduced") and window._cfg["ui"]["animations"] == "on"
    # Retour sur REKA : tout redevient comme avant
    front[0] = None
    window._games.check()
    assert not styles.LIGHT_MODE and styles.animations()
    drawn.clear()
    for _ in range(5):
        window._on_levels(levels)
    assert len(drawn) >= 5
    # Option éteinte en plein jeu : effet immédiat
    front[0] = GAME
    window._games.check()
    window._cfg["ui"]["game_mode"] = False
    window.apply_appearance()
    assert not styles.LIGHT_MODE and not window._games._timer.isActive()


# --------------------------------------------------------------- réglages
def test_console_settings(qapp, mixer):
    from core.discord_rpc import DemoDiscord
    from ui.settings_dialog import SettingsDialog

    window, vm, reaper = mixer
    window._discord = discord = DemoDiscord()
    dialog = SettingsDialog(window._cfg, None, reaper, vm, window, persist=False, discord=discord)
    dialog.appearanceChanged.connect(window.apply_appearance)
    dialog.discordChanged.connect(window.apply_discord)
    assert not dialog.music_theme.isChecked() and dialog.game_mode.isChecked()
    dialog.music_theme.setChecked(True)
    dialog.game_mode.setChecked(False)
    assert window._cfg["ui"]["music_theme"] is True and window._cfg["ui"]["game_mode"] is False
    assert window._cover_theme.accent and not window._games._timer.isActive()
    dialog.music_theme.setChecked(False)
    assert window._cover_theme.accent is None

    assert dialog.discord_live.currentData() == LIVE_VST and "ni ta musique" in dialog.discord_live_hint.text()
    dialog.discord_live.setCurrentIndex(dialog.discord_live.findData(LIVE_MUSIC))
    dialog.discord_live.activated.emit(dialog.discord_live.currentIndex())
    assert window._cfg["discord"]["live"] == LIVE_MUSIC and discord.presence.details.startswith("♪ ")
    assert "titre et l'artiste" in dialog.discord_live_hint.text()
    # Son propre texte, sans avoir choisi de mode : il est montré
    window._cfg["discord"]["live"] = ""
    dialog._set_discord("details", "En live")
    assert dialog.discord_live.currentData() == LIVE_TEXT and discord.presence.details == "En live"
    dialog.close()
    dialog.deleteLater()


def test_pulse_settings(qapp, mixer):
    from core.discord_rpc import DemoDiscord

    window, _vm, _reaper = mixer
    window._discord = discord = DemoDiscord()
    window.set_view("pulse")
    settings = window.pulse.settings
    settings.music_theme_check.setChecked(True)
    settings.game_check.setChecked(False)
    assert window._cfg["ui"]["music_theme"] is True and window._cfg["ui"]["game_mode"] is False
    assert window._cover_theme.accent
    settings.live_choice.setCurrentIndex(settings.live_choice.findData(LIVE_MUSIC))
    settings.live_choice.activated.emit(settings.live_choice.currentIndex())
    assert window._cfg["discord"]["live"] == LIVE_MUSIC and discord.presence.details.startswith("♪ ")
    settings.presence_check.setChecked(False)
    assert window._cfg["discord"]["rich_presence"] is False and not settings.live_choice.isEnabled()
    # Changé dans la fenêtre des réglages complets : la page suit
    window._cfg["ui"].update(music_theme=False, game_mode=True)
    window._cfg["discord"].update(live=LIVE_VST, rich_presence=True)
    window.apply_appearance()
    window._pulse_call("rebuild")
    assert not settings.music_theme_check.isChecked() and settings.game_check.isChecked()
    assert settings.live_choice.currentData() == LIVE_VST and settings.live_choice.isEnabled()
    window.set_view("console")


def test_shared_config_never_turns_music_sharing_on(cfg, tmp_path):
    from core import backup

    cfg["discord"]["live"] = LIVE_MUSIC
    backup.export_backup(cfg, tmp_path / "ami.reka")
    data = backup.read_backup(tmp_path / "ami.reka")
    assert "live" not in data.config["discord"]
    data.config["discord"]["live"] = LIVE_MUSIC       # fichier retouché à la main
    cfg["discord"]["live"] = LIVE_VST
    backup.import_backup(cfg, data, [])
    assert cfg["discord"]["live"] == LIVE_VST
    assert Path(tmp_path / "ami.reka").is_file()
