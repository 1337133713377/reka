"""Bout en bout : ReaperController (Python) ↔ pont Lua, exécuté dans un faux
REAPER (tests/fake_reaper.lua) avec Lua 5.4, la version de Lua de REAPER.

Le faux REAPER démarre sur un projet « d'utilisateur » : pistes sans nom,
piste 1 en mono sur l'entrée 1 (canal 0), pistes 2 et 3 sur 3/4 et 5/6."""

import base64
import os
import shutil
import struct
import subprocess
import time
from pathlib import Path

import pytest

from conftest import pump, wait_for

LUA = shutil.which("lua5.4") or shutil.which("lua54")
pytestmark = pytest.mark.skipif(LUA is None, reason="Lua 5.4 absent")
HERE = Path(__file__).parent


def test_bridge_end_to_end(qapp, cfg, tmp_path):
    from core.reaper_ctrl import ReaperController

    cfg["reaper"]["resource_path"] = str(tmp_path / "reaper_res")
    ctrl = ReaperController(cfg)
    events = {"tracks": [], "fail": [], "fx": [], "device": [], "project": []}
    ctrl.tracks_changed.connect(events["tracks"].append)
    ctrl.command_failed.connect(events["fail"].append)
    ctrl.installed_fx_ready.connect(events["fx"].append)
    ctrl.device_changed.connect(events["device"].append)
    ctrl.project_changed.connect(events["project"].append)

    env = ctrl.prepare_launch(Path("reaper.exe"))
    startup = tmp_path / "reaper_res" / "Scripts" / "__startup.lua"
    stop = tmp_path / "stop"
    summary_path = Path(env["REKA_IPC"]) / "fake_summary.txt"
    proc = subprocess.Popen([LUA, str(HERE / "fake_reaper.lua"), str(startup), str(stop)],
                            env={**os.environ, **env},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_for(condition, timeout=6.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pump(qapp, 0.05)
            if condition():
                return True
        return False

    def names(tracks):
        return [t.name if t is not None else None for t in tracks]

    def summary():
        return summary_path.read_text() if summary_path.is_file() else ""

    try:
        ctrl.start()
        assert ctrl.ping(6.0), "pas de battement de cœur du pont"
        # Strips : Microphone (canal 0), Musique (2), Appels (10), Bureau (18),
        # Autres 1 (4), Autres 2 (26) → pistes du projet qui écoutent ces canaux
        assert wait_for(lambda: events["tracks"] and names(events["tracks"][-1]) ==
                        ["Microphone", "Musique", None, None, "Autres 1", None]), events["tracks"][-1:]
        assert events["project"][-1] == "C:/Projets/MAIN.rpp"
        assert wait_for(lambda: events["device"]) and events["device"][-1].is_voicemeeter_insert
        mic = events["tracks"][-1][0]
        assert mic.input_channel == 0 and mic.processes_live

        # Effets sur la piste existante du micro (câblage d'origine intact)
        ctrl.add_fx(0, "VST3: Pro-Q 4 (FabFilter)")
        ctrl.add_fx(0, "VST: ReaLimit (Cockos)")
        assert wait_for(lambda: [f.display_name for f in events["tracks"][-1][0].fx] ==
                        ["Pro-Q 4 (FabFilter)", "ReaLimit (Cockos)"])
        # Latence : plugins (PDC) et carte son remontés par le pont
        assert [f.latency for f in events["tracks"][-1][0].fx] == [0, 120]
        assert ctrl.strip_latency_ms(0) == pytest.approx(2.5)
        assert ctrl.insert_strips(events["tracks"][-1], True) == {0, 1, 4}
        assert wait_for(lambda: "11.3 ms" in ctrl.latency_report()), ctrl.latency_report()
        assert "2.5 ms de plugins sur « Microphone »" in ctrl.latency_report()
        # Strip sans piste (Appels, canal 10) : la piste est créée à l'ajout
        ctrl.add_fx(2, "JS: Volume Adjustment")
        assert wait_for(lambda: events["tracks"][-1][2] is not None
                        and events["tracks"][-1][2].name == "Appels"
                        and events["tracks"][-1][2].fx[0].display_name == "Volume Adjustment")
        # Glisser-déposer : ReaLimit du micro vers Appels (en tête de chaîne)
        ctrl.move_fx(0, 1, 2, 0)
        assert wait_for(lambda: [f.display_name for f in events["tracks"][-1][2].fx] ==
                        ["ReaLimit (Cockos)", "Volume Adjustment"]
                        and [f.display_name for f in events["tracks"][-1][0].fx] ==
                        ["Pro-Q 4 (FabFilter)"]), events["fail"]
        assert events["tracks"][-1][2].fx[0].latency == 120      # le plugin lui-même a suivi
        ctrl.move_fx(2, 0, 2, 1)                 # dans sa chaîne : passe après Volume Adjustment
        assert wait_for(lambda: [f.display_name for f in events["tracks"][-1][2].fx] ==
                        ["Volume Adjustment", "ReaLimit (Cockos)"])
        ctrl.move_fx(2, 1, 0, 1, copy=True)      # copie vers le micro : l'original reste
        assert wait_for(lambda: [f.display_name for f in events["tracks"][-1][0].fx] ==
                        ["Pro-Q 4 (FabFilter)", "ReaLimit (Cockos)"]
                        and len(events["tracks"][-1][2].fx) == 2)
        ctrl.remove_fx(2, 1)
        assert wait_for(lambda: [f.display_name for f in events["tracks"][-1][2].fx] ==
                        ["Volume Adjustment"])
        assert not events["fail"]
        # Plugin inconnu → erreur remontée
        ctrl.add_fx(1, "VST3: Plugin\tqui n'existe pas")
        assert wait_for(lambda: events["fail"]) and "n'existe pas" in events["fail"][0]
        # Création interdite : erreur explicite, pas de piste
        cfg["reaper"]["manage_routing"] = False
        ctrl.add_fx(3, "JS: Volume Adjustment")
        assert wait_for(lambda: len(events["fail"]) >= 2) and "aucune piste" in events["fail"][1]

        ctrl.set_fx_enabled(0, 1, False)
        ctrl.toggle_fx_ui(0, 0)
        ctrl.set_chain_enabled(0, False)
        ctrl.remove_fx(0, 1)
        ctrl.rename_track(1, "Spotify")
        assert wait_for(lambda: (lambda t: not t[0].fx_enabled and len(t[0].fx) == 1
                                 and t[0].fx[0].open and t[1].name == "Spotify")(events["tracks"][-1]))

        ctrl.request_installed_fx()
        assert wait_for(lambda: events["fx"])
        assert events["fx"][0][0] == ("VST3: Pro-Q 4 (FabFilter)", "FabFilter Pro-Q 4.vst3")

        ctrl.open_preferences()
        assert wait_for(lambda: "action=40016" in summary())
        # Le câblage d'origine du projet n'a pas bougé (piste 1 : mono, canal 0)
        text = summary()
        assert "t1=Microphone|in0|arm1|mon1|mode0|main1|dst0" in text, text
        assert "t4=Appels|in1034|arm1|mon1|mode2|main0|dst10" in text, text

        # Ouverture d'un autre projet à chaud
        ctrl.open_project("D:/Autre/Voix.rpp")
        assert wait_for(lambda: events["project"][-1] == "D:/Autre/Voix.rpp")
        assert wait_for(lambda: names(events["tracks"][-1]) ==
                        ["Microphone", None, None, None, None, None])
        assert "opened=D:/Autre/Voix.rpp" in summary()

        ctrl.close(save_project=True)
    finally:
        stop.write_text("stop")
        proc.wait(10)

    assert "saved=0" not in summary()
    assert (Path(env["REKA_IPC"]) / "state.txt").read_text().startswith("CLOSED")


def test_spectrum_with_reaper(qapp, cfg, tmp_path):
    """Analyseur de spectre avec REAPER : l'effet « REKA Spectrum » en dernier sur
    la piste de chaque strip, caché à l'app, ses bandes relues par le pont."""
    from core.reaper_ctrl import ANALYZER_FILENAME, ReaperController

    cfg["reaper"]["resource_path"] = str(tmp_path / "reaper_res")
    ctrl = ReaperController(cfg)
    spectra, tracks, fails = [], [], []
    ctrl.spectrum_changed.connect(spectra.append)
    ctrl.tracks_changed.connect(tracks.append)
    ctrl.command_failed.connect(fails.append)
    env = ctrl.prepare_launch(Path("reaper.exe"))
    jsfx = tmp_path / "reaper_res" / "Effects" / "REKA" / ANALYZER_FILENAME
    assert jsfx.is_file() and "options:gmem=REKA_spectrum" in jsfx.read_text()
    startup = tmp_path / "reaper_res" / "Scripts" / "__startup.lua"
    stop = tmp_path / "stop"
    summary_path = Path(env["REKA_IPC"]) / "fake_summary.txt"
    proc = subprocess.Popen([LUA, str(HERE / "fake_reaper.lua"), str(startup), str(stop)],
                            env={**os.environ, **env},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_for(condition, timeout=6.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pump(qapp, 0.05)
            if condition():
                return True
        return False

    def summary():
        return summary_path.read_text() if summary_path.is_file() else ""

    try:
        ctrl.start()
        assert ctrl.ping(6.0)
        assert ctrl.has_spectrum
        pump(qapp, 0.3)
        assert not spectra                                   # rien sans demande
        ctrl.set_spectrum(True)
        # Pistes des strips Microphone (0), Musique (2), Autres 1 (4) : analysées ;
        # Appels, Bureau, Autres 2 n'ont pas de piste : muettes
        assert wait_for(lambda: spectra and spectra[-1][0] is not None)
        last = spectra[-1]
        assert last[0] == [-10.0 - 2 * b for b in range(24)]
        assert last[1] is not None and last[4] is not None
        assert last[2] is None and last[3] is None and last[5] is None
        assert wait_for(lambda: "fx1=JS:_REKA_Spectrum " in summary()), summary()
        assert not tracks[-1][0].fx                          # caché à l'app

        # Un effet ajouté passe avant l'analyseur, qui reste le dernier
        ctrl.add_fx(0, "VST3: Pro-Q 4 (FabFilter)")
        assert wait_for(lambda: "fx1=VST3:_Pro-Q_4_(FabFilter),JS:_REKA_Spectrum" in summary()), \
            summary()
        assert wait_for(lambda: [f.display_name for f in tracks[-1][0].fx] == ["Pro-Q 4 (FabFilter)"])
        ctrl.add_fx(0, "VST: ReaLimit (Cockos)")
        ctrl.move_fx(0, 0, 0, 5)                             # tout au bout de la chaîne
        assert wait_for(lambda: "fx1=VST:_ReaLimit_(Cockos),VST3:_Pro-Q_4_(FabFilter),"
                                "JS:_REKA_Spectrum" in summary()), summary()
        assert wait_for(lambda: [f.display_name for f in tracks[-1][0].fx] ==
                        ["ReaLimit (Cockos)", "Pro-Q 4 (FabFilter)"])
        ctrl.remove_fx(0, 1)                                 # l'index vise bien Pro-Q 4
        assert wait_for(lambda: [f.display_name for f in tracks[-1][0].fx] == ["ReaLimit (Cockos)"])

        # Chaîne coupée : plus d'analyse, la strip devient muette
        ctrl.set_chain_enabled(0, False)
        assert wait_for(lambda: spectra[-1][0] is None and spectra[-1][1] is not None)
        ctrl.set_chain_enabled(0, True)
        assert wait_for(lambda: spectra[-1][0] is not None)

        # Éteint : l'analyseur quitte toutes les pistes
        ctrl.set_spectrum(False)
        assert wait_for(lambda: "REKA_Spectrum" not in summary())
        ctrl.set_spectrum(True)
        assert wait_for(lambda: summary().count("JS:_REKA_Spectrum") == 3)

        # Fermeture : le projet est enregistré sans l'analyseur
        ctrl.close(save_project=True)
        assert wait_for(lambda: "REKA_Spectrum" not in summary())
        assert not fails, fails
    finally:
        stop.write_text("stop")
        proc.wait(10)


def test_share_a_chain_with_reaper(qapp, cfg, tmp_path):
    """Effets d'une strip lus dans REAPER, écrits dans un .rekafx, puis chargés sur une
    autre strip et à la place de ceux d'une troisième : réglages et bypass compris."""
    from core.chain_file import ChainFx, read_chain, write_chain
    from core.reaper_ctrl import ReaperController
    from test_rpp_import import b64_lines, reaper_blob

    cfg["reaper"]["resource_path"] = str(tmp_path / "reaper_res")
    ctrl = ReaperController(cfg)
    tracks, fails, chains, listed = [], [], [], []
    ctrl.tracks_changed.connect(tracks.append)
    ctrl.command_failed.connect(fails.append)
    ctrl.chain_ready.connect(chains.append)
    ctrl.installed_fx_ready.connect(listed.append)
    ctrl.request_chain(0)                                    # REAPER pas encore là : réponse claire
    pump(qapp, 0.05)
    assert "REAPER ne répond pas" in chains.pop().error
    env = ctrl.prepare_launch(Path("reaper.exe"))
    ipc = Path(env["REKA_IPC"])
    stop = tmp_path / "stop"
    proc = subprocess.Popen([LUA, str(HERE / "fake_reaper.lua"),
                             str(tmp_path / "reaper_res" / "Scripts" / "__startup.lua"), str(stop)],
                            env={**os.environ, **env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_for(condition, timeout=6.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pump(qapp, 0.05)
            if condition():
                return True
        return False

    def ask(strip):
        chains.clear()
        request = ctrl.request_chain(strip)
        assert wait_for(lambda: chains), "pas de réponse du pont"
        assert (chains[0].request, chains[0].strip) == (request, strip)
        return chains[0]

    def shown(strip):
        track = tracks[-1][strip]
        return [(fx.display_name, fx.enabled) for fx in track.fx] if track is not None else None

    try:
        ctrl.start()
        assert ctrl.ping(6.0)
        # Strip sans piste, puis piste sans effet
        assert ask(2).error == "Aucune piste REAPER pour cette entrée."
        assert (ask(1).effects, chains[0].error) == ((), "")

        # Micro : trois effets, dont un avec ses réglages et un en bypass
        settings = "\n".join(b64_lines(reaper_blob(struct.pack("<II", 4, 1) + b"EQ!!"
                                                   + struct.pack("<II", 0, 0))))
        first = ChainFx("VST3", "Pro-Q 4", "FabFilter", "FabFilter Pro-Q 4.vst3",
                        reaper=('<VST "VST3: Pro-Q 4 (FabFilter)" "FabFilter Pro-Q 4.vst3" 0 "" 1234 ""',
                                *settings.split("\n"), ">", "WET 0.5 0"))
        ctrl.load_chain(0, [first])
        ctrl.add_fx(0, "VST: ReaLimit (Cockos)")
        ctrl.add_fx(0, "JS: Volume Adjustment")
        assert wait_for(lambda: tracks[-1][0] and len(tracks[-1][0].fx) == 3), fails
        ctrl.set_fx_enabled(0, 1, False)
        ctrl.set_spectrum(True)                              # l'analyseur ne part pas avec la chaîne
        assert wait_for(lambda: shown(0)[1:2] == [("ReaLimit (Cockos)", False)])
        assert wait_for(lambda: "REKA_Spectrum" in (ipc / "fake_summary.txt").read_text())

        reply = ask(0)
        assert [(fx.kind, fx.name, fx.vendor, fx.enabled) for fx in reply.effects] == [
            ("VST3", "Pro-Q 4", "FabFilter", True), ("VST2", "ReaLimit", "Cockos", False),
            ("JS", "volume", "", True)]
        assert reply.effects[0].reaper[-2:] == ("WET 0.5 0", "WAK 0 0")
        assert reply.effects[0].state_bytes() == b"RK31\x04\0\0\0EQ!!\0\0\0\0"

        # Fichier partagé, puis chargé sur une strip sans piste : elle est créée
        chain = write_chain(tmp_path / "Voix radio", reply.effects, "reaper")
        ctrl.request_installed_fx()
        assert wait_for(lambda: listed)
        assert [check.status for check in ctrl.check_chain(list(chain.effects))] == ["present"] * 3
        count = "tracks=4 "
        ctrl.load_chain(2, list(read_chain(tmp_path / "Voix radio.rekafx").effects))
        wanted = [("Pro-Q 4 (FabFilter)", True), ("ReaLimit (Cockos)", False), ("Volume Adjustment", True)]
        assert wait_for(lambda: shown(2) == wanted), (shown(2), fails)
        assert wait_for(lambda: count in (ipc / "fake_summary.txt").read_text())   # piste provisoire retirée
        assert ask(2).effects == chain.effects               # rien ne s'est perdu en route

        # Musique : son effet est remplacé par la chaîne, l'analyseur reste en dernier
        ctrl.add_fx(1, "VST: ReaLimit (Cockos)")
        assert wait_for(lambda: shown(1) == [("ReaLimit (Cockos)", True)])
        ctrl.load_chain(1, [chain.effects[2], chain.effects[0]], replace=True)
        assert wait_for(lambda: shown(1) == [("Volume Adjustment", True), ("Pro-Q 4 (FabFilter)", True)]), \
            (shown(1), fails)
        assert wait_for(lambda: "fx2=JS:_Volume_Adjustment,VST3:_Pro-Q_4_(FabFilter),JS:_REKA_Spectrum"
                        in (ipc / "fake_summary.txt").read_text())

        # Venu du moteur REKA (sans bloc REAPER) : ajouté par son nom, puis ses réglages
        foreign = ChainFx("VST2", "ReaLimit", "Cockos", "realimit.dll", enabled=False,
                          state=base64.b64encode(b"RKC2" + b"LIMIT").decode())
        ctrl.load_chain(4, [foreign])
        assert wait_for(lambda: shown(4) == [("ReaLimit (Cockos)", False)]), fails
        assert "TElNSVQ=" in ask(4).effects[0].reaper        # « LIMIT » en base64
        assert not fails
        # Plugin absent : l'erreur le nomme, et les effets en place ne sont pas retirés
        ctrl.load_chain(4, [ChainFx("VST3", "Fantôme", state=foreign.state)], replace=True)
        assert wait_for(lambda: len(fails) == 2), fails
        assert "Fantôme" in fails[0] and "tes effets sont gardés" in fails[1]
        assert shown(4) == [("ReaLimit (Cockos)", False)]
        assert not list(ipc.glob("load_*.txt"))              # chaque fichier déposé a été effacé
    finally:
        stop.write_text("stop")
        proc.wait(10)


def test_label_follows_the_plugin_with_reaper(qapp, cfg, tmp_path):
    """Surnom et couleur d'un plugin : rangés dans le projet REAPER, ils le suivent quand il
    est déplacé, copié ou partagé, et s'en vont avec lui."""
    from core.chain_file import ChainFx, read_chain, write_chain
    from core.reaper_ctrl import ReaperController

    cfg["reaper"]["resource_path"] = str(tmp_path / "reaper_res")
    ctrl = ReaperController(cfg)
    tracks, fails, chains, listed = [], [], [], []
    ctrl.tracks_changed.connect(tracks.append)
    ctrl.command_failed.connect(fails.append)
    ctrl.chain_ready.connect(chains.append)
    ctrl.installed_fx_ready.connect(listed.append)
    env = ctrl.prepare_launch(Path("reaper.exe"))
    summary = Path(env["REKA_IPC"]) / "fake_summary.txt"
    stop = tmp_path / "stop"
    proc = subprocess.Popen([LUA, str(HERE / "fake_reaper.lua"),
                             str(tmp_path / "reaper_res" / "Scripts" / "__startup.lua"), str(stop)],
                            env={**os.environ, **env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def shown(strip):
        track = tracks[-1][strip] if tracks else None
        return [(fx.label, fx.color) for fx in track.fx] if track is not None else None

    def becomes(strip, wanted):
        assert wait_for(qapp, lambda: shown(strip) == wanted), (shown(strip), wanted, fails)

    def stored(count):
        assert wait_for(qapp, lambda: summary.is_file() and f"labels={count}\n" in summary.read_text())

    voice, plain, limit = ("Ma voix claire é", "#3b82f6"), ("Pro-Q 4 (FabFilter)", ""), ("Plafond", "")
    limiter = ("ReaLimit (Cockos)", "")
    try:
        ctrl.start()
        assert ctrl.ping(10.0) and ctrl.can_label_fx
        for name in ("VST3: Pro-Q 4 (FabFilter)", "VST3: Pro-Q 4 (FabFilter)", "VST: ReaLimit (Cockos)"):
            ctrl.add_fx(0, name)
        becomes(0, [plain, plain, limiter])
        # Un seul des deux Pro-Q change ; son vrai nom reste connu
        ctrl.set_fx_label(0, 1, " Ma voix\tclaire é ", "#3B82F6")
        becomes(0, [plain, voice, limiter])
        assert tracks[-1][0].fx[1].display_name == "Pro-Q 4 (FabFilter)"
        ctrl.move_fx(0, 1, 0, 0)                             # dans sa chaîne
        becomes(0, [voice, plain, limiter])
        ctrl.move_fx(0, 0, 2, 0)                             # vers une entrée sans piste
        becomes(2, [voice])
        becomes(0, [plain, limiter])
        ctrl.move_fx(2, 0, 0, 1, copy=True)                  # copie : chacun le sien ensuite
        becomes(0, [plain, voice, limiter])
        ctrl.set_fx_label(2, 0, "Autre", "")
        becomes(2, [("Autre", "")])
        assert shown(0) == [plain, voice, limiter]
        stored(2)

        # Chaîne partagée : dans le fichier, puis sur une autre entrée, à la bonne place
        ctrl.request_chain(0)
        assert wait_for(qapp, lambda: chains) and not chains[0].error
        write_chain(tmp_path / "voix", chains[0].effects, "reaper")
        loaded = list(read_chain(tmp_path / "voix.rekafx").effects)
        assert [(fx.alias, fx.color) for fx in loaded] == [("", ""), voice, ("", "")]
        ctrl.load_chain(1, loaded, replace=True)
        becomes(1, [plain, voice, limiter])
        # Effet venu d'un autre moteur : ajouté par son nom, son surnom aussi
        ctrl.request_installed_fx()
        assert wait_for(qapp, lambda: listed)
        ctrl.load_chain(4, [ChainFx("VST2", "ReaLimit", "Cockos", "realimit.dll", alias=limit[0])])
        becomes(4, [limit])
        stored(4)

        # Retiré, ou remplacé par une chaîne sans surnom : rien ne reste dans le projet
        ctrl.remove_fx(4, 0)
        becomes(4, [])
        ctrl.load_chain(1, [loaded[0]], replace=True)
        becomes(1, [plain])
        ctrl.set_fx_label(2, 0, "", "")
        becomes(2, [plain])
        stored(1)
        assert not fails
        ctrl.set_fx_label(0, 7, "Personne", "")              # plugin parti entre-temps
        assert wait_for(qapp, lambda: fails) and "introuvable" in fails[0]
    finally:
        stop.write_text("stop")
        proc.wait(10)
        ctrl.close(save_project=False)
