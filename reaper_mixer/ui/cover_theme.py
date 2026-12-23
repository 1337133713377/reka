"""
Couleur de la pochette du morceau en cours, pour le thème qui suit la musique
(option « Couleurs de la musique »).

cover_accent() donne la teinte la plus présente parmi les couleurs vives de la
pochette : ni la moyenne (toujours grise ou brune), ni le noir, le blanc et les
gris, qui ne font pas un accent. Une pochette en noir et blanc n'en a pas : les
couleurs de l'utilisateur restent. Le contraste avec les fonds est réglé
ensuite, dans styles.set_theme().
"""

from __future__ import annotations

import math

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QImageReader

from ui import styles

COVER_DELAY_MS = 250          # pochette reçue : elle doit rester là un instant
NO_COVER_DELAY_MS = 4000      # sans pochette : elle arrive peut-être (relue pendant 4 s)
SAMPLE = 48                   # la pochette est réduite à 48 × 48 points
BINS = 36                     # teintes comparées : une tous les 10°
MIN_SATURATION, MIN_VALUE = 0.22, 0.18      # en dessous : gris ou noir
MIN_COLORED = 0.03            # part de points colorés pour parler d'une couleur
ACCENT_SATURATION = (0.55, 0.92)
ACCENT_LIGHTNESS = (0.46, 0.66)


def _load(cover: bytes) -> QImage | None:
    data = QByteArray(cover)
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > 4 * SAMPLE:
        reader.setScaledSize(size.scaled(QSize(4 * SAMPLE, 4 * SAMPLE), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return None
    return image.scaled(SAMPLE, SAMPLE, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)


def cover_accent(cover: bytes) -> str | None:
    """Couleur « #rrggbb » de la pochette, None si elle est illisible ou sans couleur."""
    image = _load(cover) if cover else None
    if image is None:
        return None
    weights = [0.0] * BINS
    samples: list[tuple[int, float, float, float, float]] = []   # case, poids, teinte, saturation, clarté
    for y in range(SAMPLE):
        for x in range(SAMPLE):
            pixel = image.pixelColor(x, y)
            hue, saturation, value, _alpha = pixel.getHsvF()
            if hue < 0 or saturation < MIN_SATURATION or value < MIN_VALUE:
                continue
            weight = saturation * value
            cell = int(hue * BINS) % BINS
            weights[cell] += weight
            _h, hsl_saturation, lightness, _a = pixel.getHslF()
            samples.append((cell, weight, hue, hsl_saturation, lightness))
    if len(samples) < MIN_COLORED * SAMPLE * SAMPLE:
        return None
    # Une teinte et ses deux voisines : un dégradé ne se partage pas entre deux cases
    best = max(range(BINS), key=lambda n: weights[n] + 0.6 * (weights[n - 1] + weights[(n + 1) % BINS]))
    around = {best, (best - 1) % BINS, (best + 1) % BINS}
    chosen = [sample for sample in samples if sample[0] in around]
    total = sum(weight for _cell, weight, *_rest in chosen)
    angle = math.atan2(sum(w * math.sin(2 * math.pi * h) for _c, w, h, _s, _l in chosen),
                       sum(w * math.cos(2 * math.pi * h) for _c, w, h, _s, _l in chosen))
    saturation = sum(w * s for _c, w, _h, s, _l in chosen) / total
    lightness = sum(w * l for _c, w, _h, _s, l in chosen) / total
    return QColor.fromHslF(
        (angle / (2 * math.pi)) % 1.0,
        min(ACCENT_SATURATION[1], max(ACCENT_SATURATION[0], saturation)),
        min(ACCENT_LIGHTNESS[1], max(ACCENT_LIGHTNESS[0], lightness))).name()


class CoverTheme(QObject):
    """Fait suivre au thème la pochette du morceau en cours (styles.set_cover_accent).

    La pochette arrive souvent après le titre, et l'on peut passer dix morceaux
    d'affilée : la couleur n'est cherchée qu'une fois la pochette posée. Sans
    pochette, les couleurs du morceau précédent restent quelques secondes, puis
    celles de l'utilisateur reviennent. Rien n'est écrit dans la config."""

    changed = Signal()            # couleur différente : palette à réappliquer

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._enabled = self._held = False
        self._cover = b""
        self._accent: str | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._ready)

    @property
    def accent(self) -> str | None:
        return self._accent

    def configure(self, enabled: bool, cover: bytes) -> None:
        """Option allumée ou éteinte : l'appelant réapplique la palette juste après."""
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._timer.stop()
        self._cover = cover
        self._set(cover_accent(cover) if enabled else None)

    def set_cover(self, cover: bytes) -> None:
        """Pochette du morceau en cours (b"" : aucune, ou plus rien ne joue)."""
        if cover == self._cover and not self._timer.isActive():
            return
        self._cover = cover
        self._plan()

    def hold(self, on: bool) -> None:
        """Mode léger : les couleurs ne changent plus tant qu'il dure (recolorer coûte)."""
        self._held = on
        if on:
            self._timer.stop()
        else:
            self._plan()

    def _plan(self) -> None:
        if self._enabled and not self._held:
            self._timer.start(COVER_DELAY_MS if self._cover else NO_COVER_DELAY_MS)

    def _ready(self) -> None:
        if self._set(cover_accent(self._cover)):
            self.changed.emit()

    def _set(self, accent: str | None) -> bool:
        different = accent != self._accent
        self._accent = accent
        styles.set_cover_accent(accent)
        return different
