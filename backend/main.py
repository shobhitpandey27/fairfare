import difflib
import re
import unicodedata
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.city_registry import get_city, list_cities
from backend.city_locations import search_cities, list_city_locations
from backend.route_service import (
    RouteLookupError,
    _PHRASE_ALIASES,
    _spell_correct_words,
    get_route,
    suggest_places,
)

app = FastAPI(
    title="FairFare India API",
    description=(
        "A nationwide-ready prototype for transparent local travel route and fare information. "
        "Routes use TomTom live traffic when configured, with OpenStreetMap routing as a fallback; fare estimates require verified city rules."
    ),
    version="0.5.0",
)

FRONTEND_FILE = Path(__file__).resolve().parent / "static" / "index.html"


class RouteRequest(BaseModel):
    origin: str = Field(min_length=3, max_length=200, description="Indian pickup address or place")
    destination: str = Field(min_length=3, max_length=200, description="Indian destination address or place")
    city_code: str | None = Field(default=None, description="Optional city registry code, e.g. mathura")
    city_context: str | None = Field(default=None, max_length=200, description="Selected Indian city and state for route disambiguation")
    origin_coordinates: dict | None = None
    destination_coordinates: dict | None = None


class FareCheckRequest(BaseModel):
    city_code: str = Field(min_length=2, max_length=80)
    origin: str = Field(min_length=3, max_length=200)
    destination: str = Field(min_length=3, max_length=200)
    vehicle_type: str = Field(pattern=r"^(auto_rickshaw|e_rickshaw|taxi)$")
    quoted_fare: float = Field(gt=0, le=100000)


@app.get("/")
def read_root():
    """Serve the responsive FairFare web interface."""
    return FileResponse(FRONTEND_FILE, media_type="text/html")


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/cities")
def read_cities() -> dict:
    """List cities currently entered in the India-wide registry."""
    return {
        "country": "India",
        "coverage_model": "nationwide_city_registry",
        "cities": list_cities(),
    }


@app.get("/city-search")
async def read_city_search(q: str = Query(min_length=2, max_length=100)) -> dict:
    """Find selectable cities and towns in India."""
    cities = await search_cities(q)
    return {"query": q, "cities": cities}


@app.get("/city-locations")
async def read_city_locations(city: str = Query(min_length=2, max_length=160)) -> dict:
    """List mapped places within a selected Indian city."""
    try:
        return await list_city_locations(city)
    except Exception as exc:
        # Keep provider failures as structured JSON instead of leaking a plain-text 500.
        raise HTTPException(
            status_code=503,
            detail="Location providers are temporarily unavailable. Please retry shortly."
        ) from exc


@app.get("/suggest")
async def read_place_suggestions(q: str = Query(min_length=3, max_length=160)) -> dict:
    """Suggest matching Indian places while the visitor types."""
    suggestions = await suggest_places(q)
    cleaned = re.sub(r"[^A-Za-z0-9]", "", q).lower()
    spaced = re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()
    correction = (
        _PHRASE_ALIASES.get(cleaned)
        or _PHRASE_ALIASES.get(spaced)
        or _spell_correct_words(q)
    )
    if correction.lower() == q.strip().lower():
        correction = None
    if correction is None:
        correction = next(
            (item.get("correction") for item in suggestions if item.get("correction")),
            None,
        )
    return {"query": q, "correction": correction, "suggestions": suggestions}


@app.post("/route")
async def read_route(request: RouteRequest) -> dict:
    """Geocode two Indian places and return an OpenStreetMap driving route."""
    if request.city_code:
        city = get_city(request.city_code)
        if city is None:
            raise HTTPException(status_code=404, detail="City is not in the registry yet.")

    try:
        city_context = (
            "{}, {}".format(city["city"], city["state"])
            if request.city_code
            else request.city_context
        )
        route = await get_route(request.origin, request.destination, city_context, request.origin_coordinates, request.destination_coordinates)
    except RouteLookupError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        # Keep unexpected provider/API errors readable instead of returning a blank 500.
        raise HTTPException(
            status_code=503,
            detail="Location search is temporarily unavailable. Please try again in a moment."
        ) from exc

    return {
        "origin": route["matched_origin"],
        "destination": route["matched_destination"],
        "original_origin": request.origin,
        "original_destination": request.destination,
        **route,
        "fare_estimate": None,
        "fare_message": (
            "Route distance is available, but FairFare does not calculate a fare "
            "until the applicable local vehicle fare rules are verified."
        ),
        "data_notice": (
            "Live traffic-aware journey time is supplied by TomTom when configured. "
            "If live traffic is unavailable, the route falls back to an OpenStreetMap "
            "journey-time estimate."
        ),
    }


def _normalise_place_tokens(value: str) -> list[str]:
    """Normalize a place label into comparable Unicode-safe word tokens."""
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.findall(r"[a-z0-9]+", value.lower())


def _place_matches(geocoder_label: str, reference_name: str) -> bool:
    """Match a known route endpoint against a geocoder's long address label."""
    reference_tokens = _normalise_place_tokens(reference_name)
    if not reference_tokens:
        return False

    # Geocoders return comma-separated address components. Compare each
    # component separately so city/state text cannot hide the actual landmark.
    candidates = [part.strip() for part in geocoder_label.split(",") if part.strip()]
    candidates.append(geocoder_label.strip())

    for candidate in candidates:
        query_tokens = _normalise_place_tokens(candidate)
        if not query_tokens:
            continue
        if " ".join(query_tokens) == " ".join(reference_tokens):
            return True

        # A one-word city name is too ambiguous to identify a route endpoint.
        if min(len(query_tokens), len(reference_tokens)) < 2:
            continue

        # Match the shorter name against the longer one. This accepts harmless
        # provider suffixes such as "Temple" or "Railway Station" without
        # allowing a city-only match to identify a specific landmark.
        shorter, longer = (
            (query_tokens, reference_tokens)
            if len(query_tokens) <= len(reference_tokens)
            else (reference_tokens, query_tokens)
        )
        available = list(longer)
        all_tokens_match = True
        for token in shorter:
            best_index = -1
            best_score = 0.0
            for index, candidate_token in enumerate(available):
                score = difflib.SequenceMatcher(None, token, candidate_token).ratio()
                if score > best_score:
                    best_score, best_index = score, index
            if best_index < 0 or best_score < 0.72:
                all_tokens_match = False
                break
            available.pop(best_index)
        if all_tokens_match:
            return True
    return False


@app.post("/fare-check")
def check_fare(request: FareCheckRequest) -> dict:
    """Compare a driver's quote only against a documented route-specific reference."""
    city = get_city(request.city_code)
    if city is None:
        raise HTTPException(status_code=404, detail="No fare reference is available for this city yet.")

    routes = city.get("fare_rules", {}).get("reported_fixed_routes", [])
    match = None
    for item in routes:
        route_origin = item["origin"]
        route_destination = item["destination"]
        vehicle_types = item.get("vehicle_types_reported", [])
        direct = (
            _place_matches(request.origin, route_origin)
            and _place_matches(request.destination, route_destination)
        )
        reverse = (
            _place_matches(request.origin, route_destination)
            and _place_matches(request.destination, route_origin)
        )
        if (direct or reverse) and request.vehicle_type in vehicle_types:
            match = item
            break

    if match is None:
        return {
            "available": False,
            "quoted_fare_inr": request.quoted_fare,
            "message": "FairFare does not yet have a route-specific fare reference for this vehicle and journey. We will not guess a fair price.",
            "next_step": "Ask for the local fare chart or compare with another local quote.",
        }

    reference = float(match["amount_inr"])
    difference = round(request.quoted_fare - reference, 2)
    percentage = round((difference / reference) * 100, 1)
    if difference > 0:
        comparison = "above"
        verdict = "The driver's quote is above the reported route fare."
    elif difference < 0:
        comparison = "below"
        verdict = "The driver's quote is below the reported route fare."
    else:
        comparison = "same"
        verdict = "The driver's quote matches the reported route fare."

    return {
        "available": True,
        "quoted_fare_inr": request.quoted_fare,
        "reference_fare_inr": reference,
        "difference_inr": difference,
        "difference_percent": percentage,
        "comparison": comparison,
        "verdict": verdict,
        "reference_status": match.get("status", "reported"),
        "source_url": match.get("source_url"),
        "warning": "This is a fare reported by local news, not a primary government-verified tariff. Confirm the current local fare chart before relying on it.",
    }


@app.get("/cities/{city_code}/fare-status")
def read_city_fare_status(city_code: str) -> dict:
    """Explain whether verified automated fare estimates are available."""
    city = get_city(city_code)
    if city is None:
        raise HTTPException(
            status_code=404,
            detail="City is not in the registry yet. No fare estimate is available.",
        )

    verified = city.get("estimate_available", False)
    return {
        "city": city["city"],
        "state": city["state"],
        "supported_vehicle_types": city["supported_vehicle_types"],
        "fare_rules_status": city["fare_rules_status"],
        "estimate_available": verified,
        "message": (
            "Verified city fare rules are available."
            if verified
            else "Some fare information has been researched, but primary local verification is incomplete. No automated estimate is available yet."
        ),
    }


@app.get("/cities/{city_code}/fare-rules")
def read_city_fare_rules(city_code: str) -> dict:
    """Return sourced fare-rule research, clearly distinguishing official and reported data."""
    city = get_city(city_code)
    if city is None:
        raise HTTPException(status_code=404, detail="City is not in the registry.")

    return {
        "city": city["city"],
        "state": city["state"],
        "fare_rules_status": city["fare_rules_status"],
        "estimate_available": city.get("estimate_available", False),
        "fare_rules": city.get("fare_rules", {}),
        "sources": city.get("fare_sources", []),
        "notice": (
            "Reported route fares are research references, not a live quote. "
            "Automated estimates remain disabled until the applicable local rules "
            "are confirmed from primary official documents."
        ),
    }
