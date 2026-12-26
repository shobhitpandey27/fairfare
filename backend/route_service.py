"""India-focused place lookup and route distance using OpenStreetMap services.

Nominatim is the primary geocoder because the earlier FairFare route flow used it
successfully. Photon is a fallback for typo-tolerant matching. Public endpoints
have usage limits and no uptime guarantee; sustained production use needs a
hosted/self-managed provider.
"""

import asyncio
import re

import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_URL = "https://photon.komoot.io/api/"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
INDIA_BBOX = "68.1,6.5,97.4,35.7"
HEADERS = {"User-Agent": "FairFareIndia/0.4 (educational route lookup prototype)"}
TIMEOUT = httpx.Timeout(18.0, connect=8.0)


class RouteLookupError(Exception):
    """Raised when a place cannot be found or a route cannot be calculated."""


def _clean_place(place: str) -> str:
    return re.sub(r"^[\s\-–—•]+", "", place).strip()


def _queries(place: str, city_context: str | None) -> list[str]:
    cleaned = _clean_place(place)
    # Repair common joined words before asking the public geocoders. This is
    # deliberately conservative: only well-known place-name compounds change.
    aliases = {
        "redfort": "red fort",
        "indiagate": "india gate",
        "tajmahal": "taj mahal",
        "qutubminar": "qutub minar",
        "goldentemple": "golden temple",
        "charminar": "char minar",
        "victoriamemorial": "victoria memorial",
    }
    corrected = cleaned
    for wrong, right in aliases.items():
        corrected = re.sub(r"\b" + wrong + r"\b", right, corrected, flags=re.I)
    candidates = [cleaned]
    if corrected.lower() != cleaned.lower():
        candidates.append(corrected)

    values = []
    for candidate in candidates:
        # Try natural variants because geocoders rank comma-separated locality
        # phrases differently from plain text. This works for arbitrary names,
        # not only the small alias list above.
        variants = [candidate]
        words = candidate.split()
        if len(words) >= 2:
            variants.append(", ".join(words))
            variants.append(" ".join(words[1:] + words[:1]))
        for variant in variants:
            if city_context and city_context.lower() not in variant.lower():
                values.append("{}, {}".format(variant, city_context))
            values.append(variant if "india" in variant.lower() else "{}, India".format(variant))
        if "janmabhoomi" in candidate.lower():
            alt = re.sub(r"janmabhoomi", "Janmasthan Temple", candidate, flags=re.I)
            if city_context and city_context.lower() not in alt.lower():
                alt = "{}, {}".format(alt, city_context)
            values.append("{}, India".format(alt))
    return list(dict.fromkeys(values))


async def _nominatim(
    client: httpx.AsyncClient, query: str
) -> tuple[float, float, str] | None:
    try:
        response = await client.get(
            NOMINATIM_URL,
            params={
                "q": query,
                "format": "jsonv2",
                "limit": 5,
                "countrycodes": "in",
                "addressdetails": 1,
            },
        )
        if response.status_code in (429, 500, 502, 503, 504):
            return None
        response.raise_for_status()
        results = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not results:
        return None
    # Prefer an explicitly India result, while Nominatim's countrycodes filter
    # already restricts results to India.
    for item in results:
        try:
            return (
                float(item["lon"]),
                float(item["lat"]),
                str(item.get("display_name") or query),
            )
        except (KeyError, TypeError, ValueError):
            continue
    return None


async def _photon(
    client: httpx.AsyncClient, query: str
) -> tuple[float, float, str] | None:
    try:
        response = await client.get(
            PHOTON_URL,
            params={"q": query, "limit": 5, "lang": "en", "bbox": INDIA_BBOX},
        )
        response.raise_for_status()
        features = response.json().get("features", [])
    except (httpx.HTTPError, ValueError):
        return None

    for feature in features:
        props = feature.get("properties") or {}
        country = str(props.get("country", "")).lower()
        if country and country not in {"india", "भारत"}:
            continue
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        try:
            lon, lat = float(coords[0]), float(coords[1])
        except (TypeError, ValueError):
            continue
        label = ", ".join(
            str(props[k]) for k in ("name", "street", "district", "city", "state")
            if props.get(k)
        ) or query
        return lon, lat, label
    return None


async def _geocode(
    client: httpx.AsyncClient, place: str, city_context: str | None = None
) -> tuple[float, float, str]:
    cleaned = _clean_place(place)
    if len(cleaned) < 3:
        raise RouteLookupError("Enter a more complete place name.")

    queries = _queries(cleaned, city_context)
    # Nominatim primary: sequential requests, with a delay between queries to
    # respect its public-service rate limit.
    for index, query in enumerate(queries):
        if index:
            await asyncio.sleep(1.1)
        match = await _nominatim(client, query)
        if match:
            return match

    # Photon fallback: its fuzzy matching can recover misspelled names that
    # Nominatim does not recognise. Try the original, corrected, reordered and
    # locality-separated variants, all constrained to India's bounding box.
    for query in queries:
        match = await _photon(client, query)
        if match:
            return match

    raise RouteLookupError(
        'Could not match "{}" to a place in India. Try adding its city, area, or PIN code.'.format(cleaned)
    )


async def get_route(
    origin: str, destination: str, city_context: str | None = None
) -> dict:
    async with httpx.AsyncClient(
        headers=HEADERS, timeout=TIMEOUT, follow_redirects=True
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
            raise RouteLookupError(
                "The road-route service is temporarily unavailable. Please try again shortly."
            ) from exc

    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise RouteLookupError(
            "No drivable road route was found between these matched places."
        )

    best = payload["routes"][0]
    return {
        "distance_km": round(float(best["distance"]) / 1000, 2),
        "estimated_duration_minutes": round(float(best["duration"]) / 60),
        "route_provider": "OpenStreetMap data via OSRM",
        "matched_origin": start[2],
        "matched_destination": end[2],
        "origin_corrected": start[2].lower() != cleaned_lower(origin),
        "destination_corrected": end[2].lower() != cleaned_lower(destination),
        "origin_coordinates": {"latitude": start[1], "longitude": start[0]},
        "destination_coordinates": {"latitude": end[1], "longitude": end[0]},
    }


def cleaned_lower(value: str) -> str:
    return _clean_place(value).lower()
