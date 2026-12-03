"""
Annonce sur Discord chaque mise à jour de REKA publiée par le workflow Build Windows.

Lancé par le job « annonce-discord » juste après la publication d'un build dans
la release « build-latest » (celle que tous les exe consultent pour se mettre à
jour) ou d'une release numérotée (tag « v… »).

Ce que fait le message :
- titre : version et numéro de build (ou « REKA v0.9.0 est sortie » pour un tag) ;
- description : ce que change la mise à jour, écrit pour les utilisateurs.
  * Release numérotée : la section correspondante de NOUVEAUTES.md.
  * Sinon, les entrées ajoutées à NOUVEAUTES.md depuis le build annoncé
    précédemment (gratuit, déjà rédigé pour les utilisateurs).
  * Si NOUVEAUTES.md n'a pas bougé : les commits qui touchent l'appli. Avec le
    secret ANTHROPIC_API_KEY (optionnel, payant), Claude les résume ; sinon le
    message reprend les titres et les puces des commits.
  * Aucun commit ne touche l'appli (workflow, docs…) : pas d'annonce ;
- capture de la console prise par l'auto-test du build, lien de téléchargement.

Variables d'environnement :
  DISCORD_WEBHOOK_URL   secret du dépôt ; absent : rien n'est envoyé
  ANTHROPIC_API_KEY     secret du dépôt, optionnel : résumé écrit par Claude
  PREVIOUS_COMMIT       commit du build annoncé précédemment (optionnel)
  ARTEFACT_DIR          dossier de l'artefact REKA (dist/version.json, selftest/console.png)
  GITHUB_*              fournies par GitHub Actions

Essai local, sans rien envoyer :
  python .github/scripts/annonce_discord.py --dry-run
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = "reaper_mixer/"          # un commit qui ne touche rien ici ne change pas l'exe
MAX_COMMITS = 40
MAX_DESCRIPTION = 3800             # Discord : 4096 caractères par description d'embed
COLOR_BUILD = 0x22C55E             # vert REKA
COLOR_RELEASE = 0xEF4444           # rouge REKA
MODEL = "claude-opus-5-5"
TRAILERS = re.compile(r"^(co-authored-by|claude-session|signed-off-by|reviewed-by)\s*:", re.I)
NOISE = re.compile(r"^(update|create|delete) readme(\.md)?$|^merge (pull request|branch)", re.I)


# --------------------------------------------------------------------------- git

def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, encoding="utf-8").strip()


def commit_exists(sha: str) -> bool:
    return bool(sha) and subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"],
                                        cwd=ROOT, capture_output=True).returncode == 0


def commits_since(previous: str, head: str) -> list[dict]:
    """Commits de head absents de previous (le dernier seul si previous est inconnu)."""
    rev = [f"{previous}..{head}"] if commit_exists(previous) and previous != head else ["-1", head]
    raw = git("log", "--no-merges", f"--max-count={MAX_COMMITS}",
              "--format=%H%x1f%s%x1f%b%x1e", *rev)
    commits = []
    for entry in filter(None, (e.strip() for e in raw.split("\x1e"))):
        sha, subject, body = (entry.split("\x1f") + ["", ""])[:3]
        files = git("diff-tree", "--no-commit-id", "--name-only", "-r", sha).splitlines()
        body = "\n".join(line for line in body.strip().splitlines() if not TRAILERS.match(line))
        commits.append({"sha": sha, "subject": subject.strip(), "body": body.strip(),
                        "app": any(f.startswith(APP_DIR) for f in files)})
    commits.reverse()                                   # du plus ancien au plus récent
    useful = [c for c in commits if c["app"] and not NOISE.match(c["subject"])]
    return useful or [c for c in commits if c["app"]]


# --------------------------------------------------------------------- contenu

def release_notes(version: str) -> str:
    """Section « ## <version> » de NOUVEAUTES.md (sans le « v »), sinon « Prochaine version »."""
    path = ROOT / "reaper_mixer" / "NOUVEAUTES.md"
    if not path.exists():
        return ""
    sections = re.split(r"^## +", path.read_text(encoding="utf-8"), flags=re.M)[1:]
    by_title = {s.split("\n", 1)[0].strip().lower(): s.split("\n", 1)[1].strip()
                for s in sections if "\n" in s}
    return by_title.get(version.lstrip("v").lower()) or by_title.get("prochaine version", "")


NOTES_PATH = "reaper_mixer/NOUVEAUTES.md"


def note_entries(text: str) -> list[str]:
    """Entrées « - … » de NOUVEAUTES.md, chacune sur une ligne (suites recollées)."""
    entries: list[str] = []
    for raw in text.splitlines():
        if raw.startswith("- "):
            entries.append(raw[2:].strip())
        elif entries and raw[:1].isspace() and raw.strip():
            entries[-1] += " " + raw.strip()
        else:
            entries.append("") if entries and entries[-1] else None
    return [e for e in entries if e]


def new_notes(previous: str, head: str) -> str:
    """Entrées de NOUVEAUTES.md ajoutées ou modifiées depuis le build précédent."""
    if not commit_exists(previous) or previous == head:
        return ""
    try:
        before = git("show", f"{previous}:{NOTES_PATH}")
    except subprocess.CalledProcessError:
        before = ""
    try:
        after = git("show", f"{head}:{NOTES_PATH}")
    except subprocess.CalledProcessError:
        return ""
    old = set(note_entries(before))
    return "\n".join(f"• {e}" for e in note_entries(after) if e not in old)


def commits_as_text(commits: list[dict]) -> str:
    """Repli sans IA : titre de chaque commit en gras, et ses puces éventuelles."""
    lines = []
    for c in commits:
        lines.append(f"• **{c['subject']}**")
        bullets: list[str] = []
        for raw in c["body"].splitlines():
            line = raw.strip()
            if line.startswith(("- ", "* ")):
                bullets.append(line[2:].strip())
            elif line and bullets and raw[:1].isspace():   # suite d'une puce sur plusieurs lignes
                bullets[-1] += " " + line
            elif not line and bullets:
                bullets.append("")                          # fin de liste
        lines += [f"  ◦ {b}" for b in [b for b in bullets if b][:4]]
    return "\n".join(lines)


def summarize_with_claude(commits: list[dict]) -> str | None:
    """Résumé en français pour les utilisateurs ; None si indisponible ou refusé."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        print("Module anthropic absent : résumé à partir des commits")
        return None

    changes = "\n\n".join(f"### {c['subject']}\n{c['body']}".strip() for c in commits)
    system = (
        "Tu écris les annonces de mises à jour de REKA, une console de mixage pour Windows "
        "(Voicemeeter + plugins VST dans une seule fenêtre), postées sur le serveur Discord "
        "de ses utilisateurs (streamers, joueurs, musiciens). On te donne les messages de "
        "commit d'une mise à jour. Écris en français, en tutoyant, ce qu'elle apporte "
        "concrètement à l'utilisateur.\n"
        "Règles :\n"
        "- une liste à puces « • », une puce par changement visible, le nom de la fonction "
        "en **gras** puis une phrase courte qui dit ce que ça fait et où le trouver ;\n"
        "- regroupe les changements liés, garde l'ordre d'importance ;\n"
        "- ignore ce qui ne change rien pour l'utilisateur (tests, CI, refactorisation, "
        "documentation) ; si rien n'est visible, écris une seule puce « Corrections et "
        "améliorations internes » ;\n"
        "- si un commit annule un commit précédent de la liste, ne parle d'aucun des deux ;\n"
        "- n'invente rien, pas d'introduction ni de conclusion, pas d'emoji, 1200 caractères "
        "au plus. Réponds uniquement avec la liste."
    )
    try:
        client = anthropic.Anthropic()
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system=system,
            messages=[{"role": "user", "content": f"Commits de la mise à jour :\n\n{changes}"}],
        )
    except Exception as exc:                            # réseau, clé, quota… : repli
        print(f"Résumé par Claude indisponible ({type(exc).__name__}: {exc})")
        return None
    if response.stop_reason == "refusal":
        print("Résumé refusé par Claude : repli sur les commits")
        return None
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return text or None


def truncate(text: str, limit: int = MAX_DESCRIPTION) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit("\n", 1)[0]
    return cut + "\n…"


# --------------------------------------------------------------------- Discord

def build_message(info: dict, description: str, has_image: bool) -> dict:
    repo = os.environ.get("GITHUB_REPOSITORY") or info.get("repo", "")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    is_release = os.environ.get("GITHUB_REF_TYPE") == "tag"
    tag = os.environ.get("GITHUB_REF_NAME", "")
    sha = os.environ.get("GITHUB_SHA") or info.get("commit", "")

    if is_release:
        title = f"🎉 REKA {tag} est sortie"
        page = f"{server}/{repo}/releases/tag/{tag}"
        download = f"{server}/{repo}/releases/download/{tag}/REKA.exe"
    else:
        title = f"🔄 Mise à jour de REKA · {info.get('version', '?')} (build {info.get('build', '?')})"
        page = f"{server}/{repo}/releases/tag/build-latest"
        download = info.get("url") or f"{server}/{repo}/releases/download/build-latest/REKA.exe"

    size = info.get("size")
    fields = [
        {"name": "Version", "value": f"{info.get('version', '?')} · build {info.get('build', '?')}",
         "inline": True},
        {"name": "Télécharger", "value": f"[REKA.exe]({download})"
                                         + (f" · {size / 1e6:.0f} Mo" if size else ""),
         "inline": True},
        {"name": "Déjà installée ?", "value": "REKA se met à jour toute seule "
                                              "(pill « Mise à jour » du Master).",
         "inline": False},
    ]
    embed = {
        "title": title[:256],
        "url": page,
        "description": truncate(description),
        "color": COLOR_RELEASE if is_release else COLOR_BUILD,
        "fields": fields,
        "footer": {"text": f"commit {sha[:7]}" if sha else "REKA"},
    }
    if info.get("published"):
        embed["timestamp"] = info["published"]
    if has_image:
        embed["image"] = {"url": "attachment://console.png"}
    return {"embeds": [embed], "allowed_mentions": {"parse": []}}


def multipart(payload: dict, image: Path | None) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = [(f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
              "Content-Type: application/json\r\n\r\n").encode()
             + json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\r\n"]
    if image:
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; '
                      'filename="console.png"\r\nContent-Type: image/png\r\n\r\n').encode()
                     + image.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def send(webhook: str, payload: dict, image: Path | None) -> None:
    body, content_type = multipart(payload, image)
    for attempt in range(4):
        request = urllib.request.Request(
            webhook + ("&" if "?" in webhook else "?") + "wait=true", data=body, method="POST",
            headers={"Content-Type": content_type, "User-Agent": "REKA-annonces (GitHub Actions, 1.0)"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                print(f"Annonce envoyée (HTTP {response.status})")
                return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            if exc.code == 429 or exc.code >= 500:
                try:
                    wait = float(json.loads(detail).get("retry_after", 2))
                except ValueError:
                    wait = 2.0
                print(f"Discord HTTP {exc.code}, nouvel essai dans {wait:.1f} s")
                time.sleep(min(wait, 30) + attempt)
                continue
            sys.exit(f"Discord a refusé l'annonce (HTTP {exc.code}) : {detail}")
        except urllib.error.URLError as exc:
            print(f"Réseau : {exc.reason}, nouvel essai")
            time.sleep(2 + 2 * attempt)
    sys.exit("Annonce non envoyée après 4 essais")


# ------------------------------------------------------------------------ main

def main() -> None:
    dry_run = "--dry-run" in sys.argv
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook and not dry_run:
        print("Secret DISCORD_WEBHOOK_URL absent : pas d'annonce")
        return

    artefact = Path(os.environ.get("ARTEFACT_DIR", "artefact"))
    version_file = artefact / "dist" / "version.json"
    info = json.loads(version_file.read_text(encoding="utf-8")) if version_file.exists() else {}
    image = artefact / "selftest" / "console.png"
    image = image if image.exists() else None

    head = os.environ.get("GITHUB_SHA") or info.get("commit") or git("rev-parse", "HEAD")
    previous = os.environ.get("PREVIOUS_COMMIT", "").strip()

    description = ""
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        description = release_notes(os.environ.get("GITHUB_REF_NAME", ""))
    if not description:
        description = new_notes(previous, head)
        if description:
            print("Description : entrées ajoutées à NOUVEAUTES.md")
    if not description:
        commits = commits_since(previous, head)
        if not commits:          # build identique pour l'utilisateur (workflow, docs…)
            print("Aucun changement de l'appli depuis le build précédent : pas d'annonce")
            return
        print(f"{len(commits)} commit(s) depuis {previous[:7] or '(inconnu)'} :",
              *(f"  {c['sha'][:7]} {c['subject']}" for c in commits), sep="\n")
        description = summarize_with_claude(commits) or commits_as_text(commits)

    payload = build_message(info, description, image is not None)
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    send(webhook, payload, image)


if __name__ == "__main__":
    main()
