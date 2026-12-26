"""Address lookup and route distance using public OpenStreetMap services.

Respect the public service usage policies. For production use, configure a
hosted geocoder/router or self-host these services rather than relying on demos.
"""

import asyncio
import re

import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
HEADERS = {"User-Agent": "FairFareIndia/0.2 (educational route lookup prototype)"}
TIMEOUT = httpx.Timeout(20.0, connect=8.0)


class RouteLookupError(Exception):
    """Raised when a place cannot be found or a route cannot be calculated."""


def _clean_place(place: str) -> str:
    """Remove accidental leading list markers and normalize whitespace."""
    return re.sub(r"^[\s\-–—•]+", "", place).strip()


def _place_queries(place: str, city_context: str | None) -> list[str]:
    cleaned = _clean_place(place)
    if city_context and city_context.lower() not in cleaned.lower():
        first = "{}, {}, India".format(cleaned, city_context)
    else:
        first = cleaned if "india" in cleaned.lower() else "{}, India".format(cleaned)
    queries = [first]

    # Common alternate name used in OpenStreetMap for the Mathura landmark.
    if "janmabhoomi" in cleaned.lower():
        alternate = re.sub(
            r"janmabhoomi", "Janmasthan Temple", cleaned, flags=re.IGNORECASE
        )
        if city_context and city_context.lower() not in alternate.lower():
            alternate = "{}, {}".format(alternate, city_context)
        queries.append("{}, India".format(alternate))
    return list(dict.fromkeys(queries))


async def _geocode(
    client: httpx.AsyncClient, place: str, city_context: str | None = None
) -> tuple[float, float]:
    queries = _place_queries(place, city_context)
    for index, query in enumerate(queries):
        if index:
            # Nominatim's public service policy asks clients to stay at or below
            # one request per second.
            await asyncio.sleep(1.1)
        try:
            response = await client.get(
                NOMINATIM_URL,
                params={
                    "q": query,
                    "format": "jsonv2",
                    "limit": 3,
                    "countrycodes": "in",
                },
            )
            response.raise_for_status()
            results = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RouteLookupError(
                "The place search service is temporarily unavailable. Please try again shortly."
            ) from exc

        if results:
            try:
                return float(results[0]["lon"]), float(results[0]["lat"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RouteLookupError(
                    "The place search returned an invalid location."
                ) from exc

    raise RouteLookupError(
        'Could not find "{}" in India. Try a nearby landmark or a full address.'.format(
            _clean_place(place)
        )
    )


async def get_route(
    origin: str, destination: str, city_context: str | None = None
) -> dict:
    """Return driving distance and estimated duration between two Indian places."""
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
    distance_m = float(best_route["distance"])
    duration_s = float(best_route["duration"])
    return {
        "distance_km": round(distance_m / 1000, 2),
        "estimated_duration_minutes": round(duration_s / 60),
        "route_provider": "OpenStreetMap data via OSRM",
        "origin_coordinates": {"latitude": start[1], "longitude": start[0]},
        "destination_coordinates": {"latitude": end[1], "longitude": end[0]},
    }
