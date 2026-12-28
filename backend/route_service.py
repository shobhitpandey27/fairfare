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


async def get_route(
    origin: str, destination: str, city_context: str | None = None
) -> dict:
    async with httpx.AsyncClient(
        headers=HEADERS, timeout=TIMEOUT, follow_redirects=True
    ) as client:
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


async def suggest_places(query: str) -> list[dict]:
    """Return India-only place suggestions with provider-driven typo hints."""
    cleaned = _clean_place(query)
    if len(cleaned) < 3:
        return []

    compact = re.sub(r"[^A-Za-z0-9]", "", cleaned).lower()
    spaced = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    known_correction = (
        _PHRASE_ALIASES.get(compact)
        or _PHRASE_ALIASES.get(spaced)
        or _spell_correct_words(cleaned)
    )
    if known_correction and known_correction.lower() == cleaned.lower():
        known_correction = None

    # Search the original wording first: geocoders can fuzzy-match names that
    # are not present in any manually maintained vocabulary.
    search_queries = [cleaned]
    if known_correction and known_correction.lower() != cleaned.lower():
        search_queries.append(known_correction)

    async with httpx.AsyncClient(
        headers=HEADERS,
        timeout=httpx.Timeout(8.0, connect=4.0),
        follow_redirects=True,
    ) as client:
        seen = set()
        suggestions = []
        correction = known_correction

        for search_query in search_queries:
            tomtom_results = await _tomtom_search(
                client, search_query, limit=8, typeahead=True
            )
            for item in tomtom_results:
                match = _tomtom_result_location(item, search_query)
                if not match:
                    continue
                label = match[2]
                if label.lower() in seen:
                    continue
                seen.add(label.lower())
                poi_name = str(
                    (item.get("poi") or {}).get("name") or label.split(",")[0]
                ).strip()
                if correction is None:
                    correction = _likely_typo_correction(cleaned, poi_name)
                suggestions.append({
                    "label": label,
                    "source": "TomTom",
                    "correction": correction,
                })
            if suggestions:
                break

        # Photon is the free fallback when TomTom is unavailable or has no hit.
        if not suggestions:
            for search_query in search_queries:
                try:
                    response = await client.get(
                        PHOTON_URL,
                        params={
                            "q": search_query,
                            "limit": 8,
                            "lang": "en",
                            "bbox": INDIA_BBOX,
                        },
                    )
                    response.raise_for_status()
                    features = response.json().get("features", [])
                except (httpx.HTTPError, ValueError):
                    continue

                for feature in features:
                    props = feature.get("properties") or {}
                    country = str(props.get("country", "")).lower()
                    if country and country not in {"india", "भारत"}:
                        continue
                    parts = []
                    for key in ("name", "street", "district", "city", "state", "postcode"):
                        value = props.get(key)
                        if value and str(value) not in parts:
                            parts.append(str(value))
                    label = ", ".join(parts)
                    if not label or label.lower() in seen:
                        continue
                    seen.add(label.lower())
                    place_name = str(props.get("name") or label.split(",")[0]).strip()
                    if correction is None:
                        correction = _likely_typo_correction(cleaned, place_name)
                    suggestions.append({
                        "label": label,
                        "source": "Photon",
                        "correction": correction,
                    })
                if suggestions:
                    break

        # Nominatim is the final autocomplete fallback. The route endpoint
        # already uses it; autocomplete must use it too so valid places do not
        # disappear merely because TomTom/Photon return no results.
        if not suggestions:
            for search_query in search_queries:
                nominatim_results = await _nominatim_suggestions(
                    client, search_query, limit=8
                )
                for item in nominatim_results:
                    label = item["label"]
                    if label.lower() in seen:
                        continue
                    seen.add(label.lower())
                    place_name = label.split(",")[0].strip()
                    if correction is None:
                        correction = _likely_typo_correction(cleaned, place_name)
                    item["correction"] = correction
                    suggestions.append(item)
                if suggestions:
                    break

        for item in suggestions:
            item["correction"] = correction
        return suggestions
