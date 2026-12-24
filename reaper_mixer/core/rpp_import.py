"""
Conversion d'un projet REAPER (.rpp) en fichier .reka pour le moteur intégré.

Le moteur REKA (reka-host.exe) n'a pas besoin de REAPER : cette conversion
reprend les chaînes d'effets d'un projet REAPER pour les lui donner, réglages
des plugins compris. Le .reka produit contient la config actuelle de REKA,
avec le moteur d'effets « REKA (intégré) » et ces chaînes ; il s'importe comme
n'importe quelle sauvegarde (⚙ → Général → Importer…) et se partage.

Ce qui est repris, piste par piste :
  - les effets VST2 et VST3 (FX d'entrée puis FX de la piste, dans l'ordre),
    avec leurs réglages et leur bypass ;
  - le surnom et la couleur donnés dans REKA (core/fx_label.py) ;
  - le bypass de toute la chaîne (bouton FX de la piste).

Chaque strip reçoit les effets de la piste qui écoute ses canaux Voicemeeter
(même règle que le moteur REAPER), sinon ceux de la piste qui porte son nom.
Les effets JS, CLAP, AU et les instruments ne sont pas gérés par le moteur
REKA : ils sont signalés, pas convertis.

Format des réglages dans un .rpp : un bloc <VST …> par effet, en base64.
REAPER y met un en-tête (identifiant du plugin, 0xFEED5EEE, routage des
entrées / sorties, taille), puis les réglages du plugin : le « chunk » VST2
(ou la valeur de chaque paramètre pour un plugin sans chunk), ou pour un VST3
l'état du composant puis celui du contrôleur, chacun précédé de sa taille et
d'un indicateur (voir _vst3_parts). Un bloc
qui ne suit pas ce format n'est pas deviné : le plugin est repris avec ses
réglages par défaut, et c'est signalé.
"""

from __future__ import annotations

import base64
import binascii
import copy
import logging
import os
import re
import struct
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from core import backup
from core.effects import HOST_REKA
from core.fx_label import RPP_SECTION, label_fields, unpack_label
from core.reaper_ctrl import TrackInfo, strip_tracks
from core.reka_host import (MAX_FX_PER_STRIP, MAX_STATE_BYTES, clean_chains, empty_chains,
                            save_chains_file, scan_plugins)
from core.voicemeeter_ctrl import strip_channels
from core.vst_scanner import PluginInfo

log = logging.getLogger(__name__)

RPP_FILTER = "Projet REAPER (*.rpp)"
MAX_RPP_BYTES = backup.MAX_PROJECT_BYTES

REAPER_MAGICS = (0xFEED5EEE, 0xFEED5EEF)
MAX_PINS = 256
VST2_CHUNK_MAGIC = b"RKC2"         # réglages VST2 de reka-host (« chunk » du plugin)
VST3_STATE_MAGIC = b"RK31"         # réglages VST3 de reka-host (composant + contrôleur)

# Effets REAPER que le moteur REKA ne charge pas
OTHER_KINDS = {"JS": "JS", "CLAP": "CLAP", "CLAPI": "CLAP", "AU": "AU", "AUI": "AU",
               "DX": "DirectX", "LV2": "LV2", "LV2I": "LV2", "VIDEO_EFFECT": "vidéo"}


class RppError(Exception):
    """Erreur présentable telle quelle à l'utilisateur."""


# --------------------------------------------------------------------------- #
# Lecture du .rpp
# --------------------------------------------------------------------------- #
@dataclass
class Node:
    """Bloc « <NOM args … > » d'un .rpp : ses lignes et ses sous-blocs, dans l'ordre."""

    name: str
    args: list[str]
    items: list["Node | list[str]"] = field(default_factory=list)

    def lines(self) -> list[list[str]]:
        return [item for item in self.items if isinstance(item, list)]

    def children(self, name: str | None = None) -> list["Node"]:
        return [item for item in self.items
                if isinstance(item, Node) and (name is None or item.name == name)]

    def value(self, key: str) -> list[str] | None:
        """Arguments de la première ligne « KEY … », ou None."""
        return next((line[1:] for line in self.lines() if line and line[0] == key), None)


def tokenize(line: str) -> list[str]:
    """Découpe une ligne de .rpp : mots séparés par des espaces ; un mot qui
    commence par " ' ou ` va jusqu'au même caractère (guillemets retirés)."""
    tokens: list[str] = []
    i, n = 0, len(line)
    while i < n:
        if line[i].isspace():
            i += 1
            continue
        quote = line[i]
        if quote in "\"'`":
            end = line.find(quote, i + 1)
            if end < 0:
                end = n
            tokens.append(line[i + 1:end])
            i = end + 1
        else:
            end = i
            while end < n and not line[end].isspace():
                end += 1
            tokens.append(line[i:end])
            i = end
    return tokens


def parse_rpp(text: str) -> Node:
    """Arbre d'un projet REAPER ; lève RppError si ce n'en est pas un."""
    root: Node | None = None
    stack: list[Node] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("<"):
            tokens = tokenize(line[1:])
            node = Node(tokens[0].upper() if tokens else "", tokens[1:])
            if stack:
                stack[-1].items.append(node)
            elif root is None:
                root = node
            else:
                break                       # texte après la fin du projet
            stack.append(node)
        elif line == ">":
            if stack:
                stack.pop()
        elif stack:
            # Données en base64 des effets : gardées telles quelles (pas de découpage)
            stack[-1].items.append([line] if stack[-1].name in ("VST",) else tokenize(line))
    if root is None or root.name != "REAPER_PROJECT":
        raise RppError("Ce fichier n'est pas un projet REAPER.")
    return root


# --------------------------------------------------------------------------- #
# Effets
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RppFx:
    kind: str                 # VST2, VST3, ou autre (JS, CLAP…) : non converti
    name: str
    vendor: str = ""
    file: str = ""            # nom du fichier du plugin (.dll / .vst3)
    uid: str = ""             # VST2 : identifiant (décimal) ; VST3 : classe (hex)
    enabled: bool = True
    state: bytes | None = None    # réglages au format de reka-host, ou None
    state_error: bool = False     # réglages présents mais illisibles
    instrument: bool = False
    ident: str = ""           # identifiant de l'effet dans le projet (FXID)


@dataclass(frozen=True)
class RppTrack:
    name: str
    rec_input: int
    fx_enabled: bool
    fx: tuple[RppFx, ...]
    index: int = 0

    def info(self) -> TrackInfo:
        return TrackInfo(name=self.name, fx_enabled=self.fx_enabled, fx=(), index=self.index,
                         rec_input=self.rec_input)


def split_display_name(text: str) -> tuple[str, str, bool]:
    """« VST3: Pro-Q 3 (FabFilter) » → (« Pro-Q 3 », « FabFilter », instrument ?)."""
    prefix, sep, rest = text.partition(":")
    instrument = False
    if sep and re.fullmatch(r"[A-Za-z0-9]{2,6}", prefix.strip()):
        instrument = prefix.strip().upper().endswith("I")
        text = rest.strip()
    match = re.fullmatch(r"(.*?)\s*\(([^()]*)\)\s*", text)
    if match and match.group(1):
        return match.group(1), match.group(2), instrument
    return text.strip(), "", instrument


def decode_base64_lines(lines: list[str]) -> bytes | None:
    """Données d'un bloc d'effet : REAPER encode souvent chaque ligne à part
    (remplissage « = » en milieu de bloc), sinon un seul flux coupé en lignes."""
    lines = [line.strip() for line in lines if line.strip()]
    try:
        return b"".join(base64.b64decode(line, validate=True) for line in lines)
    except (binascii.Error, ValueError):
        pass
    try:
        return base64.b64decode("".join(lines), validate=True)
    except (binascii.Error, ValueError):
        return None


def reaper_plugin_data(blob: bytes) -> bytes | None:
    """Réglages du plugin, sans l'en-tête de REAPER (None : format inconnu).

    En-tête : identifiant (4 octets), magique 0xFEED5EEE, nombre d'entrées puis
    8 octets par entrée, nombre de sorties puis 8 octets par sortie, taille des
    réglages, deux entiers ; puis les réglages, puis (ignoré) le nom du preset."""
    try:
        magic, = struct.unpack_from("<I", blob, 4)
        if magic not in REAPER_MAGICS:
            return None
        pos = 8
        inputs, = struct.unpack_from("<I", blob, pos)
        if inputs > MAX_PINS:
            return None
        pos += 4 + 8 * inputs
        outputs, = struct.unpack_from("<I", blob, pos)
        if outputs > MAX_PINS:
            return None
        pos += 4 + 8 * outputs
        size, = struct.unpack_from("<I", blob, pos)
        pos += 4 + 8
    except struct.error:
        return None
    if size > MAX_STATE_BYTES or pos + size > len(blob):
        return None
    return blob[pos:pos + size]


def _vst3_parts(data: bytes) -> tuple[bytes, bytes] | None:
    """(état du composant, état du contrôleur) d'un bloc VST3 de REAPER.

    REAPER écrit deux fois « taille, indicateur, données » : le composant, puis
    le contrôleur. Une disposition sans indicateur est acceptée aussi ; la bonne
    est celle dont les tailles tombent juste sur la fin du bloc."""
    def u32(pos: int) -> int | None:
        return struct.unpack_from("<I", data, pos)[0] if pos + 4 <= len(data) else None

    size, flag = u32(0), u32(4)
    if not size:
        return None
    for extra in (4, 0):                          # avec, puis sans indicateur
        start = 4 + extra
        length = u32(start + size)
        if length is not None and start + size + 4 + extra + length == len(data):
            return data[start:start + size], data[start + size + 4 + extra:]
    # Fin non reconnue : le composant seul (le contrôleur ne garde souvent que l'interface)
    start = 8 if flag in (0, 1) and 8 + size <= len(data) else 4
    return (data[start:start + size], b"") if start + size <= len(data) else None


def vst3_state(data: bytes) -> bytes | None:
    """Réglages VST3 de REAPER → format de reka-host (RK31). L'état du contrôleur
    (souvent l'interface seule) n'est repris que s'il est clairement délimité."""
    parts = _vst3_parts(data)
    if parts is None:
        return None
    component, controller = parts
    return (VST3_STATE_MAGIC + struct.pack("<I", len(component)) + component
            + struct.pack("<I", len(controller)) + controller)


def parse_vst(node: Node, enabled: bool) -> RppFx:
    """Bloc <VST "VST3: Nom (Éditeur)" fichier 0 "nom perso" id{classe} …>."""
    args = node.args
    display = args[0] if args else ""
    name, vendor, instrument = split_display_name(display)
    kind = "VST3" if display.upper().startswith("VST3") else "VST2"
    file = args[1] if len(args) > 1 else ""
    file = file.replace("\\", "/").rsplit("/", 1)[-1]
    if kind == "VST2" and file.lower().endswith(".vst3"):
        kind = "VST3"
    custom = args[3] if len(args) > 3 else ""
    ident = args[4] if len(args) > 4 else ""
    uid = ""
    if kind == "VST3":
        match = re.search(r"\{([0-9A-Fa-f]{32})\}", ident)
        uid = match.group(1).upper() if match else ""
    else:
        match = re.match(r"-?\d+", ident)
        uid = match.group(0) if match and match.group(0) not in ("0", "-0") else ""

    state, error = None, False
    data_lines = [line[0] for line in node.lines() if line]
    if data_lines:
        blob = decode_base64_lines(data_lines)
        data = reaper_plugin_data(blob) if blob is not None else None
        if data is not None and kind == "VST3":
            data = vst3_state(data)
        elif data is not None:
            data = VST2_CHUNK_MAGIC + data if data else None
        if data is None:
            error = True
            log.warning("Réglages de « %s » illisibles : plugin repris sans réglages.", name)
        state = data
    return RppFx(kind=kind, name=(custom or name or Path(file).stem)[:200], vendor=vendor,
                 file=file, uid=uid, enabled=enabled, state=state, state_error=error,
                 instrument=instrument)


def _disabled(fx: RppFx) -> RppFx:
    return replace(fx, enabled=False)


def parse_chain(chain: Node) -> list[RppFx]:
    """Effets d'un bloc <FXCHAIN> ou <FXCHAIN_REC>, dans l'ordre. Une ligne
    « BYPASS bypass hors-ligne » précède chaque effet, « FXID {…} » le suit."""
    result: list[RppFx] = []
    bypassed = offline = False
    single = False                                # le dernier bloc lu était un effet seul
    for item in chain.items:
        if isinstance(item, list):
            if item and item[0] == "FXID" and len(item) > 1 and single:
                result[-1] = replace(result[-1], ident=item[1].upper())
            if item and item[0] == "BYPASS":
                bypassed = len(item) > 1 and item[1] == "1"
                offline = len(item) > 2 and item[2] == "1"
            continue
        enabled = not (bypassed or offline)
        bypassed = offline = False
        single = item.name == "VST"
        if item.name == "VST":
            result.append(parse_vst(item, enabled))
        elif item.name == "CONTAINER":           # REAPER 7 : effets regroupés, mis à plat
            inner = parse_chain(item)
            result += inner if enabled else [_disabled(fx) for fx in inner]
        elif item.name in OTHER_KINDS:
            label = item.args[0] if item.args else item.name
            name = split_display_name(label)[0] if ":" in label else Path(label).stem or label
            result.append(RppFx(kind=OTHER_KINDS[item.name], name=name, enabled=enabled))
    return result


def project_labels(root: Node) -> dict[str, tuple[str, str]]:
    """(surnom, couleur) des effets étiquetés dans REKA, par identifiant d'effet."""
    labels = {}
    for state in root.children("EXTSTATE"):
        for section in state.children(RPP_SECTION):
            for line in section.lines():
                if len(line) == 2:
                    labels[line[0].upper()] = unpack_label(line[1])
    return labels


def project_tracks(root: Node) -> list[RppTrack]:
    tracks = []
    for index, node in enumerate(root.children("TRACK")):
        name = " ".join(node.value("NAME") or []) or f"Piste {index + 1}"
        rec = node.value("REC") or []
        try:
            rec_input = int(rec[1]) if len(rec) > 1 else -1
        except ValueError:
            rec_input = -1
        fx_flag = node.value("FX")
        fx: list[RppFx] = []
        for chain_name in ("FXCHAIN_REC", "FXCHAIN"):     # FX d'entrée d'abord
            for chain in node.children(chain_name):
                fx += parse_chain(chain)
        tracks.append(RppTrack(name=name, rec_input=rec_input,
                               fx_enabled=not (fx_flag and fx_flag[0] == "0"),
                               fx=tuple(fx), index=index))
    return tracks


def read_project(path: Path) -> tuple[Node, bytes]:
    path = Path(path)
    try:
        if path.stat().st_size > MAX_RPP_BYTES:
            raise RppError("Ce projet REAPER est trop gros pour être converti.")
        data = path.read_bytes()
    except OSError as exc:
        raise RppError(f"Projet REAPER illisible : {exc}") from exc
    if not data.lstrip().startswith(b"<REAPER_PROJECT"):
        raise RppError("Ce fichier n'est pas un projet REAPER.")
    return parse_rpp(data.decode("utf-8", errors="replace")), data


# --------------------------------------------------------------------------- #
# Conversion
# --------------------------------------------------------------------------- #
@dataclass
class Conversion:
    chains: dict
    project_name: str
    strips: list[tuple[str, str, int]] = field(default_factory=list)  # (strip, piste, effets)
    notes: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)                  # plugins introuvables

    @property
    def effect_count(self) -> int:
        return sum(len(s["fx"]) for s in self.chains["strips"])

    def summary(self) -> str:
        count = self.effect_count
        lines = [f"Projet « {self.project_name} » : {count} effet{'s' if count > 1 else ''} "
                 "repris pour le moteur REKA."]
        for strip, track, n in self.strips:
            lines.append(f"  • {strip} ← piste « {track} » ({n} effet{'s' if n > 1 else ''})")
        return "\n".join(lines + self.notes)


def reaper_plugin_dirs(cfg: dict) -> list[Path]:
    """Dossier des plugins livrés avec REAPER (ReaEQ, ReaComp…)."""
    from core.process_manager import REAPER_SPEC, find_executable

    try:
        exe = find_executable(REAPER_SPEC, cfg.get("reaper", {}).get("path"))
    except Exception:          # registre / processus inaccessibles : pas grave ici
        log.debug("REAPER non trouvé pour ses plugins.", exc_info=True)
        exe = None
    return [exe.parent / "Plugins" / "FX"] if exe is not None else []


def installed_plugins(cfg: dict) -> list[PluginInfo]:
    from core.apo_ctrl import scan_vst2

    plugins = scan_plugins(cfg.get("vst", {}).get("extra_dirs", []))
    known = {p.add_name.lower() for p in plugins}
    for plugin in scan_vst2(reaper_plugin_dirs(cfg)):
        add_name = f"VST2:{plugin.add_name}"
        if add_name.lower() not in known:
            plugins.append(PluginInfo(plugin.name, add_name, "VST2", "Cockos"))
    return plugins


def _plugin_index(plugins: list[PluginInfo]) -> dict[tuple[str, str], str]:
    from core.reka_host import parse_add_name

    index: dict[tuple[str, str], str] = {}
    for plugin in plugins:
        ref = parse_add_name(plugin.add_name)
        if ref is not None:
            name = ref.path.replace("\\", "/").rsplit("/", 1)[-1].lower()
            index.setdefault((ref.format, name), ref.path)
            if ref.format == "VST2":       # REAPER note parfois x64 / x86 à part
                index.setdefault((ref.format, Path(name).stem), ref.path)
    return index


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n > 1 else ''}"


def convert_project(path: Path, cfg: dict, plugins: list[PluginInfo] | None = None) -> Conversion:
    """Chaînes d'effets du moteur REKA, tirées d'un projet REAPER. `plugins` :
    plugins installés (cherchés sur le disque si None), pour retrouver chaque
    plugin par son nom de fichier."""
    root, _data = read_project(path)
    tracks, labels = project_tracks(root), project_labels(root)
    channels = strip_channels(cfg)
    names = list(cfg.get("ui", {}).get("strip_names", []))
    names += [f"Strip {i + 1}" for i in range(len(names), len(channels))]

    by_channel = strip_tracks([t.info() for t in tracks], channels)
    chosen: list[RppTrack | None] = [tracks[info.index] if info is not None else None
                                     for info in by_channel]
    used = {t.index for t in chosen if t is not None}
    for i, track in enumerate(chosen):           # sinon : piste au même nom que la strip
        if track is None:
            other = next((t for t in tracks if t.index not in used
                          and t.name.strip().lower() == names[i].strip().lower()), None)
            if other is not None:
                chosen[i] = other
                used.add(other.index)

    if plugins is None:
        plugins = installed_plugins(cfg)
    index = _plugin_index(plugins)
    conversion = Conversion(chains=empty_chains(len(channels)), project_name=Path(path).stem)
    skipped: list[str] = []
    unreadable: list[str] = []
    for i, track in enumerate(chosen):
        if track is None:
            continue
        strip = conversion.chains["strips"][i]
        strip["enabled"] = track.fx_enabled
        for fx in track.fx:
            if fx.kind not in ("VST2", "VST3") or fx.instrument:
                skipped.append(f"{fx.name} ({'instrument' if fx.instrument else fx.kind})")
                continue
            if len(strip["fx"]) >= MAX_FX_PER_STRIP:
                skipped.append(f"{fx.name} (plus de {MAX_FX_PER_STRIP} effets sur la piste)")
                continue
            name = fx.file.lower()
            found = index.get((fx.kind, name)) or index.get((fx.kind, Path(name).stem))
            if found is None:
                conversion.missing.append(fx.name)
            if fx.state_error:
                unreadable.append(fx.name)
            strip["fx"].append({
                "format": fx.kind, "path": found or fx.file or fx.name, "uid": fx.uid,
                "name": fx.name, "vendor": fx.vendor, "enabled": fx.enabled,
                "state": base64.b64encode(fx.state).decode("ascii") if fx.state else "",
                **label_fields(*labels.get(fx.ident, ("", ""))),
            })
        conversion.strips.append((names[i], track.name, len(strip["fx"])))

    conversion.chains = clean_chains(conversion.chains, len(channels))
    left = [t.name for t in tracks if t.index not in used
            and any(f.kind in ("VST2", "VST3") for f in t.fx)]
    if not any(n for _s, _t, n in conversion.strips) and not left:
        raise RppError("Aucun effet VST2 / VST3 à reprendre dans ce projet REAPER.")
    if left:
        conversion.notes.append(
            f"Pistes avec effets sans strip correspondante (ni canal ni nom) : {', '.join(left)}. "
            "Renomme-les comme tes strips pour les reprendre.")
    if skipped:
        conversion.notes.append(f"Non gérés par le moteur REKA, pas repris : {', '.join(skipped)}.")
    if unreadable:
        conversion.notes.append(f"Réglages non lus (repris par défaut) : {', '.join(unreadable)}.")
    if conversion.missing:
        conversion.notes.append(
            f"Pas installés sur ce PC : {', '.join(conversion.missing)}. Leurs réglages sont "
            "gardés ; REKA les retrouvera par nom de fichier une fois installés.")
    log.info("Projet REAPER converti (%s) : %s, %s.", path, _plural(conversion.effect_count, "effet"),
             _plural(len(conversion.missing), "plugin introuvable"))
    return conversion


def reka_config(cfg: dict) -> dict:
    """Config du .reka : celle de REKA, sur le moteur d'effets intégré."""
    result = copy.deepcopy(cfg)
    result.setdefault("effects", {})["host"] = HOST_REKA
    return result


def write_reka(cfg: dict, project: Path, target: Path,
               plugins: list[PluginInfo] | None = None) -> tuple[backup.Backup, Conversion]:
    """Convertit `project` et écrit le .reka `target` (extension ajoutée si besoin) :
    config actuelle + moteur REKA + chaînes converties + le projet d'origine."""
    project, target = Path(project), Path(target)
    if target.suffix.lower() != backup.EXTENSION:
        target = target.with_name(target.name + backup.EXTENSION)
    conversion = convert_project(project, cfg, plugins)
    fd, name = tempfile.mkstemp(prefix="chains-", suffix=".json", dir=str(target.parent))
    os.close(fd)
    chains = Path(name)
    try:
        save_chains_file(chains, conversion.chains)
        saved = backup.export_backup(reka_config(cfg), target, project, chains=chains)
    except OSError as exc:
        raise RppError(f"Conversion impossible : {exc}") from exc
    except backup.BackupError as exc:
        raise RppError(str(exc)) from exc
    finally:
        chains.unlink(missing_ok=True)
    return saved, conversion
