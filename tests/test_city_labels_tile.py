import json
import shutil
import subprocess
from pathlib import Path

import pytest

from dweather.city_labels import STATES, medium_name, saved_names, short_name
from dweather.models import City


def test_shortens_only_known_us_states():
    assert short_name("San Jose, Santa Clara County, California, United States") == "San Jose, CA"
    assert short_name("Paris, Texas, US") == "Paris, TX"
    assert short_name("Paris, Île-de-France, France") == "Paris, Île-de-France, France"
    assert short_name("Example, Unknown, United States") == "Example, Unknown, United States"


def test_ambiguous_names_keep_county_then_coordinates():
    cities = [City("Franklin, A County, New Jersey, United States", 1, 1),
              City("Franklin, B County, New Jersey, United States", 2, 2),
              City("Paris, Texas, United States", 3, 3), City("Paris, Texas, United States", 4, 4)]
    labels = saved_names(cities)
    assert labels[cities[0].id] == "Franklin, A County, NJ"
    assert labels[cities[1].id] == "Franklin, B County, NJ"
    assert labels[cities[2].id] == f"Paris, TX · Coordinates {cities[2].id}"
    assert labels[cities[3].id] == f"Paris, TX · Coordinates {cities[3].id}"


def test_medium_name_only_shortens_unique_us_cities():
    cities = [City("San Francisco, California, United States", 1, 1),
              City("Paris, Texas, United States", 2, 2),
              City("Paris, Île-de-France, France", 3, 3),
              City("Franklin, A County, New Jersey, United States", 4, 4),
              City("Franklin, B County, New Jersey, United States", 5, 5)]
    original = [city.name for city in cities]
    assert medium_name(cities[0], cities) == "San Francisco"
    assert medium_name(cities[1], cities) == "Paris, TX"
    assert medium_name(cities[2], cities) == cities[2].name
    assert medium_name(cities[3], cities) == "Franklin, A County, NJ"
    assert [city.name for city in cities] == original
    abbreviated = City("San Francisco, CA", 8, 8)
    assert medium_name(abbreviated, [abbreviated]) == "San Francisco"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required to compare web labels")
def test_tile_labels_match_web_formatter():
    source = Path(__file__).resolve().parents[1] / "dweather" / "web" / "city-labels.js"
    cities = [City(f"Example, {state}, United States", index, index) for index, state in enumerate(STATES)]
    cities.extend([City("Franklin, A County, New Jersey, United States", 70, 70),
                   City("Franklin, B County, New Jersey, United States", 71, 71)])
    choices = [{"id": city.id, "name": city.name} for city in cities]
    script = ("global.window=global; require(process.argv[1]); "
              "process.stdout.write(JSON.stringify(cityChoiceNames(JSON.parse(process.argv[2]))));")
    result = subprocess.run([shutil.which("node"), "-e", script, str(source), json.dumps(choices)],
                            check=True, capture_output=True, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    labels = saved_names(cities)
    assert [labels[city.id] for city in cities] == json.loads(result.stdout)
