import itertools
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial import cKDTree

from icloud_albums import albums
from icloud_albums.albums import plan_albums
from icloud_albums.models import PHOTO, MediaItem

TOULOUSE = (43.60, 1.44)
LISBONNE = (38.72, -9.14)
PORTO = (41.16, -8.63)
_FAKE_CITIES = {TOULOUSE: "Toulouse", LISBONNE: "Lisbonne", PORTO: "Porto"}
_counter = itertools.count()


@pytest.fixture(autouse=True)
def fake_geocoder(monkeypatch):
    """Table de villes factice (pas de chargement de villes.csv) ; compte les requêtes à l'arbre."""
    calls = []

    class CountingTree:
        def __init__(self, tree):
            self.tree = tree

        def query(self, points):
            calls.append(len(points))
            return self.tree.query(points)

    def index():
        cities = list(_FAKE_CITIES)  # relu à chaque appel : certains tests ajoutent des villes
        tree = cKDTree(albums._unit_vectors(np.array(cities)))
        return CountingTree(tree), [_FAKE_CITIES[c] for c in cities]

    monkeypatch.setattr(albums, "_city_index", index)
    return calls


def shots(day, count, pos=None, hour=10):
    """`count` photos le même jour ('2026-08-12'), à `pos` (lat, lon) ou sans GPS."""
    year, month, d = map(int, day.split("-"))
    lat, lon = pos if pos else (None, None)
    return [
        MediaItem(Path(f"IMG_{next(_counter)}.jpg"), PHOTO, datetime(year, month, d, hour, minute), lat, lon)
        for minute in range(count)
    ]


def album_names(items):
    plan = plan_albums(items)
    return sorted({plan[i.source] for i in items})


def home_days(first=1, last=10):
    """Une photo par jour à Toulouse en août : établit le domicile."""
    return [p for d in range(first, last + 1) for p in shots(f"2026-08-{d:02d}", 1, TOULOUSE)]


def test_home_and_multi_day_trip_with_one_call_to_geocoder(fake_geocoder):
    trip = (
        shots("2026-09-12", 4, LISBONNE) + shots("2026-09-13", 3, PORTO)
        + shots("2026-09-15", 2, LISBONNE) + shots("2026-09-19", 3, PORTO)  # 4 jours d'écart : autre voyage
    )
    plan = plan_albums(home_days() + trip)
    assert {plan[i.source] for i in trip[:9]} == {"2026-09-12 au 2026-09-15 Lisbonne, Porto"}
    assert plan[trip[-1].source] == "2026-09 Divers"  # 3 fichiers : voyage trop petit
    assert len(fake_geocoder) == 1


def test_trip_on_a_single_day():
    trip = shots("2026-09-12", 6, LISBONNE)
    assert album_names(home_days() + trip) == ["2026-08 Divers", "2026-09-12 Lisbonne"]


def test_trip_keeps_at_most_three_cities_in_order_of_first_appearance():
    paris = (48.85, 2.35)
    _FAKE_CITIES[paris] = "Paris"
    trip = shots("2026-09-12", 2, PORTO) + shots("2026-09-12", 5, LISBONNE) + shots("2026-09-13", 3, paris) \
        + shots("2026-09-13", 1, (50.85, 4.35))
    _FAKE_CITIES[(50.85, 4.35)] = "Bruxelles"
    name = plan_albums(home_days() + trip)[trip[0].source]
    assert name == "2026-09-12 au 2026-09-13 Porto, Lisbonne, Paris"
    del _FAKE_CITIES[paris], _FAKE_CITIES[(50.85, 4.35)]


def test_dense_day_at_home_gets_its_own_album():
    day = shots("2026-08-20", 8, TOULOUSE)
    plan = plan_albums(home_days() + day)
    assert {plan[i.source] for i in day} == {"2026-08-20 Toulouse"}


def test_small_days_at_home_go_to_monthly_misc():
    small = shots("2026-08-20", 7, TOULOUSE) + shots("2026-07-03", 2, TOULOUSE)
    names = album_names(home_days() + small)
    assert names == ["2026-07 Divers", "2026-08 Divers"]


def test_dense_day_without_gps_is_named_by_date_only():
    # Le domicile existe (autres jours), mais ce jour-là rien n'est géolocalisé à moins de 2 h.
    day = shots("2026-08-20", 8, None, hour=15)
    assert album_names(home_days() + day) == ["2026-08 Divers", "2026-08-20"]


def test_no_gps_at_all_means_everything_is_home():
    items = shots("2026-08-12", 9) + shots("2026-08-13", 2)
    assert album_names(items) == ["2026-08 Divers", "2026-08-12"]


def test_photo_without_gps_inherits_nearby_position_only_within_two_hours():
    trip = shots("2026-09-12", 5, LISBONNE, hour=10)
    near = shots("2026-09-12", 1, None, hour=11)  # 1 h après : suit le voyage
    far = shots("2026-09-12", 1, None, hour=20)  # trop loin : à domicile
    plan = plan_albums(home_days() + trip + near + far)
    assert plan[near[0].source] == "2026-09-12 Lisbonne"
    assert plan[far[0].source] == "2026-09 Divers"


def test_undated_items_go_to_sans_date():
    undated = MediaItem(Path("x.jpg"), PHOTO, None, 43.6, 1.44)
    assert plan_albums([undated] + home_days()) [undated.source] == "Sans date"
    assert plan_albums([undated]) == {undated.source: "Sans date"}
    assert plan_albums([]) == {}


def test_night_after_midnight_stays_in_previous_day():
    evening = shots("2026-08-20", 5, TOULOUSE, hour=21)
    after_midnight = shots("2026-08-21", 4, TOULOUSE, hour=2)
    morning = shots("2026-08-21", 1, TOULOUSE, hour=4)  # 4 h pile : nouvelle journée
    plan = plan_albums(home_days() + evening + after_midnight + morning)
    assert {plan[i.source] for i in evening + after_midnight} == {"2026-08-20 Toulouse"}
    assert plan[morning[0].source] == "2026-08 Divers"


def test_old_albums_do_not_change_when_recent_photos_are_added():
    old = home_days() + shots("2026-08-20", 9, TOULOUSE) + shots("2026-07-12", 6, LISBONNE)
    before = plan_albums(old)
    after = plan_albums(old + shots("2026-11-05", 10, TOULOUSE) + shots("2026-11-06", 3, PORTO))
    assert all(after[source] == name for source, name in before.items())


def test_names_are_windows_safe(monkeypatch):
    monkeypatch.setitem(_FAKE_CITIES, LISBONNE, 'Lis:bon/ne*?"<>|\\ ...')
    trip = shots("2026-09-12", 6, LISBONNE)
    name = plan_albums(home_days() + trip)[trip[0].source]
    assert name == "2026-09-12 Lis bon ne"
    assert not re.search(r'[<>:"/\\|?*]', name) and not name.endswith((" ", "."))


def test_same_input_gives_same_names_regardless_of_input_order():
    items = home_days() + shots("2026-09-12", 6, LISBONNE) + shots("2026-08-20", 9, TOULOUSE)
    assert plan_albums(items) == plan_albums(list(reversed(items)))


def test_real_table_gives_french_city_names(monkeypatch):
    monkeypatch.undo()  # retire le faux : on passe par villes.csv
    albums._city_index.cache_clear()
    centers = {(41.3874, 2.1686): "Barcelone", (50.9375, 6.9603): "Cologne", (48.1351, 11.582): "Munich",
               (51.5074, -0.1278): "Londres", (43.6047, 1.4442): "Toulouse", (41.1458, -8.6146): "Porto"}
    names = albums._city_names(set(centers))
    assert {albums._round(p): n for p, n in centers.items()} == names
