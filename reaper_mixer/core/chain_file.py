"""
Chaîne d'effets d'une seule entrée, à partager : fichier « .rekafx ».

Une sauvegarde .reka emporte toute la config. Un .rekafx n'emporte que les
effets d'une entrée (« Voix radio »), dans l'ordre, avec leurs réglages : on
l'envoie à un ami, qui le charge sur l'entrée de son choix (menu « ⋯ » de la
zone d'effets).

Le fichier est une archive zip :
  - manifest.json : version de REKA, date, nom de la chaîne, moteur d'effets ;
  - chain.json    : les effets, un par un (voir ChainFx).

Chaque effet porte ses réglages dans un format commun aux moteurs (`state`,
celui de reka-host) et, s'il vient de REAPER, son bloc de projet tel quel
(`reaper`) : de REAPER à REAPER, rien n'est converti. Les plugins eux-mêmes ne
sont pas dans le fichier : ils doivent être installés sur le PC qui le charge.
Ceux qui manquent sont signalés avant le chargement (EffectsHost.check_chain).

Le surnom et la couleur d'un effet (core/fx_label.py) partent avec lui.

Aucun chemin n'est écrit : seul le nom de fichier de chaque plugin part avec la
chaîne. À la lecture, rien n'est cru sur parole : tailles limitées, types
vérifiés, blocs REAPER contrôlés (core/reaper_chain.py).
"""

from __future__ import annotations

import base64
import binascii
import datetime
import json
import logging
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from core import config
from core.effects import HOSTS
from core.fx_label import clean_alias, clean_color, label_fields

log = logging.getLogger(__name__)

EXTENSION = ".rekafx"
FILE_FILTER = f"Chaîne d'effets REKA (*{EXTENSION})"
FORMAT = 1
FILE_TYPE = "chain"                     # manifest.json : distingue la chaîne d'une sauvegarde
MANIFEST, CHAIN = "manifest.json", "chain.json"
PREVIOUS_NAME = f"avant-chargement{EXTENSION}"   # effets remplacés par le dernier chargement
MAX_FX = 32
MAX_MANIFEST_BYTES = 64 * 1024
MAX_CHAIN_BYTES = 64 * 1024 * 1024
MAX_STATE_BYTES = 16 * 1024 * 1024      # réglages d'un plugin (décodés)

VST2, VST3 = "VST2", "VST3"
KINDS = (VST2, VST3, "JS", "CLAP", "AU", "DX", "LV2")

# Résultat de la recherche d'un effet sur ce PC
PRESENT, MISSING, UNSUPPORTED, UNKNOWN = "present", "missing", "unsupported", "unknown"


class ChainFileError(Exception):
    """Erreur présentable telle quelle à l'utilisateur."""


@dataclass(frozen=True)
class ChainFx:
    """Un effet de la chaîne, indépendant du moteur qui l'a enregistré."""

    kind: str                            # un des KINDS
    name: str                            # « Pro-Q 4 »
    vendor: str = ""
    file: str = ""                       # nom de fichier du plugin (.vst3, .dll), jamais un chemin
    uid: str = ""
    enabled: bool = True
    state: str = ""                      # réglages au format de reka-host, en base64
    reaper: tuple[str, ...] = ()         # bloc du projet REAPER, contrôlé
    alias: str = ""                      # surnom et couleur (core/fx_label.py), "" = aucun
    color: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} ({self.vendor})" if self.vendor else self.name

    @property
    def has_settings(self) -> bool:
        return bool(self.state or self.reaper)

    def state_bytes(self) -> bytes:
        return base64.b64decode(self.state) if self.state else b""

    def to_json(self) -> dict:
        data: dict[str, Any] = {"kind": self.kind, "name": self.name, "vendor": self.vendor,
                                "file": self.file, "uid": self.uid, "enabled": self.enabled,
                                "state": self.state, **label_fields(self.alias, self.color)}
        if self.reaper:
            data["reaper"] = list(self.reaper)
        return data


@dataclass(frozen=True)
class ChainCheck:
    """Un effet peut-il être chargé sur ce PC, et avec quels réglages ?"""

    status: str                          # PRESENT, MISSING, UNSUPPORTED ou UNKNOWN
    detail: str = ""                     # précision affichée à côté du plugin

    @property
    def loadable(self) -> bool:
        return self.status in (PRESENT, UNKNOWN)


@dataclass(frozen=True)
class ChainReply:
    """Réponse d'un moteur à request_chain : les effets d'une strip, ou une erreur."""

    request: str
    strip: int
    effects: tuple[ChainFx, ...] = ()
    notes: tuple[str, ...] = ()          # ce qui n'a pas pu être repris
    error: str = ""


@dataclass(frozen=True)
class ChainFile:
    """Contenu d'un fichier .rekafx, lu et vérifié."""

    name: str
    effects: tuple[ChainFx, ...]
    version: str = ""
    created: str = ""
    host: str = ""                       # moteur d'effets qui l'a enregistré
    notes: tuple[str, ...] = field(default=())

    def describe(self) -> str:
        """« 3 effets, enregistrés avec REAPER le 22/12/2026 »."""
        count = len(self.effects)
        text = f"{count} effet{'s' if count > 1 else ''}"
        if self.host in HOSTS or re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", self.created):
            text += f", enregistré{'s' if count > 1 else ''}"
        if self.host in HOSTS:
            text += f" avec {HOSTS[self.host].label}"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", self.created):
            year, month, day = self.created[:10].split("-")
            text += f" le {day}/{month}/{year}"
        return text


# --------------------------------------------------------------------------- #
# Vérification
# --------------------------------------------------------------------------- #
def _text(value: Any, limit: int = 200) -> str:
    """Texte d'une ligne, sans caractère de contrôle (jamais de retour à la ligne)."""
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ""
    return "".join(c for c in str(value) if c.isprintable()).strip()[:limit]


def file_name(path: Any) -> str:
    """Nom de fichier seul : ni dossier, ni lecteur (« C:\\… », « .. »)."""
    name = _text(path, 1024).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    name = name.rsplit(":", 1)[-1]
    return "" if name in (".", "..") else name[:200]


def clean_state(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_STATE_BYTES * 4 // 3 + 4:
        return ""
    try:
        base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return ""
    return value


def clean_fx(value: Any) -> ChainFx | None:
    """Effet lu dans un fichier : None s'il n'a pas la bonne forme."""
    from core.reaper_chain import clean_block

    if not isinstance(value, dict):
        return None
    kind = _text(value.get("kind"), 8).upper()
    name = _text(value.get("name")) or Path(file_name(value.get("file"))).stem
    if kind not in KINDS or not name:
        return None
    block = value.get("reaper")
    return ChainFx(kind=kind, name=name, vendor=_text(value.get("vendor")),
                   file=file_name(value.get("file")), uid=_text(value.get("uid"), 128),
                   enabled=value.get("enabled") is not False, state=clean_state(value.get("state")),
                   reaper=clean_block(block, kind) if isinstance(block, list) else (),
                   alias=clean_alias(value.get("alias")), color=clean_color(value.get("color")))


def clean_name(name: str, default: str = "Chaîne d'effets") -> str:
    return _text(name, 60) or default


def default_file_name(name: str) -> str:
    """Nom de fichier proposé pour une chaîne (caractères refusés par Windows retirés)."""
    stem = re.sub(r'[<>:"/\\|?*]', " ", clean_name(name))
    return (" ".join(stem.split()).strip(". ") or "Chaîne d'effets") + EXTENSION


# --------------------------------------------------------------------------- #
# Écriture et lecture
# --------------------------------------------------------------------------- #
def write_chain(target: Path, effects: Iterable[ChainFx], host: str, name: str = "") -> ChainFile:
    """Écrit la chaîne dans `target` (remplacé d'un coup, une fois complet) et la
    relit. Le nom de la chaîne est celui du fichier, sauf si `name` est donné."""
    target = Path(target)
    if target.suffix.lower() != EXTENSION:
        target = target.with_name(target.name + EXTENSION)
    effects = list(effects)[:MAX_FX]
    if not effects:
        raise ChainFileError("Aucun effet à enregistrer sur cette entrée.")
    manifest = {
        "app": config.APP_NAME, "type": FILE_TYPE, "format": FORMAT, "version": config.APP_VERSION,
        "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "name": clean_name(name or target.stem), "host": host,
    }
    tmp = target.with_name(target.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False))
            archive.writestr(CHAIN, json.dumps({"fx": [fx.to_json() for fx in effects]},
                                               ensure_ascii=False))
        os.replace(tmp, target)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ChainFileError(f"Enregistrement impossible : {exc}") from exc
    log.info("Chaîne d'effets enregistrée : %s (%d effets)", target, len(effects))
    return read_chain(target)


def _json_member(archive: zipfile.ZipFile, name: str, limit: int) -> dict:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise ChainFileError("Ce fichier n'est pas une chaîne d'effets REKA.") from exc
    if info.file_size > limit:
        raise ChainFileError("Ce fichier est trop gros pour une chaîne d'effets REKA.")
    with archive.open(info) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ChainFileError("Ce fichier est trop gros pour une chaîne d'effets REKA.")
    try:
        value = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ChainFileError("Chaîne d'effets illisible (fichier abîmé).") from exc
    if not isinstance(value, dict):
        raise ChainFileError("Chaîne d'effets illisible (fichier abîmé).")
    return value


def read_chain(path: Path) -> ChainFile:
    """Lit et vérifie un fichier .rekafx ; lève ChainFileError s'il n'est pas utilisable."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = _json_member(archive, MANIFEST, MAX_MANIFEST_BYTES)
            if manifest.get("app") != config.APP_NAME:
                raise ChainFileError("Ce fichier n'est pas une chaîne d'effets REKA.")
            if manifest.get("type") != FILE_TYPE:
                raise ChainFileError("Ce fichier est une sauvegarde de toute la config de REKA : "
                                     "importe-la dans ⚙ → Général → Importer.")
            file_format = manifest.get("format")
            if isinstance(file_format, (int, float)) and file_format > FORMAT:
                raise ChainFileError("Cette chaîne d'effets vient d'une version plus récente de "
                                     "REKA : mets REKA à jour avant de la charger.")
            document = _json_member(archive, CHAIN, MAX_CHAIN_BYTES)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
        raise ChainFileError("Ce fichier n'est pas une chaîne d'effets REKA lisible.") from exc
    raw = document.get("fx")
    raw = raw if isinstance(raw, list) else []
    effects = tuple(fx for fx in (clean_fx(item) for item in raw[:MAX_FX]) if fx is not None)
    if not effects:
        raise ChainFileError("Cette chaîne ne contient aucun effet utilisable.")
    notes = []
    if len(raw) > len(effects):
        dropped = len(raw) - len(effects)
        notes.append(f"{dropped} effet{'s' if dropped > 1 else ''} illisible"
                     f"{'s' if dropped > 1 else ''} dans le fichier.")
    return ChainFile(name=clean_name(manifest.get("name") or path.stem), effects=effects,
                     version=_text(manifest.get("version"), 20),
                     created=_text(manifest.get("created"), 40), host=_text(manifest.get("host"), 20),
                     notes=tuple(notes))


# --------------------------------------------------------------------------- #
# Recherche des plugins par nom de fichier (moteurs REKA et Equalizer APO)
# --------------------------------------------------------------------------- #
def file_key(name: str) -> str:
    """Nom de fichier comparable : REAPER remplace parfois les espaces par « _ »."""
    return re.sub(r"[^a-z0-9.]+", "_", file_name(name).lower())


def missing_names(effects: Iterable[ChainFx], checks: Iterable[ChainCheck]) -> list[str]:
    """Plugins absents, une fois chacun, dans l'ordre de la chaîne."""
    names: list[str] = []
    for fx, check in zip(effects, checks):
        if check.status == MISSING and fx.label not in names:
            names.append(fx.label)
    return names
