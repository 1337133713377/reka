"""
Moteurs simulés pour le mode démo (`--demo`) et l'auto-test (`--selftest`).

Mêmes signaux et méthodes que VoicemeeterController / ReaperController /
ProcessManager : l'interface tourne sans Voicemeeter ni REAPER, avec des
niveaux animés. Pratique pour découvrir la console ou vérifier un build.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from core.chain_file import ChainReply
from core.effects import (HOST_REAPER, SPECTRUM_BANDS, SPECTRUM_FLOOR_DB, EffectsHost,
                          samples_to_ms)
from core.engine_load import EngineLoad
from core.fx_label import clean_alias, clean_color
from core.reaper_chain import check_effects, display_name, split_effects
from core.reaper_ctrl import AudioDevice, FxInfo, TrackInfo, track_latency_samples
from core.voicemeeter_ctrl import (DEFAULT_ROUTING, SILENCE_DB, AudioEndpoint, DeviceReport,
                                   MixerLevels, MixerParams, StripParams, clamp_gain, clamp_pad, edition,
                                   hardware_buses, pad_modes, strip_map)

DEMO_INPUTS = (AudioEndpoint("Microphone (USB Audio)", "wdm"),
               AudioEndpoint("Entrée ligne (Realtek Audio)", "wdm"),
               AudioEndpoint("Microphone (USB Audio)", "mme"),
               AudioEndpoint("Interface ASIO", "asio"))
DEMO_OUTPUTS = (AudioEndpoint("Casque (USB Audio)", "wdm"),
                AudioEndpoint("Haut-parleurs (Realtek Audio)", "wdm"),
                AudioEndpoint("Casque (USB Audio)", "mme"),
                AudioEndpoint("Interface ASIO", "asio"))

DEMO_FX = {
    0: ["VST3: Pro-G (FabFilter)", "VST3: Pro-Q 4 (FabFilter)", "VST3: Pro-C 3 (FabFilter)",
        "VST3: Pro-MB (FabFilter)", "VST3: Pro-MB (FabFilter)", "VST: ReaLimit (Cockos)"],
}
DEMO_PLUGINS = [
    ("VST3: Pro-Q 4 (FabFilter)", ""), ("VST3: Pro-C 3 (FabFilter)", ""),
    ("VST3: Pro-G (FabFilter)", ""), ("VST3: Pro-MB (FabFilter)", ""),
    ("VST3: Pro-L 2 (FabFilter)", ""), ("VST: ReaEQ (Cockos)", ""), ("VST: ReaComp (Cockos)", ""),
    ("VST: ReaLimit (Cockos)", ""), ("VST: ReaGate (Cockos)", ""), ("JS: Volume Adjustment", ""),
]
DEMO_LATENCY = {"Pro-MB": 0, "ReaLimit": 120, "Pro-L 2": 240}   # PDC simulée (échantillons)
SPECTRUM_MS = 60
# Allure du spectre simulé de chaque strip : (pente, bosse en bande, largeur, niveau)
_DEMO_SPECTRUM = ((0.9, 7, 3.0, -18), (0.4, 3, 4.0, -12), (1.1, 8, 2.5, -24),
                  (0.6, 12, 5.0, -20), (0.8, 5, 3.0, -30), (0.5, 15, 4.0, -26))


def demo_spectrum(t: float, count: int) -> list[list[float] | None]:
    """Spectres simulés (démo) : voix, musique, appel… qui bougent dans le temps.
    La strip 6 (et les suivantes) est muette, comme une entrée sans son."""
    out: list[list[float] | None] = []
    for strip in range(count):
        if strip >= 5:
            out.append(None)
            continue
        slope, bump, width, level = _DEMO_SPECTRUM[strip % len(_DEMO_SPECTRUM)]
        pulse = 0.5 + 0.5 * math.sin(t * (1.3 + strip * 0.37) + strip)
        bands = []
        for b in range(SPECTRUM_BANDS):
            shape = level - slope * b * 1.6 + 14 * math.exp(-((b - bump) / width) ** 2)
            wobble = 6 * math.sin(t * (3.1 + b * 0.21) + strip * 1.7 + b) * pulse
            bands.append(max(SPECTRUM_FLOOR_DB, min(0.0, shape + wobble - (1 - pulse) * 10)))
        out.append(bands)
    return out


def _demo_latency(name: str) -> int:
    return next((samples for key, samples in DEMO_LATENCY.items() if key in name), 0)


class DemoVoicemeeter(QObject):
    params_changed = Signal(object)
    levels_changed = Signal(object)
    connection_changed = Signal(bool)
    devices_changed = Signal(object)

    def __init__(self, cfg: dict, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._vm_strips = strip_map(cfg)
        routes = len(cfg.get("voicemeeter", {}).get("routing", DEFAULT_ROUTING))
        self.edition = edition(cfg)
        self.supports_sends = self.edition.gain_layers
        # Comme la maquette : micro coupé avec tous les envois, le reste vers le casque.
        # Intellipan : un peu de « couleur » sur le micro pour montrer le petit cube.
        self._strips = [
            StripParams(0.0, index == 0, tuple(index == 0 or r == 0 for r in range(routes)),
                        tuple(0.0 if index == 0 or r == 0 else -18.0 for r in range(routes)),
                        tuple((mode, 0.18 if index == 0 and mode == "color" else 0.0,
                               0.62 if index == 0 and mode == "color" else 0.0)
                              for mode in pad_modes(vm, self.edition.physical_strips)))
            for index, vm in enumerate(self._vm_strips)
        ]
        self._headphone = 0.0
        self._strip_devices = {0: DEMO_INPUTS[0].name}
        self._bus_devices = {"A1": DEMO_OUTPUTS[0].name}
        self.inserts: set[int] = set()
        self.restarts = 0                 # redémarrages du moteur audio demandés
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    @property
    def strip_count(self) -> int:
        return len(self._strips)

    def login(self) -> None:
        pass

    def start_polling(self) -> None:
        self._emit_params()
        self._timer.start()

    def release(self) -> None:
        self._timer.stop()

    def close(self, shutdown_app: bool = False) -> None:
        self._timer.stop()

    def set_gain(self, strip: int, db: float) -> None:
        self._update(strip, gain=db)

    def set_mute(self, strip: int, muted: bool) -> None:
        self._update(strip, mute=muted)

    def set_route(self, strip: int, route: int, enabled: bool) -> None:
        routes = list(self._strips[strip].routes)
        routes[route] = enabled
        self._update(strip, routes=tuple(routes))

    def set_send(self, strip: int, route: int, db: float) -> None:
        if not self.supports_sends:
            return  # Banana : pas de niveaux d'envoi, comme le vrai contrôleur
        sends = list(self._strips[strip].sends)
        sends[route] = db
        self._update(strip, sends=tuple(sends))

    def set_label(self, strip: int, text: str) -> None:
        pass

    def pad_modes(self, strip: int) -> tuple[str, ...]:
        return pad_modes(self._vm_strips[strip], self.edition.physical_strips)

    def is_physical(self, strip: int) -> bool:
        return self._vm_strips[strip] < self.edition.physical_strips

    def virtual_input(self, strip: int) -> int | None:
        vm_strip = self._vm_strips[strip]
        return None if vm_strip < self.edition.physical_strips else \
            vm_strip - self.edition.physical_strips

    def set_pad(self, strip: int, mode: str, x: float, y: float) -> None:
        if mode not in self.pad_modes(strip):
            return
        x, y = clamp_pad(mode, self.is_physical(strip), x, y)
        pads = tuple((key, x, y) if key == mode else (key, px, py)
                     for key, px, py in self._strips[strip].pads)
        self._update(strip, pads=pads)

    def set_buffering(self, samples: int) -> None:
        self.buffering = int(samples)

    def set_wdm_exclusive(self, exclusive: bool) -> None:
        self.wdm_exclusive = bool(exclusive)

    def restart_engine(self) -> None:
        self.restarts += 1

    def set_headphone_gain(self, db: float) -> None:
        self._headphone = db
        self._emit_params()

    # --- périphériques simulés
    @property
    def hardware_buses(self) -> tuple[str, ...]:
        return hardware_buses(self.edition)

    def request_devices(self) -> None:
        self.devices_changed.emit(DeviceReport(
            inputs=DEMO_INPUTS, outputs=DEMO_OUTPUTS,
            strip_devices=tuple(self._strip_devices.get(i, "") if self.is_physical(i) else None
                                for i in range(self.strip_count)),
            bus_devices=tuple((bus, self._bus_devices.get(bus, "")) for bus in self.hardware_buses)))

    def set_strip_device(self, strip: int, driver: str, name: str) -> None:
        if self.is_physical(strip):
            self._strip_devices[strip] = name
            self.request_devices()

    def set_bus_device(self, bus: str, driver: str, name: str) -> None:
        if bus in self.hardware_buses:
            self._bus_devices[bus] = name
            self.request_devices()

    def set_inserts(self, strips) -> None:
        self.inserts = set(strips)

    def apply_state(self, state: dict) -> None:
        """Applique gains, muets, routes et envois d'un état enregistré (presets de l'écran Pulse)."""
        for index, saved in enumerate(list(state.get("strips") or [])[:len(self._strips)]):
            if not isinstance(saved, dict):
                continue
            current = self._strips[index]
            changes = {}
            if "gain" in saved:
                changes["gain"] = clamp_gain(float(saved["gain"]))
            if "mute" in saved:
                changes["mute"] = bool(saved["mute"])
            if isinstance(saved.get("routes"), (list, tuple)):
                routes = [bool(r) for r in saved["routes"]][:len(current.routes)]
                changes["routes"] = tuple(routes + list(current.routes[len(routes):]))
            if self.supports_sends and isinstance(saved.get("sends"), (list, tuple)):
                sends = [clamp_gain(float(db)) for db in saved["sends"]][:len(current.sends)]
                changes["sends"] = tuple(sends + list(current.sends[len(sends):]))
            self._strips[index] = replace(current, **changes)
        if "headphone_db" in state:
            self._headphone = clamp_gain(float(state["headphone_db"]))
        self._emit_params()

    def _update(self, strip: int, **changes) -> None:
        self._strips[strip] = replace(self._strips[strip], **changes)
        self._emit_params()

    def _emit_params(self) -> None:
        self.params_changed.emit(MixerParams(tuple(self._strips), self._headphone))

    def levels_at(self, t: float) -> MixerLevels:
        strips = []
        for index, strip in enumerate(self._strips):
            if strip.mute:
                strips.append((SILENCE_DB, SILENCE_DB))
                continue
            base = -18 + 9 * math.sin(t * (0.9 + index * 0.37) + index)
            strips.append((base + strip.gain + random.uniform(-3, 3),
                           base + strip.gain + random.uniform(-3, 3)))
        master = max(level for pair in strips for level in pair)
        return MixerLevels(tuple(strips), (master + self._headphone, master + self._headphone - 1))

    def _tick(self) -> None:
        self.levels_changed.emit(self.levels_at(time.monotonic() - self._t0))


class DemoLoad:
    """Charge simulée du moteur d'effets : chaque plugin actif coûte un peu de
    CPU (toujours la même part pour un plugin donné), le GPU varie doucement."""

    IDLE_CORE = 6.0          # % d'un cœur, sans aucun plugin
    CORES = 8

    def __init__(self, host) -> None:
        self._host = host
        self._seconds = 0.0
        self._last = time.monotonic()

    @staticmethod
    def plugin_cost(name: str) -> float:
        """% d'un cœur pris par un plugin (1 à 9, stable d'un lancement à l'autre)."""
        return 1.0 + sum(name.encode("utf-8")) % 9

    def _core_percent(self) -> float:
        return self.IDLE_CORE + sum(self.plugin_cost(fx.name)
                                    for track in self._host.strip_tracks
                                    if track is not None and track.fx_enabled
                                    for fx in track.fx if fx.enabled)

    def cpu_seconds(self) -> float:
        now = time.monotonic()
        self._seconds += (now - self._last) * self._core_percent() / 100.0
        self._last = now
        return self._seconds

    def sample(self) -> EngineLoad:
        self.cpu_seconds()
        core = self._core_percent()
        gpu = 7.0 + 5.0 * math.sin(time.monotonic() * 0.7)
        return EngineLoad(cpu=round(core / self.CORES, 1), cpu_core=round(core, 1),
                          gpu=round(gpu, 1), memory_mb=640.0)


class DemoReaper(EffectsHost):
    kind = HOST_REAPER
    process_key = "reaper"
    manages_fx = True
    can_move_fx = True
    has_projects = True
    has_audio_device = True
    has_spectrum = True                   # démo : spectres simulés
    can_share_chain = True
    can_label_fx = True
    # Attributs simples (et non les propriétés de EffectsHost) : modifiables en démo
    device = None
    is_connected = True
    installed_fx = None
    project_path = ""

    def __init__(self, cfg: dict, parent: QObject | None = None) -> None:
        super().__init__(cfg, parent)
        names = cfg.get("ui", {}).get("strip_names", [])
        count = len(strip_map(cfg))
        self._tracks = [
            TrackInfo(names[i] if i < len(names) else f"Strip {i + 1}", i != 0,
                      tuple(FxInfo(n, True, False, _demo_latency(n)) for n in DEMO_FX.get(i, [])),
                      index=i)
            for i in range(count)
        ]
        self.device = AudioDevice("ASIO", "Voicemeeter Insert Virtual ASIO",
                                  "Voicemeeter Insert Virtual ASIO", "48000", "256")
        self.installed_fx = list(DEMO_PLUGINS)
        self.is_connected = True
        self.version = "démo"
        self.project_path = "Démo.rpp"
        self._spectrum_timer = QTimer(self)
        self._spectrum_timer.setInterval(SPECTRUM_MS)
        self._spectrum_timer.timeout.connect(
            lambda: self.spectrum_changed.emit(demo_spectrum(time.monotonic(), len(self._tracks))))
        QTimer.singleShot(0, self, self._emit)

    def set_spectrum(self, on: bool) -> None:
        if on:
            self._spectrum_timer.start()
        else:
            self._spectrum_timer.stop()

    @property
    def strip_tracks(self) -> list[TrackInfo | None]:
        return list(self._tracks)

    def resource_path(self, _exe) -> Path | None:
        return None

    def open_project(self, path) -> None:
        self.project_path = str(path)
        self.project_changed.emit(self.project_path)

    def start(self) -> None:
        pass

    def ping(self, timeout_s: float) -> bool:
        return True

    def close(self, save_project: bool = True) -> None:
        pass

    def rename_track(self, strip: int, name: str) -> None:
        self._set(strip, name=name)

    def insert_strips(self, tracks: list, connected: bool) -> set[int]:
        if not connected or self.device is None or not self.device.is_voicemeeter_insert:
            return set()
        return {i for i, track in enumerate(tracks) if track is not None and track.processes_live}

    def strip_latency_ms(self, strip: int) -> float | None:
        if not 0 <= strip < len(self._tracks):
            return None
        return samples_to_ms(track_latency_samples(self._tracks[strip]), 48000)

    def fx_latency_ms(self, strip: int, fx_index: int) -> float | None:
        fx = self._tracks[strip].fx if 0 <= strip < len(self._tracks) else ()
        if not 0 <= fx_index < len(fx) or fx[fx_index].latency < 0:
            return None
        return samples_to_ms(fx[fx_index].latency, 48000)

    def latency_report(self) -> str:
        worst = max(self.strip_latency_ms(i) or 0.0 for i in range(len(self._tracks)))
        text = "Aller-retour par REAPER : 10.7 ms (2 × 256 échantillons à 48000 Hz)"
        return text + (f", plus {worst:.1f} ms de plugins." if worst >= 0.05 else ".")

    def add_fx(self, strip: int, fx_name: str) -> None:
        self._set(strip, fx=self._tracks[strip].fx + (FxInfo(fx_name, True, False, _demo_latency(fx_name)),))

    def remove_fx(self, strip: int, fx_index: int) -> None:
        fx = list(self._tracks[strip].fx)
        del fx[fx_index]
        self._set(strip, fx=tuple(fx))

    def move_fx(self, src_strip: int, src_index: int, dst_strip: int, dst_index: int,
                copy: bool = False) -> None:
        source = list(self._tracks[src_strip].fx)
        if not 0 <= src_index < len(source):
            return
        fx = replace(source[src_index], open=False) if copy else source[src_index]
        if not copy:
            del source[src_index]
        target = source if dst_strip == src_strip else list(self._tracks[dst_strip].fx)
        target.insert(max(0, min(dst_index, len(target))), fx)
        if dst_strip != src_strip:
            self._tracks[src_strip] = replace(self._tracks[src_strip], fx=tuple(source))
        self._set(dst_strip, fx=tuple(target))

    def set_fx_enabled(self, strip: int, fx_index: int, enabled: bool) -> None:
        fx = list(self._tracks[strip].fx)
        fx[fx_index] = replace(fx[fx_index], enabled=enabled)
        self._set(strip, fx=tuple(fx))

    def set_fx_label(self, strip: int, fx_index: int, alias: str, color: str) -> None:
        fx = list(self._tracks[strip].fx)
        fx[fx_index] = replace(fx[fx_index], alias=clean_alias(alias), color=clean_color(color))
        self._set(strip, fx=tuple(fx))

    def set_chain_enabled(self, strip: int, enabled: bool) -> None:
        self._set(strip, fx_enabled=enabled)

    def toggle_fx_ui(self, strip: int, fx_index: int) -> None:
        fx = list(self._tracks[strip].fx)
        fx[fx_index] = replace(fx[fx_index], open=not fx[fx_index].open)
        self._set(strip, fx=tuple(fx))

    # Chaîne à partager : mêmes blocs que REAPER, sans réglages
    def request_chain(self, strip: int) -> str:
        lines = ["<FXCHAIN"]
        for fx in self._tracks[strip].fx:
            lines += [f"BYPASS {0 if fx.enabled else 1} 0 0", f'<VST "{fx.name}" "" 0 "" 0 ""', ">"]
        effects, notes = split_effects("\n".join([*lines, ">"]))
        effects = [replace(effect, alias=fx.alias, color=fx.color)
                   for effect, fx in zip(effects, self._tracks[strip].fx)]
        self._reply_chain(ChainReply(f"demo{strip}", strip, tuple(effects), tuple(notes)))
        return f"demo{strip}"

    def check_chain(self, effects: list) -> list:
        return check_effects(effects, self.installed_fx)

    def load_chain(self, strip: int, effects: list, replace: bool = False) -> None:
        added = tuple(FxInfo(display_name(fx.reaper) or fx.name, fx.enabled, False,
                             _demo_latency(fx.name), fx.alias, fx.color) for fx in effects)
        self._set(strip, fx=added if replace else self._tracks[strip].fx + added)

    def save_project(self) -> None:
        pass

    def open_preferences(self) -> None:
        self.command_failed.emit("Mode démo : pas de REAPER à configurer.")

    def request_installed_fx(self) -> None:
        QTimer.singleShot(0, self, lambda: self.installed_fx_ready.emit(list(DEMO_PLUGINS)))

    def _set(self, strip: int, **changes) -> None:
        self._tracks[strip] = replace(self._tracks[strip], **changes)
        self._emit()

    def _emit(self) -> None:
        self.tracks_changed.emit(list(self._tracks))


class DemoProcesses:
    def __init__(self) -> None:
        self.visible: set[str] = set()     # fenêtres de moteurs « affichées »

    def set_window_visible(self, key: str, visible: bool) -> None:
        if visible:
            self.visible.add(key)
        else:
            self.visible.discard(key)

    def is_window_visible(self, key: str) -> bool:
        return key in self.visible

    def focus_window(self, key: str, title_contains: str) -> bool:
        return False

    def bring_to_front(self, key: str) -> bool:
        self.visible.add(key)
        return True

    def is_running(self, key: str) -> bool:
        return True

    def executable(self, key: str) -> None:
        return None

    def will_terminate(self, key: str) -> bool:
        return False

    def stop(self, key: str) -> None:
        pass

    def shutdown(self) -> None:
        pass
