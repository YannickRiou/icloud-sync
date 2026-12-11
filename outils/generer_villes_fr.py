"""Génère icloud_albums/villes.csv : table de géocodage hors ligne (lat, lon, nom à afficher).

Données : GeoNames (https://www.geonames.org), licence Creative Commons Attribution 4.0
(https://creativecommons.org/licenses/by/4.0/). Fichiers utilisés : cities1000.zip et
alternateNamesV2.zip, téléchargés depuis https://download.geonames.org/export/dump/.

Usage : python outils/generer_villes_fr.py DOSSIER_DE_TRAVAIL [-o icloud_albums/villes.csv]
(le dossier de travail reçoit les zip téléchargés ; ils ne sont pas retéléchargés s'ils existent).

Une ligne par localité de cities1000, sauf :
- les subdivisions et localités disparues (EXCLUDED_CODES) ;
- les petites localités absorbées par une grande ville voisine (absorbed) : GeoNames range beaucoup de
  quartiers sous le code générique PPL (Graça à Lisbonne, Camden Town à Londres, arrondissements de Paris).
Nom affiché : le nom français de GeoNames s'il existe, sinon le nom GeoNames (avec accents).
Choix du nom français : préféré d'abord, historiques et familiers exclus, puis forme non abrégée,
puis ordre alphabétique (déterministe).
"""

import argparse
import csv
import io
import math
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

BASE_URL = "https://download.geonames.org/export/dump/"
ZIPS = ("cities1000.zip", "alternateNamesV2.zip")
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "icloud_albums" / "villes.csv"

# Codes d'entité GeoNames écartés : un album nommé d'après un quartier plutôt que la ville est indésirable.
EXCLUDED_CODES = {
    "PPLX",  # section de localité : quartier, arrondissement (Eixample, Altstadt Nord...)
    "PPLA5",  # subdivision de commune (arrondissements de Marseille : « Marseille 13 »)
    "PPLL",  # lieu-dit (quartiers de Londres comme Archway, favelas)
    "PPLQ",  # localité abandonnée
    "PPLH",  # localité historique
    "PPLW",  # localité détruite
    "PPLCH",  # ancienne capitale historique
}

ABSORB_POP_RATIO = 10  # une localité 10 fois moins peuplée qu'une grande ville proche...
ABSORB_KM_PER_SQRT_K = 0.2  # ...est absorbée si elle est à moins de 0,2 x racine(population / 1000) km (Paris : 9 km)
ABSORB_MIN_POP = 50_000  # seules les villes d'au moins cette taille absorbent
EARTH_RADIUS_KM = 6371


def download(work: Path) -> None:
    for name in ZIPS:
        target = work / name
        if not target.exists():
            print(f"Téléchargement de {name}...")
            urllib.request.urlretrieve(BASE_URL + name, target)


def read_cities(work: Path) -> list[tuple[int, str, float, float, int]]:
    """(geonameid, nom, lat, lon, population) des localités non exclues par code."""
    cities = []
    with zipfile.ZipFile(work / "cities1000.zip") as z, z.open("cities1000.txt") as f:
        for line in io.TextIOWrapper(f, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if c[7] not in EXCLUDED_CODES:
                cities.append((int(c[0]), c[1], float(c[4]), float(c[5]), int(c[14])))
    return cities


def absorbed(cities: list[tuple[int, str, float, float, int]]) -> set[int]:
    """Indices des localités absorbées par une grande ville proche (voir ABSORB_*)."""
    lat, lon = np.radians([c[2] for c in cities]), np.radians([c[3] for c in cities])
    points = np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    tree = cKDTree(points)
    gone = set()
    for big, city in enumerate(cities):
        if city[4] >= ABSORB_MIN_POP:
            radius = ABSORB_KM_PER_SQRT_K * math.sqrt(city[4] / 1000) / EARTH_RADIUS_KM  # corde ~ arc
            gone.update(i for i in tree.query_ball_point(points[big], radius)
                        if cities[i][4] * ABSORB_POP_RATIO <= city[4])
    return gone


def read_french_names(work: Path, ids: set[int]) -> dict[int, str]:
    """geonameid -> meilleur nom français."""
    candidates: dict[int, list[tuple]] = {}
    with zipfile.ZipFile(work / "alternateNamesV2.zip") as z, z.open("alternateNamesV2.txt") as f:
        for line in io.TextIOWrapper(f, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if len(c) < 8 or c[2] != "fr" or int(c[1]) not in ids:
                continue
            if c[7] == "1" or c[6] == "1":  # historique ou familier : exclus
                continue
            candidates.setdefault(int(c[1]), []).append((c[4] != "1", c[5] == "1", c[3]))
    return {geonameid: min(names)[2] for geonameid, names in candidates.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("work", type=Path, help="dossier de travail (téléchargements)")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    download(args.work)

    cities = read_cities(args.work)
    gone = absorbed(cities)
    cities = [c for i, c in enumerate(cities) if i not in gone]
    french = read_french_names(args.work, {c[0] for c in cities})
    rows = sorted((f"{lat:.4f}", f"{lon:.4f}", french.get(g, name)) for g, name, lat, lon, _ in cities)
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("lat", "lon", "name"))
        writer.writerows(rows)
    print(f"{len(rows)} localités écrites dans {args.output}")


if __name__ == "__main__":
    main()
