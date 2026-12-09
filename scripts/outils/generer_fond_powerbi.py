"""Génère le fond de page Power BI à partir des couleurs du thème, signé Ahmed Ben Arfa.

Entrées : `powerbi/theme/theme_capteurs.json` (source unique des couleurs) et
`registry/sensors_registry.csv` (le logo du bandeau est le vrai réseau des emplacements
suivis, chaque emplacement relié à ses deux plus proches voisins).

Sorties, dans `powerbi/theme/` :
  - `fond_page.svg` : le fond en vectoriel ;
  - `fond_page.png` : le même en 2560 x 1440 (page 16:9 de 1280 x 720, rendu net) ;
  - `theme_capteurs_avec_fond.json` : le thème avec le fond intégré à chaque page,
    à importer en une fois dans Power BI (Affichage > Thèmes > Rechercher des thèmes).

Mise en page (en points de page 1280 x 720) :
  - bandeau 0-64 : logo du réseau à gauche, place du titre à partir de x = 92 ;
  - trait d'accent sous le bandeau ;
  - zone des visuels de 67 à 692 ;
  - pied de page 692-720 : sources et licences à gauche, signature à droite.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\outils\\generer_fond_powerbi.py
"""

import argparse
import base64
import copy
import json
import logging
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from docs_vers_pdf import find_browser  # noqa: E402

LOGGER = logging.getLogger("fond_powerbi")

ROOT = Path(__file__).resolve().parents[2]
THEME_DIR = ROOT / "powerbi" / "theme"
THEME_FILE = THEME_DIR / "theme_capteurs.json"
REGISTRY_FILE = ROOT / "registry" / "sensors_registry.csv"
WIDTH, HEIGHT, SCALE = 1280, 720, 2
HEADER_HEIGHT = 64
FOOTER_TOP = 692
LOGO_BOX = (18, 6, 52, 52)  # x, y, largeur, hauteur
NEIGHBOURS = 2
SIGNATURE = "Ahmed Ben Arfa"
SOURCES = "Données : Sensor.Community (DbCL)  ·  Météo : Open-Meteo (CC BY 4.0)  ·  Heures en UTC"


def mix(color, other, share):
    """Mélange deux couleurs hexadécimales ; share = part de `other` (0 à 1)."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share):02X}" for x, y in zip(a, b))


def network_logo(registry):
    """Dessine le réseau des emplacements dans la boîte du logo.

    Règle : longitudes corrigées par cos(latitude) pour garder les vraies proportions ;
    chaque emplacement relié à ses deux plus proches voisins (liens dédoublonnés).
    Sortie : (liste de segments, liste de points) en coordonnées de page.
    """
    lat = registry["lat"].to_numpy()
    lon = registry["lon"].to_numpy() * math.cos(math.radians(lat.mean()))
    x0, y0, width, height = LOGO_BOX
    span = max(lon.max() - lon.min(), lat.max() - lat.min())
    scale = min(width, height) / span
    xs = x0 + (width - (lon.max() - lon.min()) * scale) / 2 + (lon - lon.min()) * scale
    ys = y0 + (height - (lat.max() - lat.min()) * scale) / 2 + (lat.max() - lat) * scale
    distances = np.hypot(xs[:, None] - xs[None, :], ys[:, None] - ys[None, :])
    np.fill_diagonal(distances, np.inf)
    links = {tuple(sorted((i, int(j)))) for i in range(len(xs)) for j in np.argsort(distances[i])[:NEIGHBOURS]}
    segments = [(xs[i], ys[i], xs[j], ys[j]) for i, j in sorted(links)]
    return segments, list(zip(xs, ys))


def build_svg(theme, registry):
    """Construit le SVG du fond de page à partir des couleurs du thème."""
    navy = theme["tableAccent"]
    accent, blue = theme["dataColors"][2], theme["dataColors"][0]
    page, line = theme["backgroundLight"], theme["backgroundNeutral"]
    muted = theme["foregroundNeutralSecondary"]
    segments, points = network_logo(registry)
    links = "\n".join(f'    <line x1="{a:.2f}" y1="{b:.2f}" x2="{c:.2f}" y2="{d:.2f}"/>' for a, b, c, d in segments)
    dots = "\n".join(f'    <circle cx="{x:.2f}" cy="{y:.2f}" r="1.15"/>' for x, y in points)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">
  <defs>
    <linearGradient id="bandeau" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="{mix(navy, '#000000', 0.28)}"/>
      <stop offset="0.6" stop-color="{navy}"/>
      <stop offset="1" stop-color="{mix(navy, blue, 0.22)}"/>
    </linearGradient>
    <radialGradient id="halo" cx="0.92" cy="0" r="0.5" gradientTransform="scale(1 4)">
      <stop offset="0" stop-color="{accent}" stop-opacity="0.22"/>
      <stop offset="1" stop-color="{accent}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="accent" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="{accent}"/>
      <stop offset="1" stop-color="{blue}"/>
    </linearGradient>
  </defs>
  <rect width="{WIDTH}" height="{HEIGHT}" fill="{page}"/>
  <rect width="{WIDTH}" height="{HEADER_HEIGHT}" fill="url(#bandeau)"/>
  <rect width="{WIDTH}" height="{HEADER_HEIGHT}" fill="url(#halo)"/>
  <g stroke="{accent}" stroke-opacity="0.75" stroke-width="0.6">
{links}
  </g>
  <g fill="#FFFFFF" fill-opacity="0.95">
{dots}
  </g>
  <line x1="{LOGO_BOX[0] + LOGO_BOX[2] + 12}" y1="14" x2="{LOGO_BOX[0] + LOGO_BOX[2] + 12}" y2="50"
        stroke="#FFFFFF" stroke-opacity="0.25" stroke-width="1"/>
  <rect y="{HEADER_HEIGHT}" width="{WIDTH}" height="3" fill="url(#accent)"/>
  <line x1="24" y1="{FOOTER_TOP}" x2="{WIDTH - 24}" y2="{FOOTER_TOP}" stroke="{line}" stroke-width="1"/>
  <text x="24" y="710" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" fill="{muted}">{SOURCES}</text>
  <text x="{WIDTH - 24}" y="711" text-anchor="end" fill="{navy}">
    <tspan font-family="Segoe UI, Arial, sans-serif" font-size="9.5" fill="{muted}">Conception et réalisation</tspan>
    <tspan dx="7" font-family="Segoe Script, Segoe UI, cursive" font-size="15">{SIGNATURE}</tspan>
  </text>
  <rect y="{HEIGHT - 2}" width="{WIDTH}" height="2" fill="url(#accent)"/>
</svg>
"""


def render_png(browser, svg_text, png_path):
    """Rend le SVG en PNG avec le navigateur sans fenêtre, à l'échelle SCALE."""
    page = ("<!DOCTYPE html><html><head><meta charset='utf-8'><style>html,body{margin:0;padding:0;"
            f"overflow:hidden}}svg{{display:block}}</style></head><body>{svg_text}</body></html>")
    with tempfile.TemporaryDirectory() as tmp:
        html_path = Path(tmp) / "fond.html"
        html_path.write_text(page, encoding="utf-8")
        command = [str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                   f"--user-data-dir={Path(tmp) / 'profil'}", f"--window-size={WIDTH},{HEIGHT}",
                   f"--force-device-scale-factor={SCALE}", f"--screenshot={png_path}", html_path.as_uri()]
        if png_path.exists():
            png_path.unlink()
        subprocess.run(command, check=True, capture_output=True, timeout=120)
    if not png_path.is_file():
        raise RuntimeError(f"PNG non produit : {png_path}")
    header = png_path.read_bytes()[16:24]
    size = (int.from_bytes(header[:4], "big"), int.from_bytes(header[4:], "big"))
    if size != (WIDTH * SCALE, HEIGHT * SCALE):
        raise RuntimeError(f"Taille du PNG inattendue : {size}")
    return size


def theme_with_background(theme, png_path):
    """Copie du thème avec le fond intégré à chaque page (image en base64)."""
    full = copy.deepcopy(theme)
    full["name"] = theme["name"] + " (avec fond)"
    data = base64.b64encode(png_path.read_bytes()).decode("ascii")
    page = full.setdefault("visualStyles", {}).setdefault("page", {}).setdefault("*", {})
    page["background"] = [{"image": {"name": "fond_page", "url": f"data:image/png;base64,{data}",
                                     "scaling": "Fit"}, "transparency": 0}]
    return full


def main():
    """Point d'entrée : thème -> SVG -> PNG -> thème avec fond."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--browser", help="Chemin de msedge.exe ou chrome.exe")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    theme = json.loads(THEME_FILE.read_text(encoding="utf-8"))
    registry = pd.read_csv(REGISTRY_FILE, dtype={"location_id": "int64"})
    svg_text = build_svg(theme, registry)
    svg_path, png_path = THEME_DIR / "fond_page.svg", THEME_DIR / "fond_page.png"
    svg_path.write_text(svg_text, encoding="utf-8")
    size = render_png(find_browser(args.browser), svg_text, png_path)
    full_path = THEME_DIR / "theme_capteurs_avec_fond.json"
    full_path.write_text(json.dumps(theme_with_background(theme, png_path), ensure_ascii=False, indent=2),
                         encoding="utf-8")
    LOGGER.info("Fond : %s (%d x %d) ; thème avec fond : %s", png_path, *size, full_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
