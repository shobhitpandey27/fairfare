from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.city_registry import get_city, list_cities
from backend.route_service import RouteLookupError, get_route

app = FastAPI(
    title="FairFare India API",
    description=(
        "A nationwide-ready prototype for transparent local travel route and fare information. "
        "Route distances use OpenStreetMap routing; fare estimates require verified city rules."
    ),
    version="0.5.0",
)

FRONTEND_FILE = Path(__file__).resolve().parent / "static" / "index.html"


class RouteRequest(BaseModel):
    origin: str = Field(min_length=3, max_length=200, description="Indian pickup address or place")
    destination: str = Field(min_length=3, max_length=200, description="Indian destination address or place")
    city_code: str | None = Field(default=None, description="Optional city registry code, e.g. mathura")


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


@app.post("/route")
async def read_route(request: RouteRequest) -> dict:
    """Geocode two Indian places and return an OpenStreetMap driving route."""
    if request.city_code:
        city = get_city(request.city_code)
        if city is None:
            raise HTTPException(status_code=404, detail="City is not in the registry yet.")

    try:
        city_context = "{}, {}".format(city["city"], city["state"]) if request.city_code else None
        route = await get_route(request.origin, request.destination, city_context)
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
        "traffic_status": "not_available",
        "fare_estimate": None,
        "fare_message": (
            "Route distance is available, but FairFare does not calculate a fare "
            "until the applicable local vehicle fare rules are verified."
        ),
        "data_notice": (
            "Route and distance are supplied by OpenStreetMap-based services. "
            "The displayed travel duration is a routing estimate, not live traffic."
        ),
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
