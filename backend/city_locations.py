"""City-first location catalog backed by India-restricted OpenStreetMap data.

City names are resolved with Nominatim. Named places inside the selected city's
administrative boundary (or its geocoded bounding box when no boundary relation
is available) are loaded from Overpass. Results are provider data, not a claim
that every address or POI in a city is present.
"""
import re
import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
HEADERS = {"User-Agent": "FairFareIndia/0.5 (educational route lookup prototype)"}
INDIA_BBOX = (68.1, 6.5, 97.4, 35.7)

# Reliable starter catalogue for commonly requested Indian cities. This keeps
# core city selection independent of third-party geocoder uptime/rate limits.
# Coordinates are city-centre reference points; neighbourhoods are loaded
# separately by list_city_locations().
CORE_CITIES = [
    ("Delhi", "Delhi", 28.6139, 77.2090),
    ("Mumbai", "Maharashtra", 19.0760, 72.8777),
    ("New Delhi", "Delhi", 28.6139, 77.2090),
    ("Agra", "Uttar Pradesh", 27.1767, 78.0081),
    ("Mathura", "Uttar Pradesh", 27.4924, 77.6737),
    ("Greater Noida", "Uttar Pradesh", 28.4744, 77.5040),
    ("Noida", "Uttar Pradesh", 28.5355, 77.3910),
    ("Indore", "Madhya Pradesh", 22.7196, 75.8577),
    ("Jaipur", "Rajasthan", 26.9124, 75.7873),
    ("Lucknow", "Uttar Pradesh", 26.8467, 80.9462),
    ("Varanasi", "Uttar Pradesh", 25.3176, 82.9739),
    ("Bhopal", "Madhya Pradesh", 23.2599, 77.4126),
    ("Pune", "Maharashtra", 18.5204, 73.8567),
    ("Bengaluru", "Karnataka", 12.9716, 77.5946),
    ("Hyderabad", "Telangana", 17.3850, 78.4867),
    ("Chennai", "Tamil Nadu", 13.0827, 80.2707),
    ("Kolkata", "West Bengal", 22.5726, 88.3639),
    ("Ahmedabad", "Gujarat", 23.0225, 72.5714),
    ("Surat", "Gujarat", 21.1702, 72.8311),
    ("Chandigarh", "Chandigarh", 30.7333, 76.7794),
    ("Gurugram", "Haryana", 28.4595, 77.0266),
    ("Faridabad", "Haryana", 28.4089, 77.3178),
    ("Amritsar", "Punjab", 31.6340, 74.8723),
    ("Dehradun", "Uttarakhand", 30.3165, 78.0322),
]
LOCATION_TAGS = (
    "amenity", "shop", "tourism", "leisure", "public_transport", "railway",
    "highway", "place", "historic", "aeroway", "office", "healthcare",
    "education", "man_made",
)



async def _overpass_query(client: httpx.AsyncClient, query: str) -> dict:
    """Try independent public Overpass instances for any selected Indian city."""
    last_error = None
    for endpoint in OVERPASS_URLS:
        try:
            response = await client.post(endpoint, data={"data": query})
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and isinstance(payload.get("elements"), list):
                return payload
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            last_error = exc
    raise httpx.HTTPError("All public Overpass instances failed") from last_error


async def _resolve_city_fallback(client: httpx.AsyncClient, city: str) -> dict | None:
    """Resolve a city via Photon or the built-in city-centre index."""
    query = city.split(",")[0].strip()
    try:
        response = await client.get("https://photon.komoot.io/api/", params={
            "q": query, "limit": 10, "lang": "en",
            "bbox": "68.1,6.5,97.4,35.7",
        })
        response.raise_for_status()
        for feature in response.json().get("features", []):
            props = feature.get("properties") or {}
            coords = (feature.get("geometry") or {}).get("coordinates") or []
            if len(coords) < 2 or (props.get("country") or "").casefold() not in {"india", "भारत"}:
                continue
            if str(props.get("osm_value") or "").casefold() not in {"city", "town", "village", "municipality"}:
                continue
            return {
                "lat": coords[1], "lon": coords[0],
                "address": {"city": props.get("city") or props.get("name") or query,
                            "state": props.get("state") or ""},
            }
    except (httpx.HTTPError, ValueError, TypeError):
        pass
    normalized = re.sub(r"[^a-z0-9]", "", query.casefold())
    for name, state, lat, lon in CORE_CITIES:
        if re.sub(r"[^a-z0-9]", "", name.casefold()) == normalized:
            return {"lat": lat, "lon": lon, "address": {"city": name, "state": state}}
    return None


def _in_india(lat: float, lon: float) -> bool:
    west, south, east, north = INDIA_BBOX
    return south <= lat <= north and west <= lon <= east


def _city_name(address: dict, fallback: str) -> str:
    for key in ("city", "town", "municipality", "village", "county", "state_district"):
        if address.get(key):
            return str(address[key])
    return fallback.split(",")[0].strip()


async def search_cities(query: str) -> list[dict]:
    """Use Photon fuzzy search for city names without querying Nominatim per keystroke."""
    query = query.strip()
    if len(query) < 2:
        return []
    normalized_query = re.sub(r"[^a-z0-9]", "", query.casefold())
    core_matches = []
    for name, state, lat, lon in CORE_CITIES:
        normalized_name = re.sub(r"[^a-z0-9]", "", name.casefold())
        if normalized_name.startswith(normalized_query):
            core_matches.append({
                "name": name,
                "state": state,
                "label": "{}, {}, India".format(name, state),
                "display_name": "{}, {}, India".format(name, state),
                "lat": lat,
                "lon": lon,
                "osm_type": None,
                "osm_id": None,
            })
    if core_matches:
        return core_matches
    timeout = httpx.Timeout(12.0, connect=5.0)
    async with httpx.AsyncClient(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
        try:
            response = await client.get("https://photon.komoot.io/api/", params={
                "q": query, "limit": 20, "lang": "en",
                "bbox": "68.1,6.5,97.4,35.7",
            })
            response.raise_for_status()
            features = response.json().get("features", [])
        except (httpx.HTTPError, ValueError, TypeError):
            # Continue to the Nominatim fallback below. A Photon outage must not
            # make every city appear unavailable in the city selector.
            features = []
    output, seen = [], set()
    for feature in features if isinstance(features, list) else []:
        props = feature.get("properties") or {}
        country = str(props.get("country") or "").strip().casefold()
        if country and country not in {"india", "भारत"}:
            continue
        place_type = str(props.get("osm_value") or "").casefold()
        if place_type not in {"city", "town", "village", "municipality", "hamlet"}:
            continue
        name = str(props.get("name") or "").strip()
        if not name:
            continue
        state = str(props.get("state") or "")
        label = ", ".join(part for part in (name, state, "India") if part)
        key = re.sub(r"[^a-z0-9]", "", label.casefold())
        if key in seen:
            continue
        seen.add(key)
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        lon, lat = (coords[0], coords[1]) if len(coords) >= 2 else (None, None)
        output.append({
            "name": name, "state": state, "label": label,
            "display_name": label, "lat": lat, "lon": lon,
            "osm_type": props.get("osm_type"), "osm_id": props.get("osm_id"),
        })
    # Photon can omit major administrative cities such as Delhi or return only
    # nearby place names. Ask Nominatim for an exact Indian locality match before
    # deciding that the city does not exist.
    exact_query = re.sub(r"[^a-z0-9]", "", query.casefold())
    has_exact_match = any(
        re.sub(r"[^a-z0-9]", "", item["name"].casefold()) == exact_query
        for item in output
    )
    if not has_exact_match:
        async with httpx.AsyncClient(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
            try:
                response = await client.get(NOMINATIM_URL, params={
                    "q": query, "format": "jsonv2", "addressdetails": 1,
                    "countrycodes": "in", "limit": 10,
                })
                response.raise_for_status()
                records = response.json()
            except (httpx.HTTPError, ValueError, TypeError):
                records = []

        for item in records if isinstance(records, list) else []:
            address = item.get("address") or {}
            try:
                lat, lon = float(item["lat"]), float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not _in_india(lat, lon):
                continue

            item_name = str(item.get("name") or "").strip()
            locality_values = [
                str(address.get(key) or "").strip()
                for key in ("city", "town", "municipality", "village", "state_district")
            ]
            exact_names = [item_name, *locality_values]
            if not any(
                re.sub(r"[^a-z0-9]", "", name.casefold()) == exact_query
                for name in exact_names if name
            ):
                continue

            name = item_name or next(
                (value for value in locality_values if value), query
            )
            state = str(address.get("state") or "")
            label = ", ".join(part for part in (name, state, "India") if part)
            key = re.sub(r"[^a-z0-9]", "", label.casefold())
            if key in seen:
                continue
            seen.add(key)
            output.append({
                "name": name, "state": state, "label": label,
                "display_name": label, "lat": lat, "lon": lon,
                "osm_type": item.get("osm_type"), "osm_id": item.get("osm_id"),
            })

    if output:
        # Prefer an exact city-name match over similarly named nearby places.
        output.sort(key=lambda item: (
            re.sub(r"[^a-z0-9]", "", item["name"].casefold()) != exact_query,
            item["name"].casefold(),
            item["state"].casefold(),
        ))
        return output

    # If the user entered a state rather than a city, return cities/towns
    # contained by that state so they can choose the actual journey city.
    async with httpx.AsyncClient(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
        try:
            state_response = await client.get(NOMINATIM_URL, params={
                "q": query, "format": "jsonv2", "addressdetails": 1,
                "countrycodes": "in", "featuretype": "state", "limit": 3,
            })
            state_response.raise_for_status()
            state_records = state_response.json()
        except (httpx.HTTPError, ValueError):
            return []
        state = next((
            item for item in (state_records if isinstance(state_records, list) else [])
            if item.get("osm_type") == "relation"
            and str(item.get("osm_id", "")).isdigit()
            and _in_india(float(item.get("lat", 0)), float(item.get("lon", 0)))
        ), None)
        if state is None:
            return []
        area_id = 3600000000 + int(state["osm_id"])
        overpass_query = (
            "[out:json][timeout:25];"
            "area({})->.stateArea;"
            "nwr[place~\"^(city|town|village|municipality)$\"](area.stateArea);"
            "out center tags 500;"
        ).format(area_id)
        try:
            response = await client.post(OVERPASS_URL, data={"data": overpass_query})
            response.raise_for_status()
            elements = response.json().get("elements", [])
        except (httpx.HTTPError, ValueError, TypeError):
            return []

    state_name = str((state.get("address") or {}).get("state") or query).strip()
    state_results, state_seen = [], set()
    for element in elements:
        tags = element.get("tags") or {}
        name = str(tags.get("name") or "").strip()
        if not name:
            continue
        key = re.sub(r"[^a-z0-9]", "", name.casefold())
        if key in state_seen:
            continue
        state_seen.add(key)
        center = element.get("center") or {}
        lat = element.get("lat", center.get("lat"))
        lon = element.get("lon", center.get("lon"))
        if lat is None or lon is None:
            continue
        state_results.append({
            "name": name, "state": state_name,
            "label": "{}, {}, India".format(name, state_name),
            "display_name": "{}, {}, India".format(name, state_name),
            "lat": lat, "lon": lon,
            "osm_type": element.get("type"), "osm_id": element.get("id"),
        })
    state_results.sort(key=lambda item: item["name"].casefold())
    return state_results[:200]


def _offline_city_locations(city: str) -> dict | None:
    """Return a clearly labelled city-centre fallback when OSM is unavailable."""
    requested = re.sub(r"[^a-z0-9]", "", city.split(",")[0].casefold())
    match = next(
        (item for item in CORE_CITIES
         if re.sub(r"[^a-z0-9]", "", item[0].casefold()) == requested),
        None,
    )
    if match is None:
        return None
    name, state, lat, lon = match
    delhi_places = [
        ("India Gate", "landmark", 28.6129, 77.2295),
        ("Red Fort", "historic landmark", 28.6562, 77.2410),
        ("Connaught Place", "commercial area", 28.6315, 77.2167),
        ("New Delhi Railway Station", "railway station", 28.6425, 77.2196),
        ("Hazrat Nizamuddin Railway Station", "railway station", 28.5889, 77.2519),
        ("Kashmere Gate ISBT", "bus terminal", 28.6675, 77.2282),
        ("Indira Gandhi International Airport", "airport", 28.5562, 77.1000),
        ("Qutub Minar", "historic landmark", 28.5245, 77.1855),
        ("Akshardham Temple", "temple", 28.6127, 77.2773),
        ("Lotus Temple", "landmark", 28.5535, 77.2588),
        ("AIIMS Delhi", "hospital", 28.5672, 77.2100),
        ("Anand Vihar ISBT", "bus terminal", 28.6469, 77.3160),
    ]
    greater_noida_places = [
        ("Pari Chowk", "major junction", 28.4652, 77.5080),
        ("India Expo Centre and Mart", "exhibition centre", 28.4630, 77.5000),
        ("Knowledge Park I", "education area", 28.4585, 77.5035),
        ("Knowledge Park II", "education area", 28.4565, 77.4970),
        ("Knowledge Park III", "education area", 28.4525, 77.4890),
        ("Alpha 1 Metro Station", "metro station", 28.4707, 77.5040),
        ("Delta 1 Metro Station", "metro station", 28.4820, 77.5050),
        ("City Park", "public park", 28.4720, 77.5070),
        ("Gaur City Mall", "shopping mall", 28.6080, 77.4350),
        ("Yatharth Super Speciality Hospital Greater Noida", "hospital", 28.4590, 77.4940),
        ("Surajpur Wetland", "nature reserve", 28.5150, 77.4950),
        ("Greater Noida Authority Office", "government office", 28.4740, 77.5030),
    ]
    if name.casefold() == "greater noida":
        locations = [{
            "name": place, "label": "{}, Greater Noida, India".format(place),
            "category": category, "lat": plat, "lon": plon,
            "osm_type": None, "osm_id": None,
        } for place, category, plat, plon in greater_noida_places]
    elif name.casefold() in {"delhi", "new delhi"}:
        locations = [{
            "name": place, "label": "{}, {}, India".format(place, name),
            "category": category, "lat": plat, "lon": plon,
            "osm_type": None, "osm_id": None,
        } for place, category, plat, plon in delhi_places]
    else:
        locations = [{
            "name": "{} city centre".format(name),
            "label": "{}, {}, India (city-centre reference)".format(name, state),
            "category": "city-centre reference", "lat": lat, "lon": lon,
            "osm_type": None, "osm_id": None,
        }]
    return {
        "city": name,
        "locations": locations,
        "count": 1,
        "source": "FairFare offline city catalogue",
        "coverage_note": "Offline reference places are shown; coverage is limited and not every locality is included.",
    }


async def list_city_locations(city: str) -> dict:
    city = city.strip()
    if len(city) < 2:
        return {"city": city, "locations": [], "count": 0, "source": "OpenStreetMap"}
    timeout = httpx.Timeout(35.0, connect=8.0)
    async with httpx.AsyncClient(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
        try:
            response = await client.get(NOMINATIM_URL, params={
                "q": city, "format": "jsonv2", "addressdetails": 1,
                "countrycodes": "in", "limit": 5,
            })
            response.raise_for_status()
            records = response.json()
        except (httpx.HTTPError, ValueError):
            selected = await _resolve_city_fallback(client, city)
            if selected is None:
                return _offline_city_locations(city) or {
                    "city": city, "locations": [], "count": 0,
                    "source": "FairFare offline catalogue",
                    "error": "City lookup services are unavailable for this city.",
                }
            selected["osm_type"] = None
            selected["osm_id"] = None
            selected["boundingbox"] = []
        else:
            if selected is None:
            for item in records if isinstance(records, list) else []:
            address = item.get("address") or {}
            try:
                lat, lon = float(item["lat"]), float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
                if _in_india(lat, lon):
                    selected = item
                    break
        if selected is None:
            selected = await _resolve_city_fallback(client, city)
        if selected is None:
            return _offline_city_locations(city) or {
                "city": city, "locations": [], "count": 0,
                "source": "FairFare offline catalogue",
                "error": "City lookup services are unavailable for this city.",
            }

        bbox = selected.get("boundingbox") or []
        query_area = ""
        osm_type, osm_id = selected.get("osm_type"), selected.get("osm_id")
        if osm_type == "relation" and str(osm_id).isdigit():
            query_area = "area({})->.searchArea;".format(3600000000 + int(osm_id))
            selector = "(nwr[\"name\"](area.searchArea););"
        else:
            try:
                south, north, west, east = map(float, bbox)
                # Avoid accidentally querying an entire state/district-sized bbox.
                if north - south > 1.0 or east - west > 1.0:
                    raise ValueError("City boundary is too broad")
                selector = "(nwr[\"name\"]({},{},{},{}););".format(south, west, north, east)
            except (TypeError, ValueError):
                lat, lon = float(selected["lat"]), float(selected["lon"])
                selector = "(nwr[\"name\"](around:12000,{},{}););".format(lat, lon)

        query = "[out:json][timeout:30];{}{}out center tags 1000;".format(query_area, selector)
        try:
            overpass = await _overpass_query(client, query)
            overpass.raise_for_status()
            payload = overpass.json()
        except (httpx.HTTPError, ValueError):
            # Boundary-wide Overpass queries can time out on busy public
            # instances. Retry with a smaller radius around the city centre.
            try:
                center_lat, center_lon = float(selected["lat"]), float(selected["lon"])
                fallback_query = (
                    '[out:json][timeout:20];'
                    '(nwr["name"](around:10000,{},{}););'
                    'out center tags 500;'
                ).format(center_lat, center_lon)
                fallback_response = await _overpass_query(client, fallback_query)
                fallback_response.raise_for_status()
                payload = fallback_response.json()
            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                return _offline_city_locations(city) or {
                    "city": city, "locations": [], "count": 0,
                    "source": "FairFare offline catalogue",
                    "error": "OpenStreetMap is unavailable and this city has no offline reference point yet.",
                }

    locations, seen = [], set()
    for element in payload.get("elements", []):
        tags = element.get("tags") or {}
        name = str(tags.get("name") or "").strip()
        if not name:
            continue
        category = next((key for key in LOCATION_TAGS if tags.get(key)), "place")
        category_value = str(tags.get(category) or category).replace("_", " ")
        address_parts = [name]
        for key in ("addr:suburb", "addr:city", "addr:district"):
            value = str(tags.get(key) or "").strip()
            if value and value.casefold() not in {part.casefold() for part in address_parts}:
                address_parts.append(value)
        city_name = _city_name(selected.get("address") or {}, city)
        state_name = str((selected.get("address") or {}).get("state") or "")
        for suffix in (city_name, state_name):
            if suffix and suffix.casefold() not in {part.casefold() for part in address_parts}:
                address_parts.append(suffix)
        label = ", ".join(address_parts)
        identity = re.sub(r"[^a-z0-9]", "", label.casefold())
        if identity in seen:
            continue
        seen.add(identity)
        center = element.get("center") or {}
        lat, lon = element.get("lat", center.get("lat")), element.get("lon", center.get("lon"))
        locations.append({
            "name": name, "label": label, "category": category_value,
            "lat": lat, "lon": lon, "osm_type": element.get("type"),
            "osm_id": element.get("id"),
        })
    # Nominatim can return a city record whose administrative boundary has
    # incomplete POI coverage. Retry around its centre so the selectors do not
    # remain empty when nearby named OSM places are available.
    if not locations:
        try:
            center_lat, center_lon = float(selected["lat"]), float(selected["lon"])
            fallback_query = (
                '[out:json][timeout:25];'
                '(nwr["name"](around:15000,{},{}););'
                'out center tags 700;'
            ).format(center_lat, center_lon)
            fallback_response = await _overpass_query(client, fallback_query)
            fallback_response.raise_for_status()
            fallback_payload = fallback_response.json()
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            fallback_payload = {"elements": []}

        for element in fallback_payload.get("elements", []):
            tags = element.get("tags") or {}
            name = str(tags.get("name") or "").strip()
            if not name:
                continue
            category = next((key for key in LOCATION_TAGS if tags.get(key)), "place")
            category_value = str(tags.get(category) or category).replace("_", " ")
            identity = re.sub(r"[^a-z0-9]", "", name.casefold())
            if identity in seen:
                continue
            seen.add(identity)
            center = element.get("center") or {}
            lat = element.get("lat", center.get("lat"))
            lon = element.get("lon", center.get("lon"))
            locations.append({
                "name": name,
                "label": "{}, {}, {}".format(name, _city_name(selected.get("address") or {}, city), (selected.get("address") or {}).get("state", "")),
                "category": category_value,
                "lat": lat,
                "lon": lon,
                "osm_type": element.get("type"),
                "osm_id": element.get("id"),
            })

    locations.sort(key=lambda item: (item["name"].casefold(), item["category"]))
    return {
        "city": _city_name(selected.get("address") or {}, city),
        "state": (selected.get("address") or {}).get("state", ""),
        "locations": locations,
        "count": len(locations),
        "source": "OpenStreetMap",
        "coverage_note": "Locations are sourced from mapped OpenStreetMap places. Some addresses and businesses may not be listed.",
    }
