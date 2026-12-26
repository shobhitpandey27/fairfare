"""Address lookup and route distance using public OpenStreetMap services.

Respect the public service usage policies. For production use, configure a
hosted geocoder/router or self-host these services rather than relying on demos.
"""

import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
HEADERS = {"User-Agent": "FairFareIndia/0.1 (educational route lookup prototype)"}
TIMEOUT = httpx.Timeout(15.0, connect=8.0)


class RouteLookupError(Exception):
    """Raised when a place cannot be found or a route cannot be calculated."""


async def _geocode(client: httpx.AsyncClient, place: str) -> tuple[float, float]:
    try:
        response = await client.get(
            NOMINATIM_URL,
            params={
                "q": place,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "in",
            },
        )
        response.raise_for_status()
        results = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise RouteLookupError("The place search service is temporarily unavailable.") from exc

    if not results:
        raise RouteLookupError(
            f'Could not find "{place}" in India. Try a more specific address or landmark.'
        )

    try:
        return float(results[0]["lon"]), float(results[0]["lat"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RouteLookupError("The place search returned an invalid location.") from exc


async def get_route(origin: str, destination: str) -> dict:
    """Return driving distance and estimated duration between two Indian places."""
    async with httpx.AsyncClient(
        headers=HEADERS,
        timeout=TIMEOUT,
        follow_redirects=True,
    ) as client:
        start = await _geocode(client, origin)
        end = await _geocode(client, destination)
        coordinates = f"{start[0]},{start[1]};{end[0]},{end[1]}"

        try:
            response = await client.get(
                f"{OSRM_URL}/{coordinates}",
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
