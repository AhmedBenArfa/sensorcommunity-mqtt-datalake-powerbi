"""Convertit la documentation Markdown du projet en PDF.

Chaque fichier de `docs/etapes/` et de `docs/` devient un PDF dans `docs/pdf/`,
et l'ensemble est réuni dans `docs/pdf/dossier_projet.pdf`.

Aucune dépendance supplémentaire : la conversion Markdown -> HTML est faite ici
(sous-ensemble utilisé dans nos documents : titres, paragraphes, listes,
tableaux, blocs de code, citations, gras, italique, code, liens), puis le
navigateur Edge ou Chrome déjà installé imprime le HTML en PDF.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\outils\\docs_vers_pdf.py
"""

import argparse
import html
import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUTHOR = "Ahmed Ben Arfa"
DOCS_DIR = PROJECT_ROOT / "docs"
PDF_DIR = DOCS_DIR / "pdf"

# Ordre des documents dans le dossier complet : les étapes d'abord, puis les références
REFERENCE_DOCS = [
    "guide_terminaux.md",
    "guide_laptop.md",
    "scenario_demonstration.md",
    "dictionnaire_donnees.md",
    "conventions_calcul.md",
    "mesures_dax.md",
    "journal.md",
    "contributions.md",
]

# Emplacements habituels des navigateurs sous Windows (surchargeables par --browser)
BROWSER_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
]

CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10.5pt; line-height: 1.45;
       color: #1d2733; }
h1 { font-size: 20pt; color: #0b3d62; border-bottom: 3px solid #0b3d62; padding-bottom: 4px;
     margin-top: 0; }
h2 { font-size: 14pt; color: #0b3d62; margin-top: 22px; border-bottom: 1px solid #c9d6e3;
     padding-bottom: 2px; }
h3 { font-size: 12pt; color: #134e7a; margin-top: 16px; }
h4 { font-size: 11pt; color: #134e7a; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 9.5pt;
        page-break-inside: auto; }
tr { page-break-inside: avoid; }
th { background: #0b3d62; color: white; text-align: left; padding: 4px 6px; }
td { border-bottom: 1px solid #d5dde6; padding: 3px 6px; vertical-align: top; }
tr:nth-child(even) td { background: #f3f6f9; }
code { font-family: Consolas, 'Courier New', monospace; font-size: 9pt; background: #eef2f6;
       padding: 0 3px; border-radius: 3px; }
th code { background: rgba(255, 255, 255, 0.18); color: white; }
pre { background: #1e2a36; color: #e8eef4; padding: 8px 10px; border-radius: 4px;
      white-space: pre-wrap; word-break: break-all; font-size: 8.8pt; }
pre code { background: none; color: inherit; padding: 0; }
blockquote { border-left: 4px solid #e0a100; background: #fff8e6; margin: 10px 0;
             padding: 6px 12px; }
hr { border: none; border-top: 1px solid #c9d6e3; margin: 16px 0; }
a { color: #134e7a; }
.saut { page-break-before: always; }
.auteur { margin: -6px 0 14px; font-size: 11pt; font-weight: 600; color: #134e7a; }
"""


def render_inline(text):
    """Transforme la mise en forme d'une ligne (gras, italique, code, liens) en HTML.

    Entrée : texte Markdown d'une ligne.
    Sortie : fragment HTML échappé.
    """
    codes = []

    def keep_code(match):
        codes.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    # Le code est mis de côté pour que son contenu ne soit pas interprété
    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"&lt;(https?://[^&]+)&gt;", r'<a href="\1">\1</a>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def split_row(line):
    """Découpe une ligne de tableau Markdown en cellules."""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def markdown_to_html(markdown):
    """Convertit un document Markdown (sous-ensemble du projet) en HTML.

    Entrée : texte Markdown complet.
    Sortie : corps HTML.
    """
    lines = markdown.splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            out.append(f"<pre><code>{html.escape(chr(10).join(block))}</code></pre>")
            i += 1
            continue
        if not stripped:
            i += 1
            continue
        if stripped == "<!-- saut de page -->":
            out.append('<div class="saut"></div>')
            i += 1
            continue
        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{render_inline(heading.group(2))}</h{level}>")
            i += 1
            continue
        if re.match(r"^-{3,}$", stripped):
            out.append("<hr>")
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(
            r"^\|?\s*:?-{3,}", lines[i + 1].strip()
        ):
            header = split_row(stripped)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            head_html = "".join(f"<th>{render_inline(c)}</th>" for c in header)
            body_html = "".join(
                "<tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in row) + "</tr>"
                for row in rows
            )
            out.append(f"<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>")
            continue
        if stripped.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(f"<blockquote>{markdown_to_html(chr(10).join(quote))}</blockquote>")
            continue
        list_match = re.match(r"^(\s*)([-*]|\d+\.)\s+", line)
        if list_match:
            ordered = list_match.group(2)[0].isdigit()
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines):
                current = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", lines[i])
                if current and len(current.group(1)) <= len(list_match.group(1)) + 1:
                    items.append([current.group(3)])
                elif lines[i].strip() and lines[i].startswith("  ") and items:
                    items[-1].append(lines[i].strip())
                else:
                    break
                i += 1
            body = "".join(f"<li>{render_inline(' '.join(parts))}</li>" for parts in items)
            out.append(f"<{tag}>{body}</{tag}>")
            continue
        paragraph = [stripped]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
            r"^(#{1,4}\s|```|\||>|[-*]\s|\d+\.\s|-{3,}$)", lines[i].strip()
        ):
            paragraph.append(lines[i].strip())
            i += 1
        out.append(f"<p>{render_inline(' '.join(paragraph))}</p>")
    return "\n".join(out)


def add_author(body, author):
    """Place le nom de l'auteur juste sous le titre principal du document.

    Entrée : corps HTML, nom de l'auteur.
    Sortie : corps HTML avec une ligne d'auteur après le premier titre <h1>
    (ou en tête du document s'il n'a pas de titre).
    """
    line = f'<p class="auteur">{html.escape(author)}</p>'
    if "</h1>" in body:
        return body.replace("</h1>", "</h1>" + line, 1)
    return line + body


def html_page(title, body):
    """Assemble une page HTML complète avec la feuille de style."""
    return (
        '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
        f"<body>{body}</body></html>"
    )


def find_browser(explicit):
    """Renvoie le chemin d'un navigateur capable d'imprimer en PDF.

    Entrée : chemin donné par l'utilisateur (ou None).
    Sortie : Path du navigateur ; erreur explicite si aucun n'est trouvé.
    """
    candidates = [Path(explicit)] if explicit else BROWSER_CANDIDATES
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Aucun navigateur trouvé : préciser son chemin avec --browser.")


def print_pdf(browser, html_text, pdf_path):
    """Imprime une page HTML en PDF avec le navigateur en mode sans fenêtre.

    Entrée : navigateur, contenu HTML, chemin du PDF à écrire.
    Sortie : aucune ; erreur si le PDF n'a pas été produit.
    """
    with tempfile.TemporaryDirectory() as tmp:
        html_path = Path(tmp) / "page.html"
        html_path.write_text(html_text, encoding="utf-8")
        command = [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--user-data-dir={Path(tmp) / 'profil'}",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        if pdf_path.exists():
            pdf_path.unlink()
        subprocess.run(command, check=True, capture_output=True, timeout=120)
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        raise RuntimeError(f"PDF non produit : {pdf_path}")


def collect_documents():
    """Liste les documents à convertir, dans l'ordre du dossier complet.

    Sortie : liste de chemins Markdown (étapes triées par numéro, puis références).
    """
    steps = sorted((DOCS_DIR / "etapes").glob("*.md"))
    references = [DOCS_DIR / name for name in REFERENCE_DOCS if (DOCS_DIR / name).is_file()]
    return steps + references


def main():
    """Point d'entrée : un PDF par document, puis le dossier complet."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--browser", help="Chemin de msedge.exe ou chrome.exe")
    parser.add_argument("--force", action="store_true", help="Régénérer tous les PDF, même à jour")
    parser.add_argument("--fichier", help="Convertir seulement ce fichier Markdown (document ponctuel)")
    parser.add_argument("--auteur", default=DEFAULT_AUTHOR, help="Nom affiché sous le titre de chaque document")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    browser = find_browser(args.browser)
    PDF_DIR.mkdir(parents=True, exist_ok=True)

    if args.fichier:
        # Document ponctuel (ex. récapitulatif daté) : converti seul, hors dossier complet
        document = Path(args.fichier).resolve()
        target = PDF_DIR / f"{document.stem}.pdf"
        body = add_author(markdown_to_html(document.read_text(encoding="utf-8")), args.auteur)
        print_pdf(browser, html_page(document.stem, body), target)
        logging.info("%s -> %s", document.relative_to(PROJECT_ROOT), target.relative_to(PROJECT_ROOT))
        return 0

    bodies = []
    changed = False
    for document in collect_documents():
        body = add_author(markdown_to_html(document.read_text(encoding="utf-8")), args.auteur)
        bodies.append(body)
        target = PDF_DIR / f"{document.stem}.pdf"
        # Un PDF contient sa date de création : le refaire sans raison le ferait
        # apparaître modifié dans Git. On ne refait que ceux dont la source est plus récente.
        if not args.force and target.is_file() and target.stat().st_mtime >= document.stat().st_mtime:
            continue
        print_pdf(browser, html_page(document.stem, body), target)
        changed = True
        logging.info("%s -> %s", document.relative_to(PROJECT_ROOT), target.relative_to(PROJECT_ROOT))

    target = PDF_DIR / "dossier_projet.pdf"
    if changed or args.force or not target.is_file():
        full = '<div class="saut"></div>'.join(bodies)
        print_pdf(browser, html_page("Dossier du projet", full), target)
        logging.info("Dossier complet -> %s", target.relative_to(PROJECT_ROOT))
    else:
        logging.info("Tous les PDF sont à jour.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
