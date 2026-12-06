"""
Modèle de l'écran « Pulse » de REKA (données pures, aucun Qt) : l'écran principal repris de
VoiceConnector, proposé au démarrage à la place de la console.

L'écran principal (onglets Patchbay, Effets, Paramètres, barre d'état, journal,
presets, menus contextuels) passe par les moteurs de
REKA (Voicemeeter, REAPER, moteur intégré, FL Studio, Equalizer APO). Tout ce qui se calcule
sans fenêtre est ici, pour être testé sans Qt :

- les onglets, la correspondance gain ↔ curseur, niveau ↔ hauteur de VU-mètre ;
- les sorties (les « sorties » du Patchbay sont les envois Monitor / Mic Out / Discord / Obs) ;
- la géométrie du Patchbay : positions des ports, courbes des câbles, détection des clics ;
- le journal (les dernières actions, avec fusion des réglages continus) ;
- les presets (état complet de la console, mémorisé dans la config) ;
- les menus contextuels (description des entrées, sans widget) ;
- les lignes d'effets et leur filtre ;
- les câbles « vivants » : activité de chaque entrée et de chaque sortie d'après les niveaux, flux qui
  avance le long des câbles au rythme du son ;
- les niveaux d'envoi (knobs de la console) : épaisseur des câbles, pas de la molette ;
- l'historique Annuler / Rétablir (changements atomiques, fusion des gestes continus, presets) ;
- les raccourcis clavier (liste affichée dans l'aide).
"""

from __future__ import annotations

import math
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence

from core.voicemeeter_ctrl import GAIN_MAX_DB, GAIN_MIN_DB, MixerParams, StripParams, clamp_gain

# --------------------------------------------------------------------------- #
# Onglets
# --------------------------------------------------------------------------- #
TAB_PATCH, TAB_FX, TAB_SETTINGS = "patch", "fx", "settings"
# L'écran principal (Patchbay) réunit l'ancien tableau de bord, le mixeur et la matrice : les câbles,
# le mixage de chaque entrée, les effets et le journal tiennent sur une seule page.
TABS: tuple[tuple[str, str], ...] = (
    (TAB_PATCH, "Routing"), (TAB_FX, "Effets"), (TAB_SETTINGS, "Réglages"))
TAB_IDS = tuple(tab for tab, _ in TABS)
DEFAULT_TAB = TAB_PATCH


def main_tab_label(routing: bool) -> str:
    """Nom de l'onglet principal : « Routing » quand il y a des câbles à tirer, « Mixage » sinon
    (mode autonome : des entrées à mixer, pas de sorties)."""
    return "Routing" if routing else "Mixage"


def tab_label(tab: str, routing: bool = True) -> str:
    if tab == TAB_PATCH:
        return main_tab_label(routing)
    return dict(TABS).get(tab, tab)


def usable_tab(tab: str | None) -> str:
    """L'onglet demandé, ou l'écran principal s'il n'existe pas (ou plus : anciens onglets « dash »,
    « mix » et « matrix » d'une config déjà enregistrée)."""
    return str(tab) if tab in TAB_IDS else DEFAULT_TAB


# --------------------------------------------------------------------------- #
# Niveaux et gains
# --------------------------------------------------------------------------- #
GAIN_SLIDER_SCALE = 10                       # curseur entier : dixièmes de dB
GAIN_SLIDER_RANGE = (int(GAIN_MIN_DB * GAIN_SLIDER_SCALE), int(GAIN_MAX_DB * GAIN_SLIDER_SCALE))
GAIN_SLIDER_STEP = 5                         # 0,5 dB
PAN_SLIDER_SCALE = 100                       # panoramique −0,5 … +0,5 en centièmes
PAN_SLIDER_RANGE = (-50, 50)
KNOB_SLIDER_SCALE = 10                       # compresseur / gate 0 … 10 en dixièmes
KNOB_SLIDER_RANGE = (0, 100)
METER_FLOOR_DB = -60.0
METER_SPAN_DB = 72.0                         # de −60 dB (vide) à +12 dB (plein), comme Pulse


def gain_to_slider(db: float) -> int:
    return int(round(clamp_gain(db) * GAIN_SLIDER_SCALE))


def slider_to_gain(value: int) -> float:
    return clamp_gain(value / GAIN_SLIDER_SCALE)


def pan_to_slider(x: float) -> int:
    return max(PAN_SLIDER_RANGE[0], min(PAN_SLIDER_RANGE[1], int(round(float(x) * PAN_SLIDER_SCALE))))


def slider_to_pan(value: int) -> float:
    return round(max(PAN_SLIDER_RANGE[0], min(PAN_SLIDER_RANGE[1], int(value))) / PAN_SLIDER_SCALE, 3)


def knob_to_slider(value: float) -> int:
    return max(KNOB_SLIDER_RANGE[0], min(KNOB_SLIDER_RANGE[1], int(round(float(value) * KNOB_SLIDER_SCALE))))


def slider_to_knob(value: int) -> float:
    return round(max(KNOB_SLIDER_RANGE[0], min(KNOB_SLIDER_RANGE[1], int(value))) / KNOB_SLIDER_SCALE, 1)


def meter_percent(db: float | None) -> float:
    """Remplissage (0 … 100) d'un VU-mètre pour un niveau en dB."""
    if db is None or math.isnan(db):
        return 0.0
    return max(0.0, min(100.0, (db - METER_FLOOR_DB) / METER_SPAN_DB * 100.0))


def stereo_percent(levels: Sequence[float] | None) -> float:
    """VU-mètre unique d'une paire (gauche, droite) : le plus fort des deux."""
    if not levels:
        return 0.0
    return max(meter_percent(level) for level in levels)


def format_db(db: float) -> str:
    return f"{float(db):.1f} dB"


# --------------------------------------------------------------------------- #
# Sorties (envois) et câbles
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Output:
    index: int
    label: str          # « Monitor », « Mic Out »…
    bus: str            # « A1 », « B1 »…

    @property
    def kind(self) -> str:
        """Famille du bus : A (matériel) ou B (virtuel) ; elle donne le style du câble."""
        return self.bus[:1].upper() if self.bus else "A"

    @property
    def title(self) -> str:
        return f"{self.label} · {self.bus}" if self.bus and self.bus != self.label else self.label


def outputs_from_routing(routing: Iterable[Mapping[str, Any]] | None) -> tuple[Output, ...]:
    """Les sorties du Patchbay d'après `voicemeeter.routing` (une par bouton d'envoi de la console)."""
    result = []
    for index, route in enumerate(routing or ()):
        if not isinstance(route, Mapping):
            continue
        bus = str(route.get("bus", "") or "").strip()
        label = str(route.get("label", "") or "").strip() or bus or f"Sortie {index + 1}"
        result.append(Output(len(result), label, bus))
    return tuple(result)


def is_loop_risk(virtual: bool, output: Output) -> bool:
    """Entrée virtuelle vers un bus B : boucle possible si le moteur d'effets le renvoie vers une entrée."""
    return bool(virtual) and output.kind == "B"


def routes_on(params: MixerParams | None, outputs: int) -> set[tuple[int, int]]:
    """Câbles posés : (entrée, sortie)."""
    result: set[tuple[int, int]] = set()
    if params is None:
        return result
    for i, strip in enumerate(params.strips):
        for j, enabled in enumerate(strip.routes[:outputs]):
            if enabled:
                result.add((i, j))
    return result


@dataclass(frozen=True)
class Stats:
    inputs: int
    outputs: int
    cables: int
    cables_total: int
    muted: int


def stats(params: MixerParams | None, inputs: int, outputs: int) -> Stats:
    cables = len(routes_on(params, outputs))
    muted = sum(1 for strip in params.strips if strip.mute) if params is not None else 0
    return Stats(inputs, outputs, cables, inputs * outputs, muted)


def stats_html(s: Stats, routing: bool = True) -> str:
    """Barre d'état : « ENTRÉES 6 · SORTIES 4 · CÂBLES 5/24 · ENTRÉES MUTÉES 1 »."""
    parts = [f"ENTRÉES <b>{s.inputs}</b>"]
    if routing:
        parts += [f"SORTIES <b>{s.outputs}</b>", f"CÂBLES <b>{s.cables}/{s.cables_total}</b>"]
    parts.append(f"ENTRÉES MUTÉES <b>{s.muted}</b>")
    return " &nbsp;·&nbsp; ".join(parts)


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count in (0, 1) else (plural or singular + "s")


def stats_compact_html(s: Stats, routing: bool = True) -> str:
    """Les mêmes chiffres en plus court, pour la ligne des onglets : « 6 entrées · 4 sorties · 9/24 câbles ·
    1 muette » (les muettes n'apparaissent que s'il y en a)."""
    parts = [f"<b>{s.inputs}</b> {_plural(s.inputs, 'entrée')}"]
    if routing:
        parts += [f"<b>{s.outputs}</b> {_plural(s.outputs, 'sortie')}",
                  f"<b>{s.cables}/{s.cables_total}</b> {_plural(s.cables, 'câble')}"]
    if s.muted:
        parts.append(f"<b>{s.muted}</b> {_plural(s.muted, 'muette')}")
    return " &nbsp;·&nbsp; ".join(parts)


# --------------------------------------------------------------------------- #
# Patchbay : géométrie
# --------------------------------------------------------------------------- #
# Le patchbay se dessine à droite des lignes de mixage : chaque port d'entrée est à la hauteur de la ligne
# de son entrée (pas vertical `PATCH_ROW_H`, dont `PATCH_ROW_GAP` d'espace entre deux lignes), et les sorties
# se répartissent sur la même hauteur. La largeur suit la fenêtre : les câbles s'allongent avec elle.
PATCH_ROW_H = 92                               # pas vertical d'une entrée (ligne de mixage + espace)
PATCH_ROW_GAP = 8
PATCH_HEAD_H = 28                              # bandeau des titres « ENTRÉES » / « SORTIES »
PATCH_PORT_R = 7
PATCH_PORT_PAD = 18                            # du bord gauche au centre d'un port d'entrée
PATCH_LABEL_W = 124                            # place des noms de sortie, à droite des ports
PATCH_MIN_WIDTH = 220
PATCH_OUT_GAP = 32                             # écart minimal entre deux ports de sortie
PATCH_CABLE_TOLERANCE = 6.0
PATCH_CABLE_MIN_BEND = 30.0                    # écart horizontal minimal des points de contrôle
CABLE_SAMPLES = 48

Point = tuple[float, float]


@dataclass(frozen=True)
class PatchGeometry:
    inputs: int
    outputs: int
    width: float = PATCH_MIN_WIDTH
    row_h: float = PATCH_ROW_H
    row_gap: float = PATCH_ROW_GAP
    head: float = PATCH_HEAD_H
    label_w: float = PATCH_LABEL_W

    @property
    def left_x(self) -> float:
        return float(PATCH_PORT_PAD)

    @property
    def right_x(self) -> float:
        """Abscisse des ports de sortie (les noms des sorties sont à leur droite)."""
        return max(float(self.width) - self.label_w, self.left_x + 60.0)

    def in_y(self, i: int) -> float:
        """Milieu de la ligne de l'entrée `i`."""
        return self.head + i * self.row_h + (self.row_h - self.row_gap) / 2.0

    def _outputs_span(self) -> tuple[float, float]:
        """Haut et bas de la zone des sorties : celle des entrées, élargie autour de son milieu quand les
        sorties y seraient trop serrées (une seule entrée, plusieurs sorties) et jamais sous le bandeau."""
        first, last = self.in_y(0), self.in_y(max(self.inputs, 1) - 1)
        need = max(self.outputs - 1, 0) * PATCH_OUT_GAP
        if last - first >= need:
            return first, last
        middle = (first + last) / 2.0
        top, bottom = middle - need / 2.0, middle + need / 2.0
        floor = self.head + PATCH_PORT_R + 6.0
        if top < floor:
            top, bottom = floor, floor + need
        return top, bottom

    def out_y(self, j: int) -> float:
        top, bottom = self._outputs_span()
        if self.outputs < 2:
            return (top + bottom) / 2.0
        return top + j * (bottom - top) / (self.outputs - 1)

    @property
    def height(self) -> int:
        """Hauteur du patchbay : celle des lignes d'entrée, ou plus si les sorties dépassent (jamais nulle)."""
        bottom = self.head + max(self.inputs, 1) * self.row_h
        if self.outputs:
            bottom = max(bottom, self.out_y(self.outputs - 1) + PATCH_PORT_R + 10.0)
        return int(math.ceil(bottom))

    def in_port(self, i: int) -> Point:
        return (self.left_x, self.in_y(i))

    def out_port(self, j: int) -> Point:
        return (self.right_x, self.out_y(j))

    def cable(self, i: int, j: int) -> tuple[Point, Point, Point, Point]:
        """Courbe de Bézier cubique d'un câble : départ, deux points de contrôle, arrivée."""
        (x0, y0), (x1, y1) = self.in_port(i), self.out_port(j)
        bend = max(PATCH_CABLE_MIN_BEND, (x1 - x0) / 2.0)
        return (x0, y0), (x0 + bend, y0), (x1 - bend, y1), (x1, y1)

    def hit_in(self, x: float, y: float, radius: float = PATCH_PORT_R + 4) -> int | None:
        for i in range(self.inputs):
            px, py = self.in_port(i)
            if math.hypot(x - px, y - py) <= radius:
                return i
        return None

    def hit_out(self, x: float, y: float, radius: float = PATCH_PORT_R + 4) -> int | None:
        for j in range(self.outputs):
            px, py = self.out_port(j)
            if math.hypot(x - px, y - py) <= radius:
                return j
        return None

    def hit_cable(self, x: float, y: float, cables: Iterable[tuple[int, int]],
                  tolerance: float = PATCH_CABLE_TOLERANCE) -> tuple[int, int] | None:
        """Le câble le plus proche du point (à `tolerance` pixels près), ou None."""
        best: tuple[int, int] | None = None
        best_distance = tolerance
        for i, j in cables:
            if not (0 <= i < self.inputs and 0 <= j < self.outputs):
                continue
            distance = cable_distance(self.cable(i, j), x, y)
            if distance <= best_distance:
                best, best_distance = (i, j), distance
        return best


def bezier_point(curve: tuple[Point, Point, Point, Point], t: float) -> Point:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = curve
    u = 1.0 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3


def cable_distance(curve: tuple[Point, Point, Point, Point], x: float, y: float) -> float:
    """Distance du point à la courbe (échantillonnée)."""
    return min(math.hypot(x - px, y - py)
               for px, py in (bezier_point(curve, k / CABLE_SAMPLES) for k in range(CABLE_SAMPLES + 1)))


# --------------------------------------------------------------------------- #
# Journal
# --------------------------------------------------------------------------- #
LOG_LIMIT = 300
LOG_MERGE_S = 0.6        # un réglage continu (fader glissé) ne remplit pas le journal


class PulseLog:
    """Les dernières actions, la plus récente d'abord. Deux messages de même `key` rapprochés
    n'en font qu'un (le dernier valeur gagne)."""

    def __init__(self, limit: int = LOG_LIMIT, clock: Callable[[], float] = time.monotonic,
                 stamp: Callable[[], str] | None = None) -> None:
        self._limit = max(1, int(limit))
        self._clock = clock
        self._stamp = stamp or (lambda: time.strftime("%H:%M:%S"))
        self._entries: list[tuple[str, str | None, float]] = []     # (ligne, clé, instant)
        self._listeners: list[Callable[[], None]] = []

    def subscribe(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def add(self, message: str, key: str | None = None) -> str:
        now = self._clock()
        line = f"{self._stamp()}  {message}"
        if (key is not None and self._entries and self._entries[0][1] == key
                and now - self._entries[0][2] <= LOG_MERGE_S):
            self._entries[0] = (line, key, now)
        else:
            self._entries.insert(0, (line, key, now))
            del self._entries[self._limit:]
        for listener in list(self._listeners):
            listener()
        return line

    def lines(self, count: int | None = None) -> list[str]:
        lines = [line for line, _, _ in self._entries]
        return lines if count is None else lines[:max(0, count)]

    def text(self, count: int | None = None) -> str:
        return "\n".join(self.lines(count))

    def clear(self) -> None:
        self._entries.clear()
        for listener in list(self._listeners):
            listener()

    def __len__(self) -> int:
        return len(self._entries)


# --------------------------------------------------------------------------- #
# Journal : logo REKA animé au lancement
# --------------------------------------------------------------------------- #
# Le logo en ASCII se dessine de gauche à droite, un reflet le traverse, puis une onde (le trait de pouls du
# logo) défile dessous pendant que la devise s'écrit. Chaque image est une suite de lignes, chaque ligne une
# suite de segments (texte, rôle) : la vue donne une couleur du thème à chaque rôle.
LOGO = (
    " ___  ___  _  __   _   ",
    "| _ \\| __|| |/ /  /_\\  ",
    "|   /| _| | ' <  / _ \\ ",
    "|_|_\\|___||_|\\_\\/_/ \\_\\",
)
LOGO_WIDTH = max(len(line) for line in LOGO)
LOGO_WAVE = "_,.-'`'-.,"                       # motif de l'onde, répété
LOGO_FRAME_MS = 45
LOGO_STEP = 2                                  # colonnes révélées (ou lettres écrites) par image
LOGO_SHINE = 3                                 # largeur du reflet
ROLE_LOGO, ROLE_SHINE, ROLE_WAVE, ROLE_TAGLINE = "logo", "shine", "wave", "tagline"

Segment = tuple[str, str]
LogoLine = tuple[Segment, ...]
LogoFrame = tuple[LogoLine, ...]


def _segments(text: str, role_at: Callable[[int], str]) -> LogoLine:
    """Découpe `text` en segments de même rôle (`role_at(colonne)`)."""
    segments: list[list[str]] = []
    for column, char in enumerate(text):
        role = role_at(column)
        if segments and segments[-1][1] == role:
            segments[-1][0] += char
        else:
            segments.append([char, role])
    return tuple((chunk, role) for chunk, role in segments)


def logo_wave(shift: int = 0, width: int = LOGO_WIDTH) -> str:
    """L'onde sous le logo, décalée de `shift` colonnes (elle défile vers la gauche)."""
    pattern = LOGO_WAVE * (width // len(LOGO_WAVE) + 2)
    start = shift % len(LOGO_WAVE)
    return pattern[start:start + width]


def _frame(logo_role: Callable[[int], str], columns: int = LOGO_WIDTH, wave: str = "",
           tagline: str = "") -> LogoFrame:
    lines = [_segments(line[:columns].rstrip(), logo_role) for line in LOGO]
    lines.append(((wave, ROLE_WAVE),) if wave else ())
    lines.append(((tagline, ROLE_TAGLINE),) if tagline else ())
    return tuple(lines)


def logo_final(tagline: str) -> LogoFrame:
    """L'image qui reste dans le journal : le logo, l'onde et la devise."""
    return _frame(lambda _column: ROLE_LOGO, wave=logo_wave(0), tagline=tagline)


def logo_frames(tagline: str) -> list[LogoFrame]:
    """Toutes les images de l'animation, la dernière étant `logo_final` (≈ 2 s à `LOGO_FRAME_MS`)."""
    frames: list[LogoFrame] = []
    for columns in range(LOGO_STEP, LOGO_WIDTH + LOGO_STEP, LOGO_STEP):          # 1. le logo se dessine
        edge = columns - LOGO_STEP
        frames.append(_frame(lambda c, edge=edge: ROLE_SHINE if c >= edge else ROLE_LOGO, columns))
    for start in range(-LOGO_SHINE, LOGO_WIDTH + 1, LOGO_STEP):                  # 2. un reflet le traverse
        frames.append(_frame(lambda c, start=start: ROLE_SHINE if start <= c < start + LOGO_SHINE else ROLE_LOGO,
                             wave=logo_wave(len(frames))))
    for typed in range(LOGO_STEP, len(tagline) + LOGO_STEP, LOGO_STEP):          # 3. la devise s'écrit
        frames.append(_frame(lambda _c: ROLE_LOGO, wave=logo_wave(len(frames)), tagline=tagline[:typed]))
    frames.append(logo_final(tagline))
    return frames


# --------------------------------------------------------------------------- #
# Presets
# --------------------------------------------------------------------------- #
PRESET_NAME_MAX = 40


def clean_preset_name(raw: str | None) -> str:
    return " ".join(str(raw or "").split())[:PRESET_NAME_MAX]


class PresetStore:
    """Presets de la console : l'état complet (gains, muets, routes, envois, Intellipan,
    compresseur / gate, casque) sous `pulse.presets` dans la config, au même format que `state`."""

    def __init__(self, cfg: dict) -> None:
        self._cfg = cfg

    def _store(self) -> dict[str, Any]:
        section = self._cfg.get("pulse")
        if not isinstance(section, dict):
            section = self._cfg["pulse"] = {}
        presets = section.get("presets")
        if not isinstance(presets, dict):
            presets = section["presets"] = {}
        return presets

    def names(self) -> list[str]:
        return sorted((str(name) for name, state in self._store().items() if isinstance(state, dict)),
                      key=str.casefold)

    def save(self, name: str, params: MixerParams) -> str:
        clean = clean_preset_name(name)
        if not clean:
            raise ValueError("nom de preset vide")
        self._store()[clean] = params.to_state()
        return clean

    def get(self, name: str) -> dict[str, Any] | None:
        state = self._store().get(name)
        return state if isinstance(state, dict) else None

    def delete(self, name: str) -> bool:
        return self._store().pop(name, None) is not None


# --------------------------------------------------------------------------- #
# Menus contextuels (description pure)
# --------------------------------------------------------------------------- #
ITEM, HEADER, SEPARATOR = "item", "header", "separator"


@dataclass(frozen=True)
class MenuItem:
    kind: str = ITEM
    text: str = ""
    key: str = ""
    checked: bool = False
    enabled: bool = True
    hint: str = ""                 # raccourci clavier affiché à droite (« Ctrl+Z »)


SEP = MenuItem(SEPARATOR)


def header(text: str) -> MenuItem:
    return MenuItem(HEADER, text)


def item(text: str, key: str, checked: bool = False, enabled: bool = True, hint: str = "") -> MenuItem:
    return MenuItem(ITEM, text, key, checked, enabled, hint)


def clean_menu(items: Iterable[MenuItem | None]) -> list[MenuItem]:
    """Retire les séparateurs en double, en tête ou en queue, et les titres sans rien dessous."""
    current = [entry for entry in items if entry is not None]
    while True:                    # retirer un titre vide peut laisser deux séparateurs : on recommence
        out: list[MenuItem] = []
        for entry in current:
            if entry.kind == SEPARATOR and (not out or out[-1].kind == SEPARATOR):
                continue
            out.append(entry)
        while out and out[-1].kind == SEPARATOR:
            out.pop()
        final = [entry for position, entry in enumerate(out)
                 if not (entry.kind == HEADER
                         and (position == len(out) - 1 or out[position + 1].kind == SEPARATOR))]
        if final == current:
            return final
        current = final


GAIN_PRESETS = ((0.0, "Gain → 0 dB"), (-6.0, "Gain → −6 dB"), (GAIN_MIN_DB, "Gain → −60 dB (silence)"))


def strip_menu(name: str, mute: bool, solo: bool, routes: Sequence[tuple[str, bool]], *,
               pan: bool = False, rename: bool = True, routing: bool = True) -> list[MenuItem]:
    """Menu d'une entrée : muet, solo, gain, panoramique, routage vers chaque sortie."""
    items: list[MenuItem | None] = [
        header(name),
        item("Muet", "mute", checked=mute),
        item("Solo", "solo", checked=solo),
        SEP,
    ]
    items += [item(text, f"gain:{value:g}") for value, text in GAIN_PRESETS]
    if pan:
        items.append(item("Pan → centre", "pan:center"))
    if routing and routes:
        items += [SEP, header("Envoyer vers")]
        items += [item(f"→ {label}", f"route:{j}", checked=on) for j, (label, on) in enumerate(routes)]
        items.append(item("Couper tous les câbles", "cut_all", enabled=any(on for _, on in routes)))
    if rename:
        items += [SEP, item("Renommer…", "rename")]
    return clean_menu(items)


def output_menu(output: Output, cables: int) -> list[MenuItem]:
    return clean_menu([
        header(f"Sortie {output.title}"),
        item("Couper tous les câbles vers cette sortie", "cut_output", enabled=cables > 0),
    ])


def cable_menu(strip_name: str, output: Output) -> list[MenuItem]:
    return clean_menu([
        header(f"{strip_name} → {output.title}"),
        item("Couper ce câble", "cut"),
        item(f"Couper tous les câbles de {strip_name}", "cut_all"),
    ])


def parse_key(key: str) -> tuple[str, float | int | None]:
    """« gain:-6 » → ("gain", -6.0) ; « route:2 » → ("route", 2) ; « mute » → ("mute", None)."""
    name, _, arg = key.partition(":")
    if not arg:
        return name, None
    try:
        return name, (int(arg) if name == "route" else float(arg))
    except ValueError:
        return name, None


# --------------------------------------------------------------------------- #
# Effets
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FxRow:
    index: int
    name: str
    enabled: bool
    open: bool
    latency_ms: float | None = None

    @property
    def tags(self) -> tuple[str, ...]:
        tags = []
        if not self.enabled:
            tags.append("coupé")
        if self.open:
            tags.append("ouvert")
        if self.latency_ms is not None and self.latency_ms >= 0.05:
            tags.append(f"+{self.latency_ms:.1f} ms")
        return tuple(tags)

    @property
    def text(self) -> str:
        suffix = "".join(f"  [{tag}]" for tag in self.tags)
        return f"{self.index + 1:>2}  {self.name}{suffix}"


def fx_rows(track: Any, latency: Callable[[int], float | None] | None = None) -> list[FxRow]:
    """Lignes d'effets d'une piste (objet qui a `.fx` : nom d'affichage, état, fenêtre ouverte)."""
    if track is None:
        return []
    rows = []
    for index, effect in enumerate(getattr(track, "fx", ()) or ()):
        name = getattr(effect, "display_name", None) or getattr(effect, "name", "") or "?"
        rows.append(FxRow(index, str(name), bool(getattr(effect, "enabled", True)),
                          bool(getattr(effect, "open", False)),
                          latency(index) if latency is not None else None))
    return rows


def fx_matches(query: str, strip_name: str, row: FxRow) -> bool:
    q = (query or "").strip().casefold()
    return not q or q in row.name.casefold() or q in strip_name.casefold()


def fx_totals(tracks: Sequence[Any]) -> tuple[int, int]:
    """(plugins, pistes avec des plugins)."""
    counts = [len(getattr(track, "fx", ()) or ()) for track in tracks if track is not None]
    return sum(counts), sum(1 for count in counts if count)


def fx_signature(tracks: Sequence[Any]) -> tuple:
    """Empreinte des effets : l'interface ne refait ses lignes que si elle change."""
    return tuple(
        None if track is None else (
            getattr(track, "name", ""), bool(getattr(track, "fx_enabled", True)),
            tuple((getattr(e, "name", ""), bool(getattr(e, "enabled", True)), bool(getattr(e, "open", False)))
                  for e in (getattr(track, "fx", ()) or ())))
        for track in tracks)


# --------------------------------------------------------------------------- #
# Paramètres : recherche
# --------------------------------------------------------------------------- #
def _plain(text: Any) -> str:
    """Texte sans accents ni majuscules (« Écran » → « ecran ») pour comparer."""
    decomposed = unicodedata.normalize("NFD", str(text or ""))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def setting_matches(query: str | None, *texts: Any) -> bool:
    """Vrai si chaque mot de la recherche figure dans l'un des textes, sans tenir compte des accents ni
    de la casse. Une recherche vide correspond à tout."""
    words = _plain(query).split()
    if not words:
        return True
    haystack = " ".join(_plain(text) for text in texts)
    return all(word in haystack for word in words)


# --------------------------------------------------------------------------- #
# Câbles vivants : le son circule dans le patchbay
# --------------------------------------------------------------------------- #
# Chaque entrée a une « activité » (0 au repos … 1 à pleine voix) tirée de son niveau post-fader. Sur ses câbles,
# un flux de petits traits avance de l'entrée vers la sortie, d'autant plus vite et plus lumineux que le son est
# fort ; les ports s'entourent d'un halo. Une sortie s'allume avec l'entrée la plus forte qui lui arrive (niveau
# de l'entrée + niveau d'envoi du knob) : Voicemeeter ne donne pas le niveau de chaque bus ici, c'est une
# estimation fidèle à ce que la console envoie.
ACTIVITY_FLOOR_DB = -54.0          # en dessous : câble au repos (bruit de fond d'un micro)
ACTIVITY_TOP_DB = -6.0             # au-dessus : activité maximale
ACTIVITY_FALL = 0.06               # retombée du halo par image (le halo monte d'un coup, retombe doucement)
ACTIVITY_EPSILON = 0.02            # en dessous : rien à dessiner
FLOW_SPEED_MIN = 22.0              # vitesse du flux (pixels par seconde) au plus faible…
FLOW_SPEED_MAX = 150.0             # … et à pleine voix
FLOW_DASH = 2.0                    # trait du flux (en largeurs de câble)…
FLOW_GAP = 6.0                     # … et espace entre deux traits
FLOW_FRAME_MS = {"on": 33, "reduced": 80}    # cadence de l'animation selon ⚙ → Interface → Animations
FLOW_REDUCED_FACTOR = 0.5          # animations réduites : le flux avance moitié moins vite


def activity(db: float | None) -> float:
    """Activité (0 … 1) d'un niveau en dB : 0 sous `ACTIVITY_FLOOR_DB`, 1 à partir de `ACTIVITY_TOP_DB`."""
    if db is None:
        return 0.0
    try:
        db = float(db)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(db):
        return 0.0
    return max(0.0, min(1.0, (db - ACTIVITY_FLOOR_DB) / (ACTIVITY_TOP_DB - ACTIVITY_FLOOR_DB)))


def pair_activity(levels: Sequence[float] | None) -> float:
    """Activité d'une entrée stéréo : son canal le plus fort."""
    if not levels:
        return 0.0
    return max(activity(level) for level in levels)


def smooth_activity(previous: float, target: float, fall: float = ACTIVITY_FALL) -> float:
    """Le halo suit un son qui monte tout de suite et retombe doucement (comme un VU-mètre)."""
    target = max(0.0, min(1.0, float(target)))
    return target if target >= previous else max(target, previous - fall)


def flow_speed(level: float, factor: float = 1.0) -> float:
    """Vitesse du flux (pixels par seconde) pour une activité ; 0 au repos."""
    if level <= ACTIVITY_EPSILON:
        return 0.0
    return (FLOW_SPEED_MIN + (FLOW_SPEED_MAX - FLOW_SPEED_MIN) * min(1.0, level)) * max(0.0, factor)


def flow_period(width: float) -> float:
    """Longueur (pixels) d'un motif trait + espace pour un câble de cette largeur."""
    return (FLOW_DASH + FLOW_GAP) * max(0.5, float(width))


def advance_flow(phase: float, level: float, dt: float, factor: float = 1.0) -> float:
    """Avance du flux d'une entrée pendant `dt` secondes (phase en pixels, toujours croissante modulo
    un grand nombre pour ne jamais perdre en précision)."""
    return (phase + flow_speed(level, factor) * max(0.0, dt)) % 10_000.0


def send_db(strip: StripParams | None, output: int) -> float:
    """Niveau d'envoi (dB) d'une entrée vers une sortie : celui de son knob dans la console (0 dB sinon)."""
    if strip is None or not 0 <= output < len(strip.sends):
        return 0.0
    return float(strip.sends[output])


def cables_activity(routes: Iterable[tuple[int, int]], muted: Iterable[int],
                    levels: Sequence[Sequence[float]] | None, outputs: int,
                    sends: Mapping[tuple[int, int], float] | None = None) -> list[float]:
    """Activité estimée de chaque sortie : l'entrée la plus forte qui lui arrive par un câble (entrée non
    muette), son niveau d'envoi compris (`sends` : {(entrée, sortie): dB}, None si le moteur n'en gère pas)."""
    result = [0.0] * max(0, outputs)
    muted = set(muted)
    for i, j in routes:
        if i in muted or not 0 <= j < len(result) or not levels or i >= len(levels) or not levels[i]:
            continue
        loudest = max(float(level) for level in levels[i])
        gain = float(sends.get((i, j), 0.0)) if sends is not None else 0.0
        result[j] = max(result[j], activity(loudest + gain))
    return result


def output_activity(params: MixerParams | None, levels: Sequence[Sequence[float]] | None, outputs: int,
                    sends: bool = True) -> list[float]:
    """`cables_activity` d'après les paramètres de la console."""
    if params is None:
        return [0.0] * max(0, outputs)
    return cables_activity(routes_on(params, outputs), (i for i, s in enumerate(params.strips) if s.mute),
                           levels, outputs, sends_on(params, outputs) if sends else None)


# --------------------------------------------------------------------------- #
# Niveaux d'envoi (knobs Monitor, Mic Out… de la console)
# --------------------------------------------------------------------------- #
SEND_STEP_DB = 0.5                 # un cran de molette sur un câble, comme les knobs de la console
CABLE_WIDTH_MIN = 1.6              # câble à −60 dB…
CABLE_WIDTH_MAX = 3.8              # … et à +12 dB (0 dB ≈ 3,4 px)


def step_send(db: float, notches: float) -> float:
    """Niveau d'envoi après `notches` crans de molette (0,5 dB chacun), arrondi au demi-dB, borné."""
    return clamp_gain(round((float(db) + SEND_STEP_DB * notches) / SEND_STEP_DB) * SEND_STEP_DB)


def cable_width(db: float | None) -> float:
    """Épaisseur d'un câble selon son niveau d'envoi (None : moteur sans niveaux d'envoi, épaisseur normale)."""
    if db is None:
        return 3.0
    return CABLE_WIDTH_MIN + (CABLE_WIDTH_MAX - CABLE_WIDTH_MIN) * meter_percent(db) / 100.0


def sends_on(params: MixerParams | None, outputs: int) -> dict[tuple[int, int], float]:
    """Niveau d'envoi de chaque câble posé : {(entrée, sortie): dB}."""
    if params is None:
        return {}
    return {(i, j): send_db(params.strips[i], j) for i, j in routes_on(params, outputs)}


def format_send(db: float) -> str:
    """« +0.0 dB », « −6.5 dB », « −∞ » au plus bas (envoi coupé de fait)."""
    db = clamp_gain(db)
    if db <= GAIN_MIN_DB:
        return "−∞"
    return f"{db:+.1f} dB".replace("-", "−")


# --------------------------------------------------------------------------- #
# Annuler / Rétablir
# --------------------------------------------------------------------------- #
# Chaque geste de l'utilisateur sur l'écran Pulse devient une étape faite de changements atomiques (avant →
# après) : un gain, un muet, un câble, un envoi, une position d'Intellipan, le casque, un solo. Annuler rejoue
# les « avant » à l'envers ; rétablir rejoue les « après ». Un geste continu (fader glissé, molette) ne fait
# qu'une étape tant qu'il dure. Les changements venus du moteur (Voicemeeter, la console, Discord…) ne sont pas
# enregistrés : seul ce que l'on fait ici s'annule.
UNDO_LIMIT = 100
UNDO_MERGE_S = 1.0
CHANGE_KINDS = ("gain", "mute", "route", "send", "pad", "headphone", "solo")


@dataclass(frozen=True)
class Change:
    kind: str                      # l'un de CHANGE_KINDS
    index: int = -1                # entrée (−1 : le casque)
    sub: int | str | None = None   # sortie (câble, envoi) ou mode (Intellipan)
    before: Any = None
    after: Any = None

    @property
    def target(self) -> tuple:
        return self.kind, self.index, self.sub

    def is_noop(self) -> bool:
        return same_value(self.before, self.after)


def same_value(a: Any, b: Any) -> bool:
    """Égalité tolérante : deux gains à 0,001 dB près sont égaux ; pareil pour une position (x, y)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b) and type(a) is type(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-3
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    return a == b


@dataclass
class UndoStep:
    label: str
    changes: tuple[Change, ...]
    key: str | None = None
    stamp: float = -math.inf       # dernier geste fusionné ; −∞ : l'étape n'accepte plus de fusion


def merge_changes(old: Sequence[Change], new: Sequence[Change]) -> tuple[Change, ...]:
    """Fusionne deux suites de changements : pour chaque cible, le premier « avant » et le dernier « après »."""
    merged: dict[tuple, Change] = {}
    for change in [*old, *new]:
        first = merged.get(change.target)
        merged[change.target] = change if first is None else Change(
            change.kind, change.index, change.sub, first.before, change.after)
    return tuple(merged.values())


class UndoStack:
    """Historique des gestes de l'écran Pulse (le plus récent en haut)."""

    def __init__(self, limit: int = UNDO_LIMIT, clock: Callable[[], float] = time.monotonic,
                 merge_s: float = UNDO_MERGE_S) -> None:
        self._limit = max(1, int(limit))
        self._clock = clock
        self._merge_s = float(merge_s)
        self._undo: list[UndoStep] = []
        self._redo: list[UndoStep] = []
        self._listeners: list[Callable[[], None]] = []

    def subscribe(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def record(self, label: str, changes: Iterable[Change], key: str | None = None) -> bool:
        """Enregistre un geste. Renvoie False s'il ne change rien. Un geste de même `key` qui suit le précédent
        de moins de `merge_s` secondes s'y ajoute (fader glissé, molette)."""
        changes = tuple(change for change in changes if change.kind in CHANGE_KINDS)
        now = self._clock()
        top = self._undo[-1] if self._undo else None
        if key is not None and top is not None and top.key == key and now - top.stamp <= self._merge_s:
            merged = tuple(change for change in merge_changes(top.changes, changes) if not change.is_noop())
            if merged:
                top.changes, top.label, top.stamp = merged, label, now
            else:                                       # revenu au point de départ : le geste n'a rien changé
                self._undo.pop()
            self._redo.clear()
            self._notify()
            return bool(merged)
        changes = tuple(change for change in changes if not change.is_noop())
        if not changes:
            return False
        self._undo.append(UndoStep(label, changes, key, now if key is not None else -math.inf))
        del self._undo[:-self._limit]
        self._redo.clear()
        self._notify()
        return True

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1].label if self._redo else ""

    def pop_undo(self) -> UndoStep | None:
        """L'étape à annuler (à rejouer à l'envers, avec les « avant ») ; elle passe du côté Rétablir."""
        if not self._undo:
            return None
        step = self._undo.pop()
        step.stamp = -math.inf
        self._redo.append(step)
        self._notify()
        return step

    def pop_redo(self) -> UndoStep | None:
        """L'étape à rétablir (à rejouer dans l'ordre, avec les « après ») ; elle revient du côté Annuler."""
        if not self._redo:
            return None
        step = self._redo.pop()
        step.stamp = -math.inf
        self._undo.append(step)
        self._notify()
        return step

    def clear(self) -> None:
        if self._undo or self._redo:
            self._undo.clear()
            self._redo.clear()
            self._notify()

    def __len__(self) -> int:
        return len(self._undo)


def undo_changes(step: UndoStep) -> list[tuple[Change, Any]]:
    """(changement, valeur à appliquer) pour annuler une étape : les « avant », du dernier au premier."""
    return [(change, change.before) for change in reversed(step.changes)]


def redo_changes(step: UndoStep) -> list[tuple[Change, Any]]:
    """(changement, valeur à appliquer) pour rétablir une étape : les « après », dans l'ordre."""
    return [(change, change.after) for change in step.changes]


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def state_changes(params: MixerParams | None, state: Mapping[str, Any] | None, outputs: int,
                  sends: bool = True) -> list[Change]:
    """Ce que changerait l'application d'un état sauvegardé (preset) à la console actuelle : les changements
    atomiques, pour pouvoir annuler un preset chargé par erreur."""
    if params is None or not isinstance(state, Mapping):
        return []
    changes: list[Change] = []
    saved_strips = state.get("strips")
    saved_strips = saved_strips if isinstance(saved_strips, (list, tuple)) else []
    for i, (strip, saved) in enumerate(zip(params.strips, saved_strips)):
        if not isinstance(saved, Mapping):
            continue
        if "gain" in saved:
            changes.append(Change("gain", i, None, strip.gain, clamp_gain(_as_float(saved["gain"], strip.gain))))
        if "mute" in saved:
            changes.append(Change("mute", i, None, bool(strip.mute), bool(saved["mute"])))
        routes = saved.get("routes")
        for j, on in enumerate(list(routes)[:min(outputs, len(strip.routes))] if isinstance(routes, (list, tuple))
                               else []):
            changes.append(Change("route", i, j, bool(strip.routes[j]), bool(on)))
        levels = saved.get("sends")
        if sends and isinstance(levels, (list, tuple)):
            for j, db in enumerate(list(levels)[:min(outputs, len(strip.sends))]):
                changes.append(Change("send", i, j, float(strip.sends[j]),
                                      clamp_gain(_as_float(db, strip.sends[j]))))
        pads = saved.get("pads")
        if isinstance(pads, Mapping):
            for mode, xy in pads.items():
                current = strip.pad(str(mode))
                if current is not None and isinstance(xy, (list, tuple)) and len(xy) == 2:
                    changes.append(Change("pad", i, str(mode), tuple(current),
                                          (_as_float(xy[0], current[0]), _as_float(xy[1], current[1]))))
    if "headphone_db" in state:
        changes.append(Change("headphone", -1, None, params.headphone_gain,
                              clamp_gain(_as_float(state["headphone_db"], params.headphone_gain))))
    return [change for change in changes if not change.is_noop()]


def preset_matches(params: MixerParams | None, state: Mapping[str, Any] | None, outputs: int,
                   sends: bool = True) -> bool:
    """Vrai si la console est exactement dans l'état du preset (le bouton Presets affiche alors son nom)."""
    return params is not None and isinstance(state, Mapping) and not state_changes(params, state, outputs, sends)


# --------------------------------------------------------------------------- #
# Raccourcis clavier (liste affichée dans l'aide « ? »)
# --------------------------------------------------------------------------- #
SHORTCUTS: tuple[tuple[str, str], ...] = (
    ("Ctrl+Z", "Annuler le dernier geste"),
    ("Ctrl+Y  ·  Ctrl+Maj+Z", "Rétablir"),
    ("↑  ↓", "Entrée précédente / suivante"),
    ("M", "Muet de l'entrée sélectionnée"),
    ("S", "Solo de l'entrée sélectionnée"),
    ("←  →", "Gain de l'entrée sélectionnée (−/+ 0,5 dB, Maj : 3 dB)"),
    ("Ctrl+1  2  3", "Routing, Effets, Réglages"),
    ("Ctrl+S", "Enregistrer un preset"),
    ("Alt+1 … 9", "Rappeler le preset n° 1 … 9 (ordre du menu)"),
    ("Ctrl+Maj+M", "Tout couper / tout rétablir"),
    ("Molette sur un câble", "Niveau d'envoi (0,5 dB par cran)"),
    ("?  ·  F1", "Cette aide"),
)
GAIN_KEY_STEP_DB = 0.5
GAIN_KEY_BIG_STEP_DB = 3.0


def preset_for_key(names: Sequence[str], number: int) -> str | None:
    """Le preset rappelé par Alt+`number` (1 … 9), dans l'ordre alphabétique du menu ; None s'il n'y en a pas."""
    return names[number - 1] if 1 <= number <= len(names) else None
