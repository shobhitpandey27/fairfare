"""India-focused place search and route distance.

Photon (OpenStreetMap) is used first because it supports typo-tolerant search.
Nominatim is a fallback. Respect public-service usage policies; for sustained
production traffic, use a hosted provider or operate your own geocoder/router.
"""

import asyncio
import re

import httpx

PHOTON_URL = "https://photon.komoot.io/api/"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
INDIA_BBOX = "68.1,6.5,97.4,35.7"
HEADERS = {"User-Agent": "FairFareIndia/0.3 (educational route lookup prototype)"}
TIMEOUT = httpx.Timeout(20.0, connect=8.0)


class RouteLookupError(Exception):
    """Raised when a place cannot be found or a route cannot be calculated."""


def _clean_place(place: str) -> str:
    """Remove accidental leading bullets/dashes and normalize whitespace."""
    return re.sub(r"^[\s\-–—•]+", "", place).strip()


def _queries(place: str, city_context: str | None) -> list[str]:
    cleaned = _clean_place(place)
    base = cleaned
    if city_context and city_context.lower() not in cleaned.lower():
        base = "{}, {}".format(cleaned, city_context)
    queries = [base]
    if "janmabhoomi" in cleaned.lower():
        alternate = re.sub(
            r"janmabhoomi", "Janmasthan Temple", cleaned, flags=re.IGNORECASE
        )
        if city_context and city_context.lower() not in alternate.lower():
            alternate = "{}, {}".format(alternate, city_context)
        queries.append(alternate)
    return list(dict.fromkeys(queries))


def _display_name(properties: dict) -> str:
    parts = []
    for key in ("name", "street", "housenumber", "district", "city", "state", "country"):
        value = properties.get(key)
        if value and str(value) not in parts:
            parts.append(str(value))
    return ", ".join(parts) or "India location"


async def _photon_geocode(
    client: httpx.AsyncClient, place: str, city_context: str | None
) -> tuple[float, float, str] | None:
    for query in _queries(place, city_context):
        try:
            response = await client.get(
                PHOTON_URL,
                params={
                    "q": query,
                    "limit": 5,
                    "lang": "en",
                    "bbox": INDIA_BBOX,
                },
            )
            response.raise_for_status()
            features = response.json().get("features", [])
        except (httpx.HTTPError, ValueError):
            return None

        for feature in features:
            properties = feature.get("properties") or {}
            country = str(properties.get("country", "")).lower()
            if country and country not in {"india", "भारत"}:
                continue
            coordinates = (feature.get("geometry") or {}).get("coordinates") or []
            if len(coordinates) < 2:
                continue
            try:
                lon, lat = float(coordinates[0]), float(coordinates[1])
            except (TypeError, ValueError):
                continue
            return lon, lat, _display_name(properties)
    return None


async def _nominatim_geocode(
    client: httpx.AsyncClient, place: str, city_context: str | None
) -> tuple[float, float, str] | None:
    for index, query in enumerate(_queries(place, city_context)):
        if index:
            await asyncio.sleep(1.1)
        try:
            response = await client.get(
                NOMINATIM_URL,
                params={
                    "q": query,
                    "format": "jsonv2",
                    "limit": 1,
                    "countrycodes": "in",
                    "addressdetails": 1,
                },
            )
            response.raise_for_status()
            results = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if results:
            try:
                result = results[0]
                return (
                    float(result["lon"]),
                    float(result["lat"]),
                    str(result.get("display_name") or query),
                )
            except (KeyError, TypeError, ValueError):
                continue
    return None


async def _geocode(
    client: httpx.AsyncClient, place: str, city_context: str | None = None
) -> tuple[float, float, str]:
    cleaned = _clean_place(place)
    if len(cleaned) < 3:
        raise RouteLookupError("Enter a more complete place name.")

    # Photon provides typo tolerance and is limited to India's bounding box.
    match = await _photon_geocode(client, cleaned, city_context)
    if match:
        return match

    # Fallback for places that Photon does not return.
    match = await _nominatim_geocode(client, cleaned, city_context)
    if match:
        return match

    raise RouteLookupError(
        'Could not find "{}" in India. Try a nearby landmark or full address.'.format(cleaned)
    )


async def get_route(
    origin: str, destination: str, city_context: str | None = None
) -> dict:
    """Return driving distance, estimated duration, and matched place names."""
    async with httpx.AsyncClient(
        headers=HEADERS,
        timeout=TIMEOUT,
        follow_redirects=True,
    ) as client:
        start = await _geocode(client, origin, city_context)
        end = await _geocode(client, destination, city_context)
        coordinates = "{},{};{},{}".format(start[0], start[1], end[0], end[1])

        try:
            response = await client.get(
                "{}/{}".format(OSRM_URL, coordinates),
                params={"overview": "false", "steps": "false"},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RouteLookupError("The route service is temporarily unavailable.") from exc

    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise RouteLookupError(
            "No driving route was found between these places. Check the locations and try again."
        )

    best_route = payload["routes"][0]
    return {
        "distance_km": round(float(best_route["distance"]) / 1000, 2),
        "estimated_duration_minutes": round(float(best_route["duration"]) / 60),
        "route_provider": "OpenStreetMap data via OSRM",
        "matched_origin": start[2],
        "matched_destination": end[2],
        "origin_corrected": start[2].lower() != _clean_place(origin).lower(),
        "destination_corrected": end[2].lower() != _clean_place(destination).lower(),
        "origin_coordinates": {"latitude": start[1], "longitude": start[0]},
        "destination_coordinates": {"latitude": end[1], "longitude": end[0]},
    }
