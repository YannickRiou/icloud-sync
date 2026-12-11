"""Classement automatique des médias en albums : voyages, journées denses, « Divers »."""

import csv
import math
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cache
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from .models import MediaItem

DAY_START = timedelta(hours=4)  # une soirée qui finit à 2 h reste dans la journée de la veille
INHERIT_MAX_GAP = timedelta(hours=2)  # photo sans GPS : position de la photo géolocalisée voisine
HOME_CELL_DEG = 0.3  # ~33 km : regroupe une agglomération pour chercher le domicile
TRIP_MIN_KM = 80  # au-delà de cette distance du domicile, on est « en voyage »
TRIP_MAX_GAP_DAYS = 3  # écart maximal entre deux photos pour rester dans le même voyage
TRIP_MIN_FILES = 5
DAY_MIN_FILES = 8  # journée à domicile qui mérite son propre album
TRIP_MAX_CITIES = 3
GEO_DECIMALS = 2  # arrondi avant géocodage (~1 km) pour dédoublonner les coordonnées
MAX_NAME_LENGTH = 120

UNDATED_ALBUM = "Sans date"
Position = tuple[float, float]


def plan_albums(items: list[MediaItem]) -> dict[Path, str]:
    """Nom de dossier d'album pour chaque `item.source`."""
    plan = {item.source: UNDATED_ALBUM for item in items if item.taken_at is None}
    dated = sorted((i for i in items if i.taken_at), key=lambda i: (i.taken_at, str(i.source)))
    if not dated:
        return plan

    positions = _positions(dated)
    home = _find_home(dated, positions)
    cities = _city_names(set(positions) - {None})

    away, at_home = [], defaultdict(list)  # at_home : journée -> [(item, position)]
    for item, pos in zip(dated, positions):
        if home and pos and _haversine_km(home, pos) > TRIP_MIN_KM:
            away.append((item, pos))
        else:
            at_home[_day(item)].append((item, pos))

    for trip in _split_trips(away):
        name = _trip_name(trip, cities)
        for item, _ in trip:
            plan[item.source] = name if len(trip) >= TRIP_MIN_FILES else _misc(item)
    for day, group in at_home.items():
        name = _day_name(day, group, cities)
        for item, _ in group:
            plan[item.source] = name if len(group) >= DAY_MIN_FILES else _misc(item)
    return {source: _safe(name) for source, name in plan.items()}


def _day(item: MediaItem) -> date:
    return (item.taken_at - DAY_START).date()


def _misc(item: MediaItem) -> str:
    return f"{_day(item):%Y-%m} Divers"


def _positions(dated: list[MediaItem]) -> list[Position | None]:
    """Position de chaque item : la sienne, sinon celle du voisin GPS à moins de 2 h."""
    gps = [(i.taken_at, (i.lat, i.lon)) for i in dated if i.lat is not None and i.lon is not None]
    times = [t for t, _ in gps]
    result = []
    for item in dated:
        if item.lat is not None and item.lon is not None:
            result.append((item.lat, item.lon))
            continue
        k = bisect_left(times, item.taken_at)
        near = [gps[j] for j in (k - 1, k) if 0 <= j < len(gps) and abs(times[j] - item.taken_at) <= INHERIT_MAX_GAP]
        # À égalité, min garde le plus ancien : résultat stable.
        result.append(min(near, key=lambda g: abs(g[0] - item.taken_at))[1] if near else None)
    return result


def _find_home(dated: list[MediaItem], positions: list[Position | None]) -> Position | None:
    """Centre de la zone de ~30 km où l'on a pris des photos le plus de jours distincts."""
    cells: dict[tuple[int, int], tuple[list[Position], set[date]]] = defaultdict(lambda: ([], set()))
    for item, pos in zip(dated, positions):
        if pos:
            points, days = cells[_cell(pos)]
            points.append(pos)
            days.add(_day(item))
    if not cells:
        return None
    best = max(sorted(cells), key=lambda c: len(cells[c][1]))  # ex æquo : cellule la plus petite
    points = cells[best][0]
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def _cell(pos: Position) -> tuple[int, int]:
    row = math.floor(pos[0] / HOME_CELL_DEG)
    lon_scale = math.cos(math.radians((row + 0.5) * HOME_CELL_DEG))  # un degré de longitude rétrécit vers les pôles
    return row, math.floor(pos[1] * lon_scale / HOME_CELL_DEG)


def _haversine_km(a: Position, b: Position) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def _round(pos: Position) -> Position:
    return round(pos[0], GEO_DECIMALS), round(pos[1], GEO_DECIMALS)


@cache
def _city_index() -> tuple[cKDTree, list[str]]:
    """Arbre des localités de villes.csv (généré par outils/generer_villes_fr.py) et leurs noms."""
    with Path(__file__).with_name("villes.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))[1:]  # lat, lon, nom
    coords = np.array([(float(r[0]), float(r[1])) for r in rows])
    return cKDTree(_unit_vectors(coords)), [r[2] for r in rows]


def _unit_vectors(coords: np.ndarray) -> np.ndarray:
    """Points (lat, lon) en degrés -> sphère unité 3D : le plus proche en 3D est le plus proche sur le globe."""
    lat, lon = np.radians(coords[:, 0]), np.radians(coords[:, 1])
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def _city_names(positions: set[Position]) -> dict[Position, str]:
    """Localité la plus proche (table hors ligne), en une requête sur les coordonnées arrondies et dédoublonnées."""
    unique = sorted({_round(p) for p in positions})
    if not unique:
        return {}
    tree, names = _city_index()
    _, nearest = tree.query(_unit_vectors(np.array(unique)))
    return {pos: names[i] for pos, i in zip(unique, nearest)}


def _split_trips(away: list[tuple[MediaItem, Position]]) -> list[list[tuple[MediaItem, Position]]]:
    trips = []
    for entry in away:  # déjà triés par date
        if trips and (_day(entry[0]) - _day(trips[-1][-1][0])).days <= TRIP_MAX_GAP_DAYS:
            trips[-1].append(entry)
        else:
            trips.append([entry])
    return trips


def _trip_name(trip: list[tuple[MediaItem, Position]], cities: dict[Position, str]) -> str:
    first, last = _day(trip[0][0]), _day(trip[-1][0])
    dates = f"{first}" if first == last else f"{first} au {last}"
    names = [cities[_round(pos)] for _, pos in trip]
    top = {name for name, _ in Counter(names).most_common(TRIP_MAX_CITIES)}
    ordered = [name for name in dict.fromkeys(names) if name in top]  # ordre de première apparition
    return f"{dates} {', '.join(ordered)}"


def _day_name(day: date, group: list[tuple[MediaItem, Position | None]], cities: dict[Position, str]) -> str:
    names = [cities[_round(pos)] for _, pos in group if pos]
    return f"{day} {Counter(names).most_common(1)[0][0]}" if names else f"{day}"


def _safe(name: str) -> str:
    """Nom de dossier valide sous Windows (un seul niveau, pas de point ni espace final)."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    return re.sub(r"\s+", " ", name).strip()[:MAX_NAME_LENGTH].rstrip(" .")
