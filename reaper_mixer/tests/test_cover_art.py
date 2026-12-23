"""Pochette de l'album pour Discord : choix du bon morceau, recherche en arrière-plan."""

import threading

import pytest

from conftest import pump, wait_for
from core import config, cover_art
from core.cover_art import CoverFinder, best_cover, candidates
from core.discord_rpc import LIVE_MUSIC, LIVE_VST, DiscordStatus, Presence, presence_from_config
from core.media import MediaInfo


def track(title, artist, album="Album", cover="https://img.example/a.jpg"):
    """Un morceau, comme dans la réponse de Deezer."""
    return {"title": title, "artist": {"name": artist}, "album": {"title": album, "cover_big": cover}}


def test_candidates():
    assert candidates(MediaInfo("One More Time", "Daft Punk")) == [("Daft Punk", "One More Time")]
    assert candidates(MediaInfo("Get Lucky (feat. Pharrell) [Live]", "Daft Punk")) == [
        ("Daft Punk", "Get Lucky")]
    # Spotify : version après le tiret ; YouTube : artiste avant le tiret
    assert candidates(MediaInfo("Heroes - Remastered 2017", "David Bowie"))[0] == ("David Bowie", "Heroes")
    assert candidates(MediaInfo("Daft Punk - One More Time (Official Video)", "DaftPunkVEVO")) == [
        ("DaftPunk", "Daft Punk"), ("Daft Punk", "One More Time")]
    assert candidates(MediaInfo("Justice - Genesis", "Justice - Topic"))[0] == ("Justice", "Genesis")
    # Pas d'artiste, donc pas de recherche : une vidéo quelconque n'est pas envoyée
    assert candidates(MediaInfo("Ma vidéo de vacances")) == []
    assert candidates(MediaInfo("(Intro)", "Alt-J")) == [("Alt-J", "(Intro)")]


def test_best_cover_only_accepts_the_same_song():
    results = [track("One More Time", "Un groupe de reprises", cover="https://img/reprise.jpg"),
               track("One More Time (Radio Edit)", "Daft Punk", "Compilation", "https://img/compil.jpg"),
               track("One More Time", "Daft Punk", "Discovery", "https://img/discovery.jpg")]
    assert best_cover(results, "Daft Punk", "One More Time", "Discovery") == "https://img/discovery.jpg"
    assert best_cover(results, "daft punk", "one more time") == "https://img/compil.jpg"
    assert best_cover(results, "Daft Punk", "Aerodynamic") == ""
    assert best_cover(results, "Daft Pun", "One More Time") == ""              # mots entiers
    # « Titre 2 » est un autre morceau ; un collectif se reconnaît à l'album
    results = [track("Bande organisée", "Vernis Rouge", "Bande organisée", "https://img/reprise.jpg"),
               track("Bande organisée 2", "Jul", "Bande organisée 2", "https://img/suite.jpg"),
               track("Bande organisée", "13 Organisé", "13 Organisé", "https://img/13.jpg")]
    assert best_cover(results, "Jul, SCH", "Bande organisée", "13 Organisé") == "https://img/13.jpg"
    assert best_cover(results, "Jul, SCH", "Bande organisée") == ""
    assert best_cover(results, "Jul, SCH", "Bande organisée", "Bande organisée") == ""
    assert best_cover([track("Heroes - 2017 Remaster", "David Bowie")], "David Bowie", "Heroes")
    # Accents, casse, plusieurs artistes
    assert best_cover([track("Néons de Minuit", "Les Ondes")], "LES ONDES, Zerka", "neons de minuit")
    # Réponses abîmées ou adresse refusée par Discord : ignorées
    for bad in ({}, {"title": "A", "artist": None, "album": []}, track("A", "B", cover=None),
                track("A", "B", cover="http://img/a.jpg"), track("A", "B", cover="https://" + "x" * 300)):
        assert best_cover([bad], "B", "A") == ""


def test_finder_searches_once(qapp):
    queries, found, gate = [], [], threading.Event()

    def search(query):
        queries.append(query)
        gate.wait(5)
        return [track("One More Time", "Daft Punk")]

    finder = CoverFinder(search)
    finder.found.connect(lambda: found.append(1))
    song = MediaInfo("One More Time", "Daft Punk", playing=True)
    assert finder.lookup(song) is None and finder.lookup(song) is None     # en cours
    gate.set()
    assert wait_for(qapp, lambda: found)
    assert finder.lookup(song) == "https://img.example/a.jpg"
    assert finder.lookup(MediaInfo("One More Time", "Daft Punk", cover=b"png")) == "https://img.example/a.jpg"
    assert queries == ["Daft Punk One More Time"] and found == [1]
    assert finder.lookup(MediaInfo("Ma vidéo de vacances")) == "" and len(queries) == 1


def test_finder_network_error_is_retried_later(qapp, monkeypatch):
    calls, found = [], []

    def search(query):
        calls.append(query)
        raise OSError("hors ligne")

    monkeypatch.setattr(cover_art, "ERROR_CACHE_S", 0.3)
    finder = CoverFinder(search)
    finder.found.connect(lambda: found.append(1))
    song = MediaInfo("One More Time", "Daft Punk")
    assert finder.lookup(song) is None
    assert wait_for(qapp, lambda: found)
    assert finder.lookup(song) == "" and len(calls) == 1
    assert wait_for(qapp, lambda: finder.lookup(song) is None)
    assert wait_for(qapp, lambda: len(found) == 2)


def test_search_reads_deezer_answer(monkeypatch):
    import io

    opened = []

    class Opener:
        def __init__(self, body):
            self.body = body

        def open(self, request, timeout):
            opened.append(request.full_url)
            return io.BytesIO(self.body)

    monkeypatch.setattr(cover_art.urllib.request, "build_opener",
                        lambda: Opener(b'{"data": [{"title": "A"}, 3], "total": 2}'))
    assert cover_art.search_deezer("Les Ondes & Néons") == [{"title": "A"}]
    assert opened == ["https://api.deezer.com/search?q=Les+Ondes+%26+N%C3%A9ons&limit=25"]
    monkeypatch.setattr(cover_art.urllib.request, "build_opener",
                        lambda: Opener(b'{"error": {"type": "Exception", "message": "Quota limit exceeded"}}'))
    with pytest.raises(ValueError, match="Quota"):
        cover_art.search_deezer("x")


def test_profile_image(cfg):
    song = MediaInfo("Néons de minuit", "Les Ondes", "Nuit blanche", playing=True)
    url = "https://img.example/nuit.jpg"

    def assets(**values):
        return presence_from_config(cfg, "Voicemeeter", **values).activity()["assets"]

    reka = f"REKA {config.APP_VERSION}"
    cfg["discord"]["live"] = LIVE_VST                 # musique pas choisie : le logo seul
    assert assets(music=song, effects=4, cover=url) == {"large_image": "reka", "large_text": reka}
    cfg["discord"]["live"] = LIVE_MUSIC               # pochette en grand, logo en petit rond
    assert assets(music=song, effects=4, cover=url) == {
        "large_image": url, "large_text": "Nuit blanche",
        "small_image": "reka", "small_text": f"{reka} · 4 VST actifs"}
    assert "small_image" not in assets(music=song, effects=4)               # pochette introuvable
    assert assets(cover=url) == {"large_image": "reka", "large_text": reka}      # rien ne joue
    assert "large_text" not in Presence(cover=url).activity()["assets"]     # album inconnu


def test_console_shows_cover_on_profile(qapp, cfg):
    from core.demo import DemoProcesses, DemoReaper, DemoVoicemeeter
    from core.discord_rpc import DemoDiscord, DiscordSettings
    from core.media import DemoMedia
    from ui.main_window import MainWindow

    queries = []

    def search(query):
        queries.append(query)
        return [track("Néons de minuit", "Les Ondes", "Nuit blanche", "https://img/nuit.jpg")]

    discord = DemoDiscord(DiscordSettings.from_config(cfg))
    window = MainWindow(cfg=cfg, vm=DemoVoicemeeter(cfg), reaper=DemoReaper(cfg), processes=DemoProcesses(),
                        persist=False, media=DemoMedia(), discord=discord, covers=CoverFinder(search))
    try:
        pump(qapp, 0.2)
        assert queries == []                          # musique pas choisie : rien n'est cherché
        cfg["discord"]["live"] = LIVE_MUSIC
        window.apply_discord()
        assert wait_for(qapp, lambda: discord.presence.cover == "https://img/nuit.jpg")
        assert (discord.presence.details, discord.presence.state) == ("♪ Néons de minuit", "Les Ondes")
        assert discord.presence.album == "Nuit blanche"

        window._media.next()                          # inconnu de Deezer : logo de REKA seul
        assert wait_for(qapp, lambda: discord.presence.details == "♪ Ligne de basse")
        assert discord.presence.cover == "" and len(queries) == 2
        window._media.previous()
        assert discord.presence.cover == "https://img/nuit.jpg"       # déjà cherchée
        window._media.play_pause()                    # en pause : plus de pochette
        assert discord.presence.cover == "" and not discord.presence.details.startswith("♪")
        assert len(queries) == 2

        # Discord fermé : rien n'est cherché ; à son ouverture, la pochette arrive
        window._media.play_pause()
        discord._set_status(DiscordStatus())
        window._media.next()
        window._media.next()
        pump(qapp, 0.1)
        assert discord.presence.details == "♪ Retour au calme" and len(queries) == 2
        discord._set_status(DiscordStatus(True))
        assert wait_for(qapp, lambda: len(queries) == 3)
    finally:
        window.close()
