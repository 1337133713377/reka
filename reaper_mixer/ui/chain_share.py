"""
Partage d'une chaîne d'effets, vu de la fenêtre : « Enregistrer la chaîne
d'effets… » et « Charger une chaîne d'effets… » (menu « ⋯ » de chaque entrée,
dans la console comme dans l'écran Pulse).

Les moteurs répondent plus tard (REAPER écrit ses effets dans un fichier) : rien
ici ne bloque la fenêtre. Avant de remplacer les effets d'une entrée, ceux en
place sont enregistrés dans %APPDATA%/REKA/avant-chargement.rekafx ; si cette
copie échoue, rien n'est remplacé.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QFileDialog
from shiboken6 import delete as delete_now

from core import config
from core.chain_file import (FILE_FILTER, PREVIOUS_NAME, ChainFile, ChainFileError, ChainReply,
                             default_file_name, missing_names, read_chain, write_chain)
from core.effects import HOST_APO, HOST_REAPER
from ui.chain_dialog import ChainDialog

log = logging.getLogger(__name__)

PLUGIN_LIST_WAIT_MS = 5000       # liste des plugins demandée à REAPER avant de charger une chaîne


class ChainSharing(QObject):
    """Enregistre et charge les chaînes d'effets des entrées de la fenêtre `window`."""

    def __init__(self, window, host) -> None:
        super().__init__(window)
        self._w, self._host = window, host
        self._folder = Path.home()
        self._pending: dict[str, Callable[[ChainReply], None]] = {}   # demandes en cours
        self._waiting: tuple[int, ChainFile] | None = None    # chaîne lue, liste des plugins attendue
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.timeout.connect(self._plugins_known)
        host.chain_ready.connect(self._on_chain)
        host.installed_fx_ready.connect(self._plugins_known)

    @property
    def available(self) -> bool:
        return bool(self._host.can_share_chain)

    def _name(self, index: int) -> str:
        return self._w.strips[index].strip_name()

    def _say(self, text: str) -> None:
        self._w.toast.show_message(text)

    def _request(self, index: int, done: Callable[[ChainReply], None]) -> None:
        self._pending[self._host.request_chain(index)] = done

    def _on_chain(self, reply: ChainReply) -> None:
        done = self._pending.pop(reply.request, None)
        if done is not None:
            done(reply)

    # -------------------------------------------------------- enregistrement
    def save(self, index: int) -> None:
        """Demande où enregistrer les effets de l'entrée, puis les enregistre."""
        if not self.available or not 0 <= index < len(self._w.strips):
            return
        path, _ = QFileDialog.getSaveFileName(
            self._w, "Enregistrer la chaîne d'effets",
            str(self._folder / default_file_name(self._name(index))), FILE_FILTER)
        if path:
            self._folder = Path(path).parent
            self.save_to(index, path)

    def save_to(self, index: int, path: str | Path) -> None:
        """Le nom de la chaîne (« Voix radio ») est celui du fichier."""
        def write(reply: ChainReply) -> None:
            try:
                if reply.error:
                    raise ChainFileError(reply.error)
                saved = write_chain(Path(path), reply.effects, self._host.kind)
            except ChainFileError as exc:
                self._say(f"Chaîne d'effets non enregistrée : {exc}")
                return
            count = len(saved.effects)
            text = (f"« {saved.name} » enregistrée : {count} effet{'s' if count > 1 else ''}. "
                    "Envoie ce fichier à un ami, qui doit avoir les mêmes plugins.")
            self._say(" ".join([text, *reply.notes]))

        self._request(index, write)

    # ------------------------------------------------------------ chargement
    def load(self, index: int) -> None:
        """Demande un fichier .rekafx, montre ce qu'il contient, puis le charge."""
        if not self.available or not 0 <= index < len(self._w.strips):
            return
        path, _ = QFileDialog.getOpenFileName(self._w, "Charger une chaîne d'effets",
                                              str(self._folder), FILE_FILTER)
        if path:
            self._folder = Path(path).parent
            self.load_from(index, path)

    def load_from(self, index: int, path: str | Path) -> None:
        try:
            chain = read_chain(Path(path))
        except ChainFileError as exc:
            self._say(str(exc))
            return
        self._waiting = (index, chain)
        if self._host.kind == HOST_REAPER and self._host.is_connected:
            # Toujours redemandée : un plugin a pu être installé depuis la dernière fois
            self._wait.start(PLUGIN_LIST_WAIT_MS)
            self._host.request_installed_fx()
        else:
            self._plugins_known()

    def _plugins_known(self, _entries=None) -> None:
        """Plugins de ce PC connus (ou REAPER trop long à répondre) : place au choix."""
        if self._waiting is None:
            return
        self._wait.stop()
        (index, chain), self._waiting = self._waiting, None
        current = len(self._w.strips[index].fx_names())
        checks = self._host.check_chain(list(chain.effects))
        dialog = ChainDialog(chain, checks, self._name(index), current, self._w,
                             restart=self._host.kind == HOST_REAPER)
        accepted = bool(dialog.exec())
        effects, replace = dialog.selected(), dialog.replace
        delete_now(dialog)
        if not accepted or not effects:
            return
        host = self._host
        if host.kind == HOST_APO and not host.strip_device(index) and not self._w.choose_apo_device(index):
            return
        missing = missing_names(chain.effects, checks)
        if replace and current and self._w.persistent:
            self._request(index, lambda reply: self._replace(index, chain, effects, missing, reply))
        else:
            self._apply(index, chain, effects, replace and current > 0, missing)

    def _replace(self, index: int, chain: ChainFile, effects: list, missing: list[str],
                 reply: ChainReply) -> None:
        """Effets en place reçus : mis de côté avant d'être remplacés."""
        try:
            if reply.error:
                raise ChainFileError(reply.error)
            write_chain(config.app_data_dir() / PREVIOUS_NAME, reply.effects, self._host.kind,
                        name=self._name(index))
        except ChainFileError as exc:
            log.warning("Chaîne en place non sauvegardée : %s", exc)
            self._say(f"Rien n'a été remplacé : les effets actuels n'ont pas pu être gardés ({exc})")
            return
        self._apply(index, chain, effects, True, missing, kept=True)

    def _apply(self, index: int, chain: ChainFile, effects: list, replace: bool,
               missing: list[str], kept: bool = False) -> None:
        log.info("Chaîne « %s » : %d effets sur %s%s", chain.name, len(effects), self._name(index),
                 " (à la place des siens)" if replace else "")
        self._host.load_chain(index, effects, replace)
        text = f"« {chain.name} » se charge sur « {self._name(index)} »."
        if kept:
            text += f" Les effets d'avant sont gardés dans « {PREVIOUS_NAME} », dans le dossier de REKA."
        if missing:
            text += f" Absent{'s' if len(missing) > 1 else ''} sur ce PC : {', '.join(missing)}."
        self._say(text)
