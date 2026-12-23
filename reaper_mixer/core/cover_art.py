"""
Pochette de l'album pour le profil Discord.

Discord n'accepte pas l'image donnée par Windows : il lui faut une adresse web.
REKA cherche donc le morceau (titre et artiste) dans le catalogue public de
Deezer, sans compte ni clé, et donne à Discord l'adresse de la pochette.

La recherche n'est faite que si l'utilisateur montre sa musique sur Discord. Un
résultat n'est gardé que si l'artiste et le titre correspondent : mieux vaut le
logo de REKA que la pochette d'un autre.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Callable

from PySide6.QtCore import QObject, Signal

from core import config
from core.media import MediaInfo

log = logging.getLogger(__name__)

SEARCH_URL = "https://api.deezer.com/search"
SEARCH_LIMIT = 25             # assez pour tomber sur le bon album, pas seulement une compilation
TIMEOUT_S = 4.0
MAX_ANSWER = 1024 * 1024
MAX_URL = 256                 # adresse d'image acceptée par Discord
CACHE_SIZE = 200
ERROR_CACHE_S = 60.0          # panne de réseau : nouvelle recherche au bout d'une minute

_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")          # (feat. X), [Official Video]…
_CHANNEL = re.compile(r"(\s+-\s+topic|\s*vevo)$", re.IGNORECASE)   # chaînes YouTube
_DASH = re.compile(r"\s+[-–—]\s+")


def search_deezer(query: str) -> list[dict]:
    """Morceaux trouvés par Deezer. Lève OSError ou ValueError (réseau, réponse illisible)."""
    url = f"{SEARCH_URL}?{urllib.parse.urlencode({'q': query, 'limit': SEARCH_LIMIT})}"
    request = urllib.request.Request(url, headers={
        "User-Agent": f"{config.APP_NAME}/{config.APP_VERSION}", "Accept": "application/json"})
    with urllib.request.build_opener().open(request, timeout=TIMEOUT_S) as response:
        data = json.loads(response.read(MAX_ANSWER).decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ValueError(f"réponse inattendue : {str(data)[:200]}")     # quota dépassé…
    return [item for item in data["data"] if isinstance(item, dict)]


def candidates(media: MediaInfo) -> list[tuple[str, str]]:
    """(artiste, titre) à chercher. Un tiret dans le titre sépare soit une version (« Titre -
    Remastered 2011 », Spotify), soit l'artiste du titre (« Artiste - Titre », vidéos) : les
    deux sont essayés. Sans artiste, rien : un titre seul donnerait n'importe quelle pochette."""
    title = _clean(media.title)
    artist = _CHANNEL.sub("", media.artist.strip())
    left, *right = [part.strip() for part in _DASH.split(title, maxsplit=1)]
    found = [(artist, left)]
    if right:
        video = (left, right[0])
        # L'artiste est déjà dans le titre : c'est une vidéo, à chercher d'abord
        found.insert(0 if _contains(_key(left), _key(artist)) else 1, video)
    return [(a, t) for a, t in found if _key(a) and _key(t)]


def best_cover(results: list[dict], artist: str, title: str, album: str = "") -> str:
    """Adresse de la pochette du résultat qui correspond le mieux, "" si aucun ne correspond."""
    wanted_artist, wanted_title, wanted_album = _key(artist), _title_key(title), _key(album)
    best, best_same_album = "", False
    for item in results:
        found_artist = _key(_text(item.get("artist"), "name"))
        found_title = _title_key(str(item.get("title") or ""))
        url = _text(item.get("album"), "cover_big")
        if not (found_artist and url.startswith("https://") and len(url) <= MAX_URL):
            continue
        if found_title != wanted_title:
            continue
        same_artist = _contains(wanted_artist, found_artist) or _contains(found_artist, wanted_artist)
        same_album = bool(wanted_album) and _key(_text(item.get("album"), "title")) == wanted_album
        # Collectif (« Jul, SCH… » ici, « 13 Organisé » chez Deezer) : l'album suffit, sauf s'il
        # porte le nom du morceau, comme celui de n'importe quelle reprise
        if not (same_artist or (same_album and wanted_album != wanted_title)):
            continue
        if not best or (same_album and not best_same_album):     # sinon : l'ordre de Deezer
            best, best_same_album = url, same_album
    return best


def _text(section, key: str) -> str:
    return str(section.get(key) or "") if isinstance(section, dict) else ""


def _clean(text: str) -> str:
    """Texte sans ses parenthèses, sauf s'il ne reste rien."""
    return " ".join(_BRACKETS.sub(" ", text).split()) or text.strip()


def _key(text: str) -> str:
    """Texte à comparer : sans parenthèses, accents, casse ni ponctuation."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", _clean(text).casefold())
                    if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", plain))


def _title_key(title: str) -> str:
    """Titre à comparer, sans sa version : « Titre - Radio Edit » est le même morceau."""
    return _key(_DASH.split(_clean(title), maxsplit=1)[0])


def _contains(text: str, part: str) -> bool:
    return f" {part} " in f" {text} "


class CoverFinder(QObject):
    """Cherche les pochettes sans bloquer l'interface, et retient les réponses."""

    found = Signal()              # une recherche est finie : `lookup` a la réponse

    def __init__(self, search: Callable[[str], list[dict]] = search_deezer,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._search = search
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple, tuple[str, float]] = OrderedDict()   # adresse, échéance
        self._pending: set[tuple] = set()

    def lookup(self, media: MediaInfo) -> str | None:
        """Adresse de la pochette, "" s'il n'y en a pas, ou None : recherche en cours,
        `found` préviendra."""
        key = (media.artist, media.title, media.album)
        with self._lock:
            if key in self._pending:
                return None
            url, deadline = self._cache.get(key, ("", 0.0))
            if time.monotonic() < deadline:
                self._cache.move_to_end(key)
                return url
            if not candidates(media):
                return ""
            self._pending.add(key)
        threading.Thread(target=self._run, args=(key, media), name="cover-art", daemon=True).start()
        return None

    def _run(self, key: tuple, media: MediaInfo) -> None:
        url, lifetime = "", float("inf")
        try:
            for artist, title in candidates(media):
                url = best_cover(self._search(f"{artist} {title}"), artist, title, media.album)
                if url:
                    break
        except Exception as exc:          # réseau, quota : le profil garde le logo de REKA
            log.info("Pochette introuvable : %s", exc)
            lifetime = ERROR_CACHE_S
        with self._lock:
            self._pending.discard(key)
            self._cache[key] = (url, time.monotonic() + lifetime)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        with contextlib.suppress(RuntimeError):      # REKA s'est fermée entre-temps
            self.found.emit()
