"""
Effets d'une piste REAPER ↔ chaîne d'effets à partager (core/chain_file.py).

Le pont Lua donne et reçoit le bloc <FXCHAIN …> d'une piste, tel que REAPER
l'écrit dans ses projets. Ce module le découpe en effets (split_effects), le
reconstruit (build_fxchain), et contrôle les blocs venus d'un fichier partagé
(clean_block) avant qu'ils n'arrivent dans REAPER.

Ce qui part avec un effet : son bloc (plugin et réglages), le dosage
effet / son d'origine (WET), et le nom du preset. Ce qui ne part pas : les
fenêtres (positions), les enveloppes d'automation, les commentaires, les
effets vidéo (ils contiennent du code) et l'analyseur « REKA Spectrum ». Un
conteneur (REAPER 7) est mis à plat, comme à la conversion d'un projet.

Réglages d'un moteur à l'autre : `state` (format de reka-host) est tiré du bloc
par core/rpp_import.py ; dans l'autre sens, vst_chunk() refait ce que REAPER
attend de TrackFX_SetNamedConfigParm(…, "vst_chunk", …).
"""

from __future__ import annotations

import base64
import re
import struct
from dataclasses import replace
from typing import Any, Iterable

from core.chain_file import (MAX_FX, MISSING, PRESENT, UNKNOWN, VST2, VST3, ChainCheck, ChainFx,
                             file_key, file_name)
from core.fx_label import unpack_label
from core.rpp_import import Node, parse_vst, split_display_name, tokenize

ANALYZER_MARKS = ("reka_spectrum", "REKA Spectrum")
CHAIN_BLOCKS = ("FXCHAIN", "FXCHAIN_REC", "CONTAINER")     # leur contenu est une suite d'effets
FX_BLOCKS = {"VST": None, "JS": "JS", "CLAP": "CLAP", "AU": "AU", "DX": "DX", "LV2": "LV2"}
JS_DATA = ("JS_SER", "JS_PINMAP")                          # données d'un effet JS, après son bloc
_NUMBERS = re.compile(r"(?:WET|PARALLEL|WAK)(?: -?\d+(?:\.\d+)?){1,4}")
_BASE64 = re.compile(r"[A-Za-z0-9+/=]*")
MAX_BLOCK_LINES = 200_000
MAX_LINE = 65536


def _block_name(line: str) -> str:
    parts = line[1:].split(None, 1)
    return parts[0].upper() if parts else ""


def _block_end(lines: list[str], start: int) -> int | None:
    """Ligne « > » qui ferme le bloc ouvert à `start`, None s'il n'est jamais fermé."""
    depth = 0
    for i in range(start, len(lines)):
        if lines[i].startswith("<"):
            depth += 1
        elif lines[i] == ">":
            depth -= 1
            if depth == 0:
                return i
    return None


def _extra_line(line: str) -> bool:
    """Ligne gardée après le bloc d'un effet : dosage, traitement en parallèle, nom du preset."""
    if line.startswith("PRESETNAME "):
        return len(tokenize(line)) == 2
    return _NUMBERS.fullmatch(line) is not None


def clean_block(value: Iterable[Any], kind: str) -> tuple[str, ...]:
    """Bloc d'un effet venu d'un fichier partagé : un seul effet complet, du type
    annoncé, suivi des seules lignes connues. () si quelque chose cloche."""
    lines: list[str] = []
    for raw in value:
        if len(lines) >= MAX_BLOCK_LINES or not isinstance(raw, str) or len(raw) > MAX_LINE:
            return ()
        line = raw.strip().replace("\t", " ")
        if any(not c.isprintable() for c in line):
            return ()
        if line:
            lines.append(line)
    if not lines or not lines[0].startswith("<"):
        return ()
    name = _block_name(lines[0])
    if name not in FX_BLOCKS or (FX_BLOCKS[name] or VST2) != (VST2 if kind == VST3 else kind):
        return ()
    end = _block_end(lines, 0)
    if end is None:
        return ()
    if name == "VST":
        if any(not _BASE64.fullmatch(line) for line in lines[1:end]):
            return ()                             # un bloc VST ne contient que du base64
        for token in tokenize(lines[0][1:])[2:3]:          # fichier du plugin : jamais un chemin
            bare = file_name(token)
            if token and not bare:
                return ()
            if token != bare:
                lines[0] = lines[0].replace(token, bare)
    i = end + 1
    while i < len(lines):
        if lines[i].startswith("<"):
            stop = _block_end(lines, i)
            if name != "JS" or _block_name(lines[i]) not in JS_DATA or stop is None:
                return ()
            i = stop + 1
        elif _extra_line(lines[i]):
            i += 1
        else:
            return ()
    return tuple(lines)


def display_name(block: tuple[str, ...]) -> str:
    """Nom sous lequel REAPER connaît l'effet : « VST3: Pro-Q 4 (FabFilter) », ou
    pour un effet JS son chemin dans le dossier Effects (« utility/volume »)."""
    tokens = tokenize(block[0][1:]) if block else []
    return tokens[1] if len(tokens) > 1 else ""


def _effect(block: list[str], enabled: bool) -> ChainFx | None:
    name = _block_name(block[0])
    tokens = tokenize(block[0][1:])
    args = tokens[1:]
    if name == "VST":
        end = _block_end(block, 0) or 0
        fx = parse_vst(Node("VST", args, [[line] for line in block[1:end]]), enabled)
        return ChainFx(kind=fx.kind, name=fx.name, vendor=fx.vendor, file=file_name(fx.file), uid=fx.uid,
                       enabled=enabled,
                       state=base64.b64encode(fx.state).decode("ascii") if fx.state else "",
                       reaper=clean_block(block, fx.kind))
    label = args[0] if args else ""
    if not label:
        return None
    if name == "JS":
        custom = args[1] if len(args) > 1 else ""
        shown, vendor = custom or label.replace("\\", "/").rsplit("/", 1)[-1], ""
    else:
        shown, vendor, _instrument = split_display_name(label)
    return ChainFx(kind=FX_BLOCKS[name] or name, name=shown, vendor=vendor, enabled=enabled,
                   reaper=clean_block(block, FX_BLOCKS[name] or name))


def split_effects(text: str) -> tuple[list[ChainFx], list[str]]:
    """Effets d'un bloc <FXCHAIN>, dans l'ordre, et ce qui n'a pas été repris.

    Le pont écrit avant le bloc une ligne « FXLABEL {identifiant} étiquette » par
    effet qui a un surnom ou une couleur (core/fx_label.py) ; l'identifiant est
    celui que REAPER donne à l'effet (ligne FXID, après son bloc)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    labels: dict[str, tuple[str, str]] = {}
    while lines and lines[0].startswith("FXLABEL "):
        fields = lines.pop(0).split()
        if len(fields) == 3:
            labels[fields[1].upper()] = unpack_label(fields[2])
    found: list[tuple[list[str], bool]] = []
    idents: list[str] = []                     # identifiant de chaque effet de `found`
    notes: list[str] = []
    enclosing: list[bool] = []                 # conteneurs ouverts : actifs ou en bypass
    current: list[str] | None = None           # effet auquel se rapportent les lignes suivantes
    enabled, flattened, video = True, False, 0
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("<"):
            name = _block_name(line)
            if name in CHAIN_BLOCKS:
                flattened = flattened or name == "CONTAINER"
                enclosing.append(enabled)
                enabled, current = True, None
                i += 1
                continue
            end = _block_end(lines, i)
            if end is None:
                notes.append("La fin de la chaîne est illisible.")
                break
            block = lines[i:end + 1]
            i = end + 1
            if name in FX_BLOCKS:
                current = None
                if not any(mark in block[0] for mark in ANALYZER_MARKS):
                    current = block
                    found.append((block, enabled and all(enclosing)))
                    idents.append("")
                enabled = True
            elif name in JS_DATA and current is not None:
                current.extend(block)
            elif name == "VIDEO_EFFECT":
                video, current, enabled = video + 1, None, True
            continue
        if line == ">":
            if enclosing:
                enclosing.pop()
            current = None
        elif line.startswith("BYPASS "):
            flags = line.split()
            enabled = not (flags[1:2] == ["1"] or flags[2:3] == ["1"])     # bypass, ou hors ligne
            current = None
        elif current is not None and line.startswith("FXID "):
            idents[-1] = line[5:].strip().upper()
        elif current is not None and _extra_line(line):
            current.append(line)
        i += 1

    effects: list[ChainFx] = []
    lost: list[str] = []
    for (block, on), ident in zip(found, idents):
        fx = _effect(block, on)
        if fx is None:
            continue
        if ident in labels:
            fx = replace(fx, alias=labels[ident][0], color=labels[ident][1])
        if not fx.reaper and not fx.state:
            lost.append(fx.name)
        effects.append(fx)
    if len(effects) > MAX_FX:
        notes.append(f"Seuls les {MAX_FX} premiers effets sont repris.")
        effects = effects[:MAX_FX]
    if flattened:
        notes.append("Les conteneurs de REAPER sont mis à plat : leurs effets se suivent.")
    if video:
        notes.append("Les effets vidéo ne sont pas repris.")
    if lost:
        notes.append(f"Réglages non lus : {', '.join(lost)}.")
    return effects, notes


def build_fxchain(effects: Iterable[ChainFx]) -> str:
    """Bloc <FXCHAIN> de REAPER pour ces effets (qui ont tous leur bloc REAPER)."""
    lines = ["<FXCHAIN", "SHOW 0", "LASTSEL 0", "DOCKED 0"]
    for fx in effects:
        lines.append(f"BYPASS {0 if fx.enabled else 1} 0 0")
        lines += fx.reaper
        if not any(line.startswith("WAK ") for line in fx.reaper):
            lines.append("WAK 0 0")
    return "\n".join([*lines, ">", ""])


# --------------------------------------------------------------------------- #
# Réglages du moteur REKA → REAPER
# --------------------------------------------------------------------------- #
def vst_chunk(fx: ChainFx) -> str:
    """Réglages d'un effet venu d'un autre moteur, tels que REAPER les attend pour
    « vst_chunk » (base64), ou "" s'il n'y en a pas."""
    state = fx.state_bytes()
    magic, data = state[:4], state[4:]
    if magic == b"RKC2":                       # « chunk » du plugin VST2
        chunk = data
    elif magic == b"RKP2":                     # programme, nombre, puis chaque paramètre
        if len(data) < 8:
            return ""
        count, = struct.unpack_from("<i", data, 4)
        chunk = data[8:8 + 4 * max(0, count)]
    elif magic == b"RK31":                     # VST3 : composant puis contrôleur
        try:
            size, = struct.unpack_from("<I", data, 0)
            component = data[4:4 + size]
            length, = struct.unpack_from("<I", data, 4 + size)
            controller = data[8 + size:8 + size + length]
        except struct.error:
            return ""
        chunk = (struct.pack("<II", len(component), 1) + component
                 + struct.pack("<II", len(controller), 1 if controller else 0) + controller)
    else:
        return ""
    return base64.b64encode(chunk).decode("ascii") if chunk else ""


# --------------------------------------------------------------------------- #
# Plugins installés dans REAPER
# --------------------------------------------------------------------------- #
def installed_name(fx: ChainFx, installed: list[tuple[str, str]]) -> str | None:
    """Nom de l'effet dans la liste de REAPER [(« VST3: Pro-Q 4 (FabFilter) »,
    identifiant)], retrouvé par son nom ou par son fichier. None s'il est absent."""
    display = display_name(fx.reaper)
    if fx.kind == "JS":
        path = display.replace("\\", "/").strip("/").lower()
        for name, ident in installed:
            ident = ident.replace("\\", "/").strip("/").lower()
            if name.upper().startswith("JS:") and path and (
                    ident == path or ident.endswith("/" + path) or path == name[3:].strip().lower()):
                return name
        return None
    wanted = display.lower()
    if wanted:
        for name, _ident in installed:
            if name.lower() == wanted:
                return name
    if fx.kind not in (VST2, VST3) or not fx.file:
        return None
    key = file_key(fx.file)
    for name, ident in installed:
        prefix = name.partition(":")[0].strip().upper()
        if prefix.startswith("VST3") != (fx.kind == VST3) or not prefix.startswith("VST"):
            continue
        if file_key(ident.split("<", 1)[0]) == key:
            return name
    return None


def check_effects(effects: Iterable[ChainFx],
                  installed: list[tuple[str, str]] | None) -> list[ChainCheck]:
    """Chaque effet est-il connu de REAPER ? `installed` None : liste indisponible."""
    checks = []
    for fx in effects:
        if fx.reaper:
            detail = ""
        elif fx.state:
            detail = "réglages convertis : vérifie-les à l'oreille"
        else:
            detail = "réglages par défaut"
        if installed is None:
            # Sans la liste, seul un effet qui a son bloc REAPER peut être tenté
            status = UNKNOWN if fx.reaper else MISSING
        else:
            status = PRESENT if installed_name(fx, installed) is not None else MISSING
        checks.append(ChainCheck(status, detail if status != MISSING else ""))
    return checks
