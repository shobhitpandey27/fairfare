"""Read the nationwide city registry without inventing fare values."""

import json
from pathlib import Path
from typing import Any

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "cities.json"


def load_city_registry() -> dict[str, Any]:
    with DATA_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def list_cities() -> list[dict[str, Any]]:
    return load_city_registry()["cities"]


def get_city(city_code: str) -> dict[str, Any] | None:
    normalized_code = city_code.strip().lower()
    return next(
        (city for city in list_cities() if city["city_code"] == normalized_code),
        None,
    )
