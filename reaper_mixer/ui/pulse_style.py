"""
Apparence de l'écran Pulse : exactement celle de la console REKA.

Les couleurs viennent du thème REKA appliqué (`ui.styles` : thème prédéfini ou couleur, palette du style
d'interface) et sont relues à chaque appel de `stylesheet()` : changer de thème dans ⚙ → Apparence recolore
aussi l'écran Pulse. Les couleurs choisies par élément (⚙ → Couleurs : knobs d'envoi, fader, VU-mètres,
Muet, nom et fond du canal…) s'appliquent aux mêmes éléments ici, canal par canal (`strip_sheet`,
`send_color`).

La feuille de style de l'application (`styles.build_stylesheet`) habille déjà boutons, champs, cases,
curseurs, menus et bulles : celle-ci n'ajoute que ce qui est propre à Pulse (cartes, lignes d'entrée,
onglets, envois…), avec les mêmes couleurs, la même police et les mêmes arrondis que la console.
Elle est posée sur chaque conteneur de l'écran (en-tête, pages), jamais sur la fenêtre entière.

Les cartes ont l'opacité des panneaux de REKA (`stylesheet(opacity)`) : avec une image d'arrière-plan, on
la voit à travers.
"""

from __future__ import annotations

from PySide6.QtGui import QFont

from ui import styles

# --- palette (relue dans le thème REKA par `sync`) ---------------------------------------------
BG = SURFACE = SECTION = BUTTON = HOVER = TRACK = ""
LINE = LINE_SOFT = LINE_HI = TEXT = DIM = DISABLED = ""
ACCENT = ACCENT_HI = ACCENT_DIM = ON_ACCENT = OK = WARN = DANGER = DANGER_HI = ""


def sync() -> None:
    """Relit les couleurs du thème REKA en cours (après `styles.set_theme`)."""
    global BG, SURFACE, SECTION, BUTTON, HOVER, TRACK, LINE, LINE_SOFT, LINE_HI, TEXT, DIM, DISABLED
    global ACCENT, ACCENT_HI, ACCENT_DIM, ON_ACCENT, OK, WARN, DANGER, DANGER_HI
    BG, SURFACE, SECTION = styles.BG_WINDOW, styles.BG_COLUMN, styles.BG_SECTION
    BUTTON, HOVER, TRACK = styles.BUTTON_BG, styles.BUTTON_HOVER, styles.BG_DEEP
    LINE, LINE_SOFT, LINE_HI = styles.BORDER_COLUMN, styles.BORDER_SECTION, styles.GREEN_DIM
    TEXT, DIM, DISABLED = styles.TEXT_PRIMARY, styles.TEXT_SECONDARY, styles.TEXT_MUTED
    ACCENT, ACCENT_HI, ACCENT_DIM = styles.GREEN_NEON, styles.GREEN_BRIGHT, styles.GREEN_DIM
    ON_ACCENT = styles.ink_on(ACCENT)
    OK, WARN = styles.VU_GREEN, styles.SOLO_ON
    DANGER, DANGER_HI = styles.MUTE_ON, styles.MUTE_ON_HOVER


sync()


# --- couleurs par élément (⚙ → Couleurs) -------------------------------------------------------
def send_color(output: int, strip: int | None = None) -> str:
    """Couleur de l'envoi n° `output` (Monitor, Mic Out…) : celle de son knob dans la console, pour ce
    canal s'il en a une, sinon pour toute la console, sinon l'accent du thème."""
    return styles.accent(f"send{output}", strip)


def strip_sheet(strip: int, master: bool = False, opacity: float = 1.0) -> str:
    """Feuille de style d'une ligne d'entrée : les couleurs choisies pour ce canal (Muet, nom, fond). Le
    fader, les VU-mètres et les pills d'effets sont ceux de la console : ils lisent leur couleur eux-mêmes."""
    scope = styles.MASTER_SCOPE if master else strip
    parts: list[str] = []
    name = styles.element_color("name", scope)
    if name:
        parts.append(f'QLabel[kind="title"] {{ color: {name}; }}')
    mute = styles.element_color("mute", scope)
    if mute:
        parts.append(styles.mute_style(mute))
    panel = styles.element_color("panel", scope)
    if panel:
        alpha = max(0.0, min(1.0, float(opacity))) * styles.INTERFACE.panel_alpha
        parts.append(f'QFrame[kind="row"] {{ background: {rgba(panel, alpha)}; }}')
    return "\n".join(parts)


def checked_sheet(color: str) -> str:
    """Bouton à bascule allumé dans une couleur donnée (envoi vers une sortie)."""
    hover = styles.mix(color, "#ffffff", styles.HOVER_TOWARD_WHITE)
    return (f"QPushButton:checked {{ background: {color}; border-color: {color}; color: {styles.ink_on(color)}; }}"
            f"QPushButton:checked:hover {{ background: {hover}; border-color: {hover}; }}"
            f"QPushButton:!checked {{ border-color: {styles.mix(color, SECTION, 0.55)}; }}")


# --- polices -----------------------------------------------------------------------------------
MONO_FAMILIES = ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Liberation Mono", "Courier New")
MONO_CSS = ", ".join(f'"{family}"' for family in MONO_FAMILIES) + ", monospace"


def ui_font(pixel_size: int = 12, bold: bool = False, italic: bool = False) -> QFont:
    """La police de REKA (Inter, ou celle choisie dans ⚙ → Apparence)."""
    font = styles.font(pixel_size, QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    font.setItalic(italic)
    return font


def rgba(color: str, alpha: float) -> str:
    """« #101a2e » + 0,8 → « rgba(16, 26, 46, 204) » : la forme que comprennent les feuilles de style Qt."""
    color = color.lstrip("#")
    red, green, blue = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({red}, {green}, {blue}, {round(max(0.0, min(1.0, alpha)) * 255)})"


def _r(radius: float) -> str:
    """Arrondi de REKA dans le style d'interface en cours."""
    return f"{styles.rad(radius):g}px"


def stylesheet(opacity: float = 1.0) -> str:
    """Les règles propres à l'écran Pulse, aux couleurs du thème REKA en cours. `opacity` (0,4 … 1) est
    celle des panneaux, comme pour les colonnes de la console."""
    sync()
    alpha = max(0.0, min(1.0, float(opacity))) * styles.INTERFACE.panel_alpha
    card, section = rgba(SURFACE, alpha), rgba(SECTION, alpha)
    return f"""
QLabel {{ background: transparent; border: none; }}
QLabel[dim="true"] {{ color: {DIM}; }}
QLabel[kind="title"] {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
QLabel[kind="title"][virtual="true"] {{ color: {DIM}; font-style: italic; }}
QLabel[kind="h1"] {{ color: {TEXT}; font-size: 18px; font-weight: 600; }}
QLabel[kind="heading"] {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
QLabel[kind="caption"] {{ color: {DIM}; font-size: 11px; font-weight: 600; }}
QLabel[kind="brand"] {{ color: {TEXT}; font-size: 20px; font-weight: 600; }}
QLabel[kind="tagline"] {{ color: {DIM}; font-size: 11px; }}
QLabel[kind="num"] {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
QLabel[kind="num"][dim="true"] {{ color: {DISABLED}; }}
QLabel[kind="kbd"] {{
    color: {TEXT}; background: {TRACK}; border: 1px solid {LINE}; border-radius: {_r(5)};
    padding: 2px 7px; font-family: {MONO_CSS}; font-size: 11px; font-weight: 600;
}}
QLabel[kind="stats"] {{ color: {DIM}; font-size: 11px; }}
QLabel[kind="value"] {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
QLabel[kind="preview"] {{
    background: {TRACK}; border: 1px solid {LINE}; border-radius: {_r(10)}; color: {DIM};
}}

/* ---- cartes : les colonnes et blocs de la console ---------------------------------------- */
QFrame[kind="col"], QFrame[kind="box"], QFrame[kind="chan"] {{
    background: {card}; border: 1px solid {LINE}; border-radius: {_r(14)};
}}
QFrame[kind="row"] {{ background: {section}; border: 1px solid {LINE_SOFT}; border-radius: {_r(10)}; }}
QFrame[kind="row"]:hover {{ border-color: {LINE_HI}; }}
QFrame[kind="row"][selected="true"] {{ border: 1px solid {ACCENT}; }}
QFrame[kind="seg"] {{ background: {section}; border: 1px solid {LINE_SOFT}; border-radius: {_r(10)}; }}
QFrame[kind="pill"] {{ background: {section}; border: 1px solid {LINE}; border-radius: {_r(15)}; }}
QFrame[kind="dock"] {{ background: {card}; border: none; border-top: 1px solid {LINE}; }}
QFrame[kind="rule"] {{ background: {LINE}; border: none; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}

/* ---- onglets et catégories ---------------------------------------------------------------- */
QPushButton[kind="tab"], QPushButton[kind="nav"] {{
    background: transparent; border: 1px solid transparent; border-radius: {_r(7)};
    padding: 7px 16px; color: {DIM}; font-size: 12px; font-weight: 600;
}}
QPushButton[kind="nav"] {{ padding: 8px 12px; text-align: left; }}
QPushButton[kind="tab"]:hover, QPushButton[kind="nav"]:hover {{ color: {TEXT}; background: {BUTTON}; }}
QPushButton[kind="tab"]:checked, QPushButton[kind="nav"]:checked {{
    background: {ACCENT}; color: {ON_ACCENT}; border-color: {ACCENT};
}}
QPushButton[kind="nav"][dim="true"] {{ color: {DISABLED}; }}

/* ---- envois vers les sorties (couleur de chaque envoi posée sur le bouton) --------------- */
QPushButton[kind="send"] {{
    min-height: 24px; max-height: 24px; padding: 0 12px; border-radius: {_r(7)}; font-size: 11px;
}}
QPushButton[kind="send"][bus="B"] {{ border-style: dashed; }}
QPushButton[kind="send"]:checked {{ background: {ACCENT}; color: {ON_ACCENT}; border-color: {ACCENT}; }}

/* ---- Muet / Solo des lignes d'entrée (couleurs de la console : #muteButton, #soloButton) -- */
QPushButton#muteButton, QPushButton#soloButton {{
    min-height: 24px; max-height: 24px; padding: 0 10px; font-size: 11px;
}}

/* ---- bouton Presets quand la console est dans l'état d'un preset ------------------------- */
QPushButton[current="true"] {{ border-color: {ACCENT}; color: {ACCENT}; }}

/* ---- « Tout couper » -------------------------------------------------------------------- */
QPushButton[kind="danger"] {{ border-color: {DANGER}; }}
QPushButton[kind="danger"]:hover {{ background: {DANGER}; border-color: {DANGER_HI}; color: #ffffff; }}
QPushButton[kind="danger"][active="true"] {{ background: {DANGER}; border-color: {DANGER_HI}; color: #ffffff; }}

/* ---- liens, effets, ajout --------------------------------------------------------------- */
QPushButton[kind="ghost"] {{
    background: transparent; border: none; color: {DIM}; font-size: 11px; padding: 4px 8px;
}}
QPushButton[kind="ghost"]:hover {{ color: {ACCENT}; background: transparent; }}
QPushButton[kind="link"] {{
    background: transparent; border: none; text-align: left; font-weight: 600; padding: 2px 0; color: {TEXT};
}}
QPushButton[kind="link"]:hover {{ color: {ACCENT}; background: transparent; }}
QPushButton[kind="link"]:disabled {{ background: transparent; color: {DIM}; }}
QPushButton[kind="fxrow"] {{
    background: {styles.PILL_BG}; border: 1px solid {styles.PILL_BORDER}; border-radius: {_r(6)};
    text-align: left; padding: 5px 9px; font-weight: 500;
}}
QPushButton[kind="fxrow"]:hover {{ border-color: {ACCENT}; background: {HOVER}; }}
QPushButton[kind="fxrow"][off="true"] {{ color: {DISABLED}; }}
QPushButton[kind="add"] {{
    background: transparent; border: 1px dashed {LINE}; color: {DIM}; padding: 5px 9px; font-weight: 500;
}}
QPushButton[kind="add"]:hover {{ color: {ACCENT}; border-color: {ACCENT}; background: transparent; }}

/* ---- journal ---------------------------------------------------------------------------- */
QPlainTextEdit {{
    background: {section}; color: {DIM}; border: 1px solid {LINE_SOFT}; border-radius: {_r(10)};
    padding: 6px 8px; font-family: {MONO_CSS}; font-size: 11px;
    selection-background-color: {ACCENT_DIM};
}}
"""
