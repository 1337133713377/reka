"""
Petites icônes dessinées (QPainter, au trait) de la vue Mixes : une par source
(micro, musique, appels…) et une par mix (casque, diffusion…), plus le maillon
du lien des curseurs.

Tout est tracé à la couleur demandée, dans le rectangle donné : les icônes
suivent le thème et le style d'interface comme le reste de la console.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

# Mots du nom d'une source → icône (le premier trouvé l'emporte)
CHANNEL_HINTS = (
    ("mic", ("micro", "mic", "voix", "voice", "chant")),
    ("music", ("musique", "music", "spotify", "deezer", "son ")),
    ("chat", ("appel", "discord", "chat", "call", "teams", "zoom", "skype")),
    ("game", ("jeu", "game", "steam")),
    ("globe", ("navig", "browser", "chrome", "firefox", "edge", "web")),
    ("screen", ("bureau", "desktop", "system", "systeme", "système", "pc", "windows")),
)
# Mots du nom d'un mix (knob de routing) → icône
MIX_HINTS = (
    ("headphones", ("monitor", "casque", "écoute", "ecoute", "headphone", "retour")),
    ("mic", ("mic",)),
    ("chat", ("discord", "chat", "voice", "vocal", "appel", "team", "zoom")),
    ("broadcast", ("obs", "stream", "live", "diffusion", "twitch", "youtube", "kick")),
    ("record", ("rec", "enreg")),
)
GLYPHS = ("headphones", "mic", "chat", "broadcast", "record", "speaker", "cable", "music",
          "screen", "game", "globe", "link")


def _match(text: str, hints) -> str | None:
    lowered = f"{text.lower()} "
    for glyph, words in hints:
        if any(word in lowered for word in words):
            return glyph
    return None


def channel_glyph(name: str, physical: bool) -> str:
    """Icône d'une source d'après son nom ; micro pour une entrée matérielle, haut-parleur
    pour une entrée virtuelle si le nom ne dit rien."""
    return _match(name, CHANNEL_HINTS) or ("mic" if physical else "speaker")


def mix_glyph(label: str, bus: str) -> str:
    """Icône d'un mix d'après son nom ; sinon haut-parleur (bus A) ou câble (bus B)."""
    return _match(label, MIX_HINTS) or ("speaker" if str(bus).upper().startswith("A") else "cable")


def draw(p: QPainter, glyph: str, rect: QRectF, color: QColor | str, width: float = 1.6) -> None:
    """Dessine l'icône `glyph` centrée dans `rect` (carré pris au plus petit côté)."""
    size = min(rect.width(), rect.height())
    box = QRectF(rect.center().x() - size / 2, rect.center().y() - size / 2, size, size)
    ink = QColor(color)
    p.save()
    p.setPen(QPen(ink, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    painter = _PAINTERS.get(glyph, _speaker)
    painter(p, box, ink)
    p.restore()


def _pt(box: QRectF, x: float, y: float) -> QPointF:
    """Point en coordonnées relatives (0 → 1) du carré de l'icône."""
    return QPointF(box.x() + x * box.width(), box.y() + y * box.height())


def _r(box: QRectF, x: float, y: float, w: float, h: float) -> QRectF:
    return QRectF(box.x() + x * box.width(), box.y() + y * box.height(),
                  w * box.width(), h * box.height())


def _headphones(p: QPainter, box: QRectF, ink: QColor) -> None:
    p.drawArc(_r(box, 0.14, 0.12, 0.72, 0.72), 0, 180 * 16)
    p.drawLine(_pt(box, 0.14, 0.48), _pt(box, 0.14, 0.62))
    p.drawLine(_pt(box, 0.86, 0.48), _pt(box, 0.86, 0.62))
    p.setBrush(ink)
    for x in (0.1, 0.68):
        p.drawRoundedRect(_r(box, x, 0.52, 0.22, 0.34), 0.06 * box.width(), 0.06 * box.width())


def _mic(p: QPainter, box: QRectF, ink: QColor) -> None:
    capsule = _r(box, 0.36, 0.08, 0.28, 0.5)
    p.drawRoundedRect(capsule, capsule.width() / 2, capsule.width() / 2)
    p.drawArc(_r(box, 0.22, 0.26, 0.56, 0.48), 180 * 16, 180 * 16)
    p.drawLine(_pt(box, 0.5, 0.74), _pt(box, 0.5, 0.88))
    p.drawLine(_pt(box, 0.34, 0.9), _pt(box, 0.66, 0.9))


def _chat(p: QPainter, box: QRectF, ink: QColor) -> None:
    path = QPainterPath()
    body = _r(box, 0.1, 0.14, 0.8, 0.56)
    radius = 0.16 * box.width()
    path.addRoundedRect(body, radius, radius)
    tail = QPainterPath()
    tail.moveTo(_pt(box, 0.28, 0.66))
    tail.lineTo(_pt(box, 0.22, 0.88))
    tail.lineTo(_pt(box, 0.46, 0.68))
    p.drawPath(path.united(tail))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(ink)
    for x in (0.32, 0.5, 0.68):
        p.drawEllipse(_pt(box, x, 0.42), 0.05 * box.width(), 0.05 * box.width())


def _broadcast(p: QPainter, box: QRectF, ink: QColor) -> None:
    c = _pt(box, 0.5, 0.5)
    for radius, span in ((0.2, 100), (0.38, 100)):
        rect = QRectF(c.x() - radius * box.width(), c.y() - radius * box.width(),
                      2 * radius * box.width(), 2 * radius * box.width())
        p.drawArc(rect, int((180 - span / 2) * 16), int(span * 16))     # à gauche
        p.drawArc(rect, int((-span / 2) * 16), int(span * 16))          # à droite
    p.setBrush(ink)
    p.drawEllipse(c, 0.08 * box.width(), 0.08 * box.width())


def _record(p: QPainter, box: QRectF, ink: QColor) -> None:
    c = _pt(box, 0.5, 0.5)
    p.drawEllipse(c, 0.38 * box.width(), 0.38 * box.width())
    p.setBrush(ink)
    p.drawEllipse(c, 0.18 * box.width(), 0.18 * box.width())


def _speaker(p: QPainter, box: QRectF, ink: QColor) -> None:
    path = QPainterPath()
    path.moveTo(_pt(box, 0.12, 0.38))
    path.lineTo(_pt(box, 0.3, 0.38))
    path.lineTo(_pt(box, 0.52, 0.18))
    path.lineTo(_pt(box, 0.52, 0.82))
    path.lineTo(_pt(box, 0.3, 0.62))
    path.lineTo(_pt(box, 0.12, 0.62))
    path.closeSubpath()
    p.drawPath(path)
    for radius in (0.16, 0.3):
        rect = QRectF(box.x() + (0.54 - radius) * box.width(), box.y() + (0.5 - radius) * box.height(),
                      2 * radius * box.width(), 2 * radius * box.height())
        p.drawArc(rect, -50 * 16, 100 * 16)


def _cable(p: QPainter, box: QRectF, ink: QColor) -> None:
    # Sortie virtuelle : un cadre ouvert et une flèche qui en sort
    p.drawLine(_pt(box, 0.56, 0.16), _pt(box, 0.16, 0.16))
    p.drawLine(_pt(box, 0.16, 0.16), _pt(box, 0.16, 0.84))
    p.drawLine(_pt(box, 0.16, 0.84), _pt(box, 0.56, 0.84))
    p.drawLine(_pt(box, 0.36, 0.5), _pt(box, 0.88, 0.5))
    p.drawLine(_pt(box, 0.72, 0.34), _pt(box, 0.88, 0.5))
    p.drawLine(_pt(box, 0.72, 0.66), _pt(box, 0.88, 0.5))


def _music(p: QPainter, box: QRectF, ink: QColor) -> None:
    p.drawLine(_pt(box, 0.38, 0.72), _pt(box, 0.38, 0.18))
    p.drawLine(_pt(box, 0.78, 0.62), _pt(box, 0.78, 0.1))
    p.setPen(QPen(ink, max(2.2, box.width() * 0.1), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(_pt(box, 0.38, 0.2), _pt(box, 0.78, 0.12))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(ink)
    for x, y in ((0.28, 0.76), (0.68, 0.66)):
        p.drawEllipse(_pt(box, x, y), 0.12 * box.width(), 0.09 * box.width())


def _screen(p: QPainter, box: QRectF, ink: QColor) -> None:
    radius = 0.06 * box.width()
    p.drawRoundedRect(_r(box, 0.1, 0.16, 0.8, 0.52), radius, radius)
    p.drawLine(_pt(box, 0.5, 0.68), _pt(box, 0.5, 0.82))
    p.drawLine(_pt(box, 0.32, 0.84), _pt(box, 0.68, 0.84))


def _game(p: QPainter, box: QRectF, ink: QColor) -> None:
    radius = 0.2 * box.width()
    p.drawRoundedRect(_r(box, 0.06, 0.28, 0.88, 0.46), radius, radius)
    p.drawLine(_pt(box, 0.24, 0.51), _pt(box, 0.4, 0.51))
    p.drawLine(_pt(box, 0.32, 0.43), _pt(box, 0.32, 0.59))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(ink)
    for x, y in ((0.66, 0.45), (0.76, 0.56)):
        p.drawEllipse(_pt(box, x, y), 0.05 * box.width(), 0.05 * box.width())


def _globe(p: QPainter, box: QRectF, ink: QColor) -> None:
    c = _pt(box, 0.5, 0.5)
    p.drawEllipse(c, 0.38 * box.width(), 0.38 * box.width())
    p.drawEllipse(c, 0.16 * box.width(), 0.38 * box.width())
    p.drawLine(_pt(box, 0.12, 0.5), _pt(box, 0.88, 0.5))


def _link(p: QPainter, box: QRectF, ink: QColor) -> None:
    # Deux maillons qui se chevauchent, en biais
    p.translate(box.center())
    p.rotate(-45)
    w, h = 0.5 * box.width(), 0.28 * box.width()
    for dx in (-0.16, 0.16):
        rect = QRectF(dx * box.width() - w / 2, -h / 2, w, h)
        p.drawRoundedRect(rect, h / 2, h / 2)


_PAINTERS = {"headphones": _headphones, "mic": _mic, "chat": _chat, "broadcast": _broadcast,
             "record": _record, "speaker": _speaker, "cable": _cable, "music": _music,
             "screen": _screen, "game": _game, "globe": _globe, "link": _link}
