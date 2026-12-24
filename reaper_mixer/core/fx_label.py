"""
Surnom et couleur d'un plugin : « Pro-Q 4 » devient « Ma voix claire », en bleu.

Ils appartiennent à un plugin précis de la chaîne, pas à tous les plugins du
même nom : deux Pro-Q peuvent avoir chacun le leur. C'est le moteur d'effets qui
les garde, à côté des réglages du plugin, pour qu'ils le suivent quand il est
déplacé, copié, enregistré dans un .rekafx ou exporté dans un .reka :

- REAPER        : dans le projet (.rpp), rangés sous l'identifiant du plugin ;
- REKA (intégré): dans sa chaîne (chains.json) ;
- Equalizer APO : dans la config de REKA (apo.strips).

Le vrai nom du plugin n'est jamais modifié. Un surnom ou une couleur peut venir
d'un fichier partagé : clean_alias() et clean_color() ne laissent rien passer
d'autre qu'une courte ligne de texte et un « #rrggbb ».
"""

from __future__ import annotations

import re
from typing import Any

MAX_ALIAS = 40
_COLOR = re.compile(r"#[0-9a-f]{6}")
# Qt prend « <img src=…> » pour du HTML dans une info-bulle ou un message : un surnom
# venu d'un fichier partagé ne doit pouvoir faire ouvrir aucune image, locale ou en réseau.
_NO_HTML = str.maketrans("<>", "‹›")


def clean_alias(value: Any) -> str:
    """Surnom sur une ligne, sans caractère de contrôle ni balise ; "" : le plugin garde son nom."""
    if not isinstance(value, str):
        return ""
    text = "".join(c if c.isprintable() else " " for c in value[:MAX_ALIAS * 8])
    return " ".join(text.translate(_NO_HTML).split())[:MAX_ALIAS].strip()


def clean_color(value: Any) -> str:
    """« #rrggbb » en minuscules ; "" : la couleur habituelle des plugins."""
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if _COLOR.fullmatch(text) else ""


def label_fields(alias: Any, color: Any) -> dict[str, str]:
    """Champs à écrire dans un fichier ou un message : rien pour un plugin sans surnom ni couleur."""
    fields = {"alias": clean_alias(alias), "color": clean_color(color)}
    return {key: value for key, value in fields.items() if value}


# --------------------------------------------------------------------------- #
# Dans un projet REAPER
# --------------------------------------------------------------------------- #
# Un seul mot, sans rien à échapper dans un .rpp : « rrggbb_surnom », le surnom
# en UTF-8 écrit en hexadécimal. Le pont Lua le range tel quel.
RPP_SECTION = "REKA_FX"            # données du projet : identifiant du plugin → étiquette


def pack_label(alias: Any, color: Any) -> str:
    """Étiquette d'un plugin dans un projet REAPER ; "" s'il n'a ni surnom ni couleur."""
    alias, color = clean_alias(alias), clean_color(color)
    return f"{color[1:]}_{alias.encode('utf-8').hex()}" if alias or color else ""


def unpack_label(value: Any) -> tuple[str, str]:
    """(surnom, couleur) d'une étiquette ; ("", "") si elle est illisible."""
    color, sep, alias = str(value or "").partition("_")
    try:
        text = bytes.fromhex(alias).decode("utf-8") if sep else ""
    except ValueError:                 # hexadécimal ou UTF-8 abîmé
        text = ""
    return clean_alias(text), clean_color(f"#{color}")
