"""India-focused place lookup and route distance using OpenStreetMap services.

Nominatim is the primary geocoder because the earlier FairFare route flow used it
successfully. Photon is a fallback for typo-tolerant matching. Public endpoints
have usage limits and no uptime guarantee; sustained production use needs a
hosted/self-managed provider.
"""

import asyncio
import difflib
import os
import re
from datetime import datetime, timezone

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


# A conservative vocabulary of common Indian location words and landmarks.
# Unknown proper nouns are left untouched; Photon still gets the original text.
_LOCATION_WORDS = {
    "airport", "bus", "central", "chowk", "circle", "colony", "crossing",
    "bypass", "district", "expressway", "highway", "locality", "municipal",
    "panchayat", "tehsil", "taluka", "village", "town", "block", "sector",
    "industrial", "estate", "phase", "extension", "enclave", "residency",
    "darbar", "gate", "ghat", "hospital", "junction", "mandir", "market",
    "masjid", "mahal", "mandir", "metro", "nagar", "palace", "park",
    "railway", "road", "school", "station", "street", "temple", "terminal",
    "university", "vihar", "fort", "minar", "gurudwara", "gurudwara",
    "agra", "ahmedabad", "amritsar", "ayodhya", "bhopal", "chennai",
    "delhi", "hyderabad", "jaipur", "kanpur", "kolkata", "lucknow",
    "mathura", "mumbai", "nagpur", "patna", "pune", "surat", "varanasi",
    "vrindavan", "indore", "bengaluru", "bangalore", "goa", "noida",
    "gurgaon", "gurugram", "chandigarh", "jodhpur", "udaipur", "rishikesh",
    "haridwar", "shimla", "srinagar", "kochi", "thiruvananthapuram",
    # States and union territories: preserve these names during fuzzy correction.
    "andhra", "pradesh", "arunachal", "assam", "bihar", "chhattisgarh",
    "chattisgarh", "gujarat", "haryana", "himachal", "jharkhand", "karnataka",
    "kerala", "madhya", "maharashtra", "manipur", "meghalaya", "mizoram",
    "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim",
    "tamil", "nadu", "telangana", "tripura", "uttar", "uttarakhand",
    "uttaranchal", "west", "bengal", "andaman", "nicobar", "chandigarh",
    "dadra", "nagar", "haveli", "daman", "diu", "delhi", "ladakh",
    "lakshadweep", "puducherry", "pondicherry",
    # Additional major Indian cities and regional centres.
    "ajmer", "aligarh", "allahabad", "prayagraj", "ambala", "anand",
    "asansol", "bareilly", "belgaum", "belagavi", "berhampur", "bhilai",
    "bhubaneswar", "bikaner", "bilaspur", "bokaro", "coimbatore", "cuttack",
    "dehradun", "dhanbad", "durgapur", "erode", "faridabad", "firozabad",
    "ghaziabad", "gorakhpur", "guntur", "gwalior", "hisar", "hubli", "imphal",
    "jabalpur", "jalgaon", "jalandhar", "jamnagar", "jamshedpur", "jhansi",
    "kakinada", "kannur", "karnal", "khammam", "kolhapur", "kollam", "kota",
    "kottayam", "kurnool", "ludhiana", "madurai", "mangalore", "mangaluru",
    "meerut", "moradabad", "mysore", "mysuru", "muzaffarpur", "nellore",
    "nashik", "panaji", "panchkula", "ranchi", "rohtak", "rourkela",
    "saharanpur", "salem", "sangli", "siliguri", "solapur", "thanjavur",
    "thrissur", "tiruchirappalli", "trichy", "tirunelveli", "udaipur",
    "ujjain", "vadodara", "vapi", "vijayawada", "visakhapatnam", "vizag",
    "warangal", "itanagar", "kohima", "aizawl", "gangtok", "agartala",
    "shillong", "dispur", "raipur", "rourkela", "sambalpur", "tirupati",
}
_PHRASE_ALIASES = {
    # Common speech/transliteration typos for the Mathura pilgrimage landmark.
    "shikrishnjanambhoomi": "Shri Krishna Janmabhoomi",
    "shrikrishnjanambhoomi": "Shri Krishna Janmabhoomi",
    "shrikrishnajanambhoomi": "Shri Krishna Janmabhoomi",
    "shrikrishnajanmabhoomi": "Shri Krishna Janmabhoomi",
    "shrikrishnajanmasthan": "Shri Krishna Janmasthan Temple",
    "krishnjanambhoomi": "Krishna Janmabhoomi",
    "krishnajanambhoomi": "Krishna Janmabhoomi",
    "krishanjanambhumi": "Krishna Janmabhoomi",
    "krishan janam bhumi": "Shri Krishna Janmabhoomi",
}
_JOINED_ALIASES = {
    "redfort": "red fort",
    "indiagate": "india gate",
    "tajmahal": "taj mahal",
    "qutubminar": "qutub minar",
    "goldentemple": "golden temple",
    "victoriamemorial": "victoria memorial",
    "krishnajanmabhoomi": "krishna janmabhoomi",
}


def _spell_correct_words(place: str) -> str:
    corrected = []
    for token in place.split():
        # Preserve punctuation around each token while comparing its letters.
        match = re.fullmatch(r"([^A-Za-z]*)([A-Za-z]+)([^A-Za-z]*)", token)
        if not match:
            corrected.append(token)
            continue
        prefix, word, suffix = match.groups()
        lowered = word.lower()
        # Expand joined landmark names even when followed by a city, e.g.
        # "Redfort Delhi" -> "red fort Delhi".
        if lowered in _JOINED_ALIASES:
            corrected.append(prefix + _JOINED_ALIASES[lowered] + suffix)
            continue
        if len(word) < 4 or lowered in _LOCATION_WORDS:
            corrected.append(token)
            continue
        choices = difflib.get_close_matches(
            lowered, _LOCATION_WORDS, n=1, cutoff=0.86
        )
        replacement = choices[0] if choices else word
        if word.isupper():
            replacement = replacement.upper()
        elif word[:1].isupper():
            replacement = replacement.capitalize()
        corrected.append(prefix + replacement + suffix)
    return " ".join(corrected)


def _queries(place: str, city_context: str | None) -> list[str]:
    cleaned = _clean_place(place)
    compact = re.sub(r"[^A-Za-z0-9]", "", cleaned).lower()
    candidates = [cleaned]
    # Correct common multi-word landmark misspellings as a phrase before
    # token-level correction (e.g. "shi krishn janambhoomi").
    if compact in _PHRASE_ALIASES:
        candidates.append(_PHRASE_ALIASES[compact])

    # Fix known joined landmark names and safely correct likely misspellings
    # of common geographic/POI words while retaining the user's original.
    if compact in _JOINED_ALIASES:
        candidates.append(_JOINED_ALIASES[compact])
    corrected_words = _spell_correct_words(cleaned)
    if corrected_words.lower() != cleaned.lower():
        candidates.append(corrected_words)

    values = []
    for candidate in candidates:
        variants = [candidate]
        words = candidate.split()
        if len(words) >= 2:
            variants.append(", ".join(words))
        for variant in variants:
            if city_context and city_context.lower() not in variant.lower():
                values.append("{}, {}".format(variant, city_context))
            values.append(
                variant if "india" in variant.lower()
                else "{}, India".format(variant)
            )
        if "janmabhoomi" in candidate.lower():
            alt = re.sub(
                r"janmabhoomi", "Janmasthan Temple", candidate, flags=re.I
            )
            if city_context and city_context.lower() not in alt.lower():
                alt = "{}, {}".format(alt, city_context)
            values.append("{}, India".format(alt))
    return list(dict.fromkeys(values))

async def _tomtom_search(
    client: httpx.AsyncClient, query: str, limit: int = 5, typeahead: bool = False
) -> list[dict]:
    """India-restricted fuzzy search using the configured TomTom API key."""
    key = os.getenv("TOMTOM_API_KEY", "").strip()
    if not key or not query.strip():
        return []
    try:
        response = await client.get(
            "https://api.tomtom.com/search/2/search/{}.json".format(query.strip()),
            params={
                "key": key,
                "countrySet": "IN",
                "limit": limit,
                "language": "en-IN",
                "typeahead": str(typeahead).lower(),
                "minFuzzyLevel": 1,
                "maxFuzzyLevel": 4,
                "idxSet": "POI,PAD,Str,Xstr,Geo,Addr",
            },
        )
        response.raise_for_status()
        return response.json().get("results", [])
    except (httpx.HTTPError, ValueError):
        return []


def _tomtom_result_location(item: dict, fallback: str = ""):
    position = item.get("position") or {}
    address = item.get("address") or {}
    try:
        lat, lon = float(position["lat"]), float(position["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    label = (
        (item.get("poi") or {}).get("name")
        or address.get("freeformAddress")
        or fallback
    )
    detail = address.get("freeformAddress")
    if detail and detail.lower() not in str(label).lower():
        label = "{}, {}".format(label, detail)
    return lon, lat, str(label)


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

    # TomTom fuzzy search is the primary typo-tolerant provider when configured.
    tomtom_queries = [cleaned]
    if city_context and city_context.lower() not in cleaned.lower():
        tomtom_queries.insert(0, "{}, {}".format(cleaned, city_context))
    for query in tomtom_queries:
        for item in await _tomtom_search(client, query, limit=5):
            match = _tomtom_result_location(item, query)
            if match:
                return match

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


def _in_india_coords(lat: float, lon: float) -> bool:
    return 6.5 <= lat <= 35.7 and 68.1 <= lon <= 97.4


async def get_route(
    origin: str, destination: str, city_context: str | None = None,
    origin_coordinates: dict | None = None, destination_coordinates: dict | None = None
) -> dict:
    async with httpx.AsyncClient(
        headers=HEADERS, timeout=TIMEOUT, follow_redirects=True
    ) as client:
        if origin_coordinates and destination_coordinates:
            try:
                start_lat, start_lon = float(origin_coordinates["latitude"]), float(origin_coordinates["longitude"])
                end_lat, end_lon = float(destination_coordinates["latitude"]), float(destination_coordinates["longitude"])
                if not (_in_india_coords(start_lat, start_lon) and _in_india_coords(end_lat, end_lon)):
                    raise ValueError("Coordinates outside India")
                start, end = (start_lon, start_lat, origin), (end_lon, end_lat, destination)
            except (KeyError, TypeError, ValueError) as exc:
                raise RouteLookupError("The selected locations have invalid coordinates. Please select them again.") from exc
        else:
            start = await _geocode(client, origin, city_context)
            end = await _geocode(client, destination, city_context)
        tomtom_key = os.getenv("TOMTOM_API_KEY", "").strip()
        if tomtom_key:
            tomtom_locations = "{},{}:{},{}".format(
                start[1], start[0], end[1], end[0]
            )
            try:
                traffic_response = await client.get(
                    "https://api.tomtom.com/routing/1/calculateRoute/{}/json".format(
                        tomtom_locations
                    ),
                    params={
                        "key": tomtom_key,
                        "traffic": "true",
                        "computeTravelTimeFor": "all",
                        "sectionType": "traffic",
                        "travelMode": "car",
                        "routeType": "fastest",
                    },
                )
                traffic_response.raise_for_status()
                traffic_payload = traffic_response.json()
                traffic_routes = traffic_payload.get("routes") or []
                if traffic_routes:
                    summary = traffic_routes[0].get("summary") or {}
                    live_seconds = summary.get("liveTrafficIncidentsTravelTimeInSeconds")
                    # Only claim live traffic when TomTom explicitly returns
                    # its real-time speed-based travel-time field.
                    travel_seconds = live_seconds
                    distance_meters = summary.get("lengthInMeters")
                    if travel_seconds and distance_meters:
                        no_traffic_seconds = summary.get("noTrafficTravelTimeInSeconds")
                        delay_seconds = (
                            max(0, int(live_seconds) - int(no_traffic_seconds))
                            if live_seconds is not None and no_traffic_seconds is not None
                            else summary.get("trafficDelayInSeconds")
                        )
                        return {
                            "distance_km": round(float(distance_meters) / 1000, 2),
                            "estimated_duration_minutes": round(float(travel_seconds) / 60),
                            "route_provider": "TomTom Routing API",
                            "traffic_status": "live",
                            "traffic_delay_minutes": (
                                round(float(delay_seconds) / 60, 1)
                                if delay_seconds is not None else None
                            ),
                            "traffic_updated_at": datetime.now(timezone.utc).isoformat(),
                            "matched_origin": start[2],
                            "matched_destination": end[2],
                            "origin_corrected": start[2].lower() != cleaned_lower(origin),
                            "destination_corrected": end[2].lower() != cleaned_lower(destination),
                            "origin_coordinates": {"latitude": start[1], "longitude": start[0]},
                            "destination_coordinates": {"latitude": end[1], "longitude": end[0]},
                            "route_geometry": [
                                [float(point["longitude"]), float(point["latitude"])]
                                for leg in (traffic_routes[0].get("legs") or [])
                                for point in (leg.get("points") or [])
                                if point.get("longitude") is not None and point.get("latitude") is not None
                            ],
                        }
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                # Keep route search available if the live-traffic provider is unavailable.
                pass

        coordinates = "{},{};{},{}".format(start[0], start[1], end[0], end[1])
        try:
            response = await client.get(
                "{}/{}".format(OSRM_URL, coordinates),
                params={"overview": "full", "geometries": "geojson", "steps": "false"},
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
        "traffic_status": "not_available",
        "traffic_delay_minutes": None,
        "traffic_updated_at": None,
        "matched_origin": start[2],
        "matched_destination": end[2],
        "origin_corrected": start[2].lower() != cleaned_lower(origin),
        "destination_corrected": end[2].lower() != cleaned_lower(destination),
        "origin_coordinates": {"latitude": start[1], "longitude": start[0]},
        "destination_coordinates": {"latitude": end[1], "longitude": end[0]},
        "route_geometry": best.get("geometry", {}).get("coordinates", []),
    }


def cleaned_lower(value: str) -> str:
    return _clean_place(value).lower()


def _likely_typo_correction(query: str, candidate_name: str) -> str | None:
    """Infer a possible correction from a geocoder's ranked place name."""
    query_tokens = re.findall(r"[a-z0-9]+", query.lower())
    candidate_tokens = re.findall(r"[a-z0-9]+", candidate_name.lower())
    if not query_tokens or not candidate_tokens:
        return None
    generic = {
        "near", "the", "at", "in", "to", "and", "of", "road", "street",
        "area", "city", "india", "junction", "station", "railway", "bus",
        "stand", "market", "temple", "mandir", "sector", "phase",
    }
    meaningful = [token for token in query_tokens if len(token) >= 4 and token not in generic]
    if not meaningful:
        return None
    scores = [
        max(difflib.SequenceMatcher(None, token, candidate).ratio()
            for candidate in candidate_tokens)
        for token in meaningful
    ]
    if min(scores) < 0.78 or sum(scores) / len(scores) < 0.84:
        return None
    if all(score >= 0.98 for score in scores):
        return None
    return candidate_name


async def _nominatim_suggestions(
    client: httpx.AsyncClient, query: str, limit: int = 8
) -> list[dict]:
    """Return India-only autocomplete results from Nominatim."""
    try:
        response = await client.get(
            NOMINATIM_URL,
            params={
                "q": query,
                "format": "jsonv2",
                "limit": limit,
                "countrycodes": "in",
                "addressdetails": 1,
            },
        )
        response.raise_for_status()
        results = response.json()
    except (httpx.HTTPError, ValueError):
        return []

    suggestions = []
    for item in results if isinstance(results, list) else []:
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        address = item.get("address") or {}
        country = str(address.get("country_code") or "").lower()
        if country and country != "in":
            continue
        label = str(item.get("display_name") or "").strip()
        if not label:
            continue
        suggestions.append({
            "label": label,
            "source": "Nominatim",
            "correction": None,
            "latitude": lat,
            "longitude": lon,
        })
    return suggestions


async def _photon_suggestions(
    client: httpx.AsyncClient, query: str, limit: int = 8
) -> list[dict]:
    """Query Photon fuzzy search and normalize India-only results."""
    try:
        response = await client.get(
            PHOTON_URL,
            params={"q": query, "limit": limit, "lang": "en", "bbox": INDIA_BBOX},
        )
        response.raise_for_status()
        features = response.json().get("features", [])
    except (httpx.HTTPError, ValueError, TypeError):
        return []

    output = []
    for feature in features if isinstance(features, list) else []:
        props = feature.get("properties") or {}
        country = str(props.get("country", "")).strip().lower()
        if country and country not in {"india", "भारत"}:
            continue
        parts = []
        for key in ("name", "street", "district", "city", "state", "postcode"):
            value = props.get(key)
            if value and str(value) not in parts:
                parts.append(str(value))
        label = ", ".join(parts)
        if label:
            output.append({"label": label, "source": "Photon", "correction": None})
    return output


async def _tomtom_suggestions(
    client: httpx.AsyncClient, query: str, limit: int = 8
) -> list[dict]:
    """Query TomTom's fuzzy typeahead when an API key is configured."""
    output = []
    for item in await _tomtom_search(client, query, limit=limit, typeahead=True):
        match = _tomtom_result_location(item, query)
        if match:
            output.append({
                "label": match[2],
                "source": "TomTom",
                "correction": None,
            })
    return output


def _suggestion_queries(query: str) -> list[str]:
    """Build case/spacing/punctuation-insensitive query variants."""
    cleaned = _clean_place(query)
    compact = re.sub(r"[^A-Za-z0-9]", "", cleaned).lower()
    spaced = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    variants = [cleaned]
    if spaced and spaced.lower() != cleaned.lower():
        variants.append(spaced)
    alias = _PHRASE_ALIASES.get(compact) or _PHRASE_ALIASES.get(spaced)
    corrected = _spell_correct_words(cleaned)
    for candidate in (alias, corrected):
        if candidate and candidate.casefold() not in {v.casefold() for v in variants}:
            variants.append(candidate)
    return variants[:3]


async def suggest_places(query: str) -> list[dict]:
    """Search several India-wide geocoders and merge their fuzzy matches.

    Provider calls are independent: a partial or empty response from one
    service must not prevent the other services from returning useful places.
    Nominatim is queried sequentially (one request per user input) to respect
    its public-service usage policy.
    """
    cleaned = _clean_place(query)
    if len(cleaned) < 3:
        return []

    queries = _suggestion_queries(cleaned)
    timeout = httpx.Timeout(12.0, connect=5.0)
    async with httpx.AsyncClient(
        headers=HEADERS, timeout=timeout, follow_redirects=True
    ) as client:
        tasks = []
        # TomTom and Photon support fuzzy matching and can be queried for
        # alternate normalized forms in parallel.
        for candidate in queries:
            tasks.append(_tomtom_suggestions(client, candidate, limit=8))
            tasks.append(_photon_suggestions(client, candidate, limit=8))
        provider_results = await asyncio.gather(*tasks, return_exceptions=True)

        suggestions = []
        seen = set()
        for result in provider_results:
            if isinstance(result, Exception):
                continue
            for item in result:
                label = str(item.get("label") or "").strip()
                key = re.sub(r"[^a-z0-9]", "", label.casefold())
                if not label or key in seen:
                    continue
                seen.add(key)
                suggestions.append(item)

        # Nominatim is a final independent source, even if another provider
        # returned a few results; this avoids a single weak provider hiding
        # better landmark/station matches.
        nominatim_query = queries[0]
        nominatim_results = await _nominatim_suggestions(
            client, nominatim_query, limit=8
        )
        for item in nominatim_results:
            label = str(item.get("label") or "").strip()
            key = re.sub(r"[^a-z0-9]", "", label.casefold())
            if label and key not in seen:
                seen.add(key)
                suggestions.append(item)

    # Put provider-ranked exact/near matches first, then expose the source's
    # best candidate as a correction hint when the typed wording differs.
    correction = None
    for item in suggestions:
        label = item["label"]
        candidate = label.split(",")[0].strip()
        correction = _likely_typo_correction(cleaned, candidate)
        if correction:
            break
    for item in suggestions:
        item["correction"] = correction
    return suggestions
