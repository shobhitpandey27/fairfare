from fastapi import FastAPI, HTTPException

from backend.city_registry import get_city, list_cities

app = FastAPI(
    title="FairFare India API",
    description=(
        "A nationwide-ready prototype for transparent local travel fare information. "
        "Automated estimates are enabled only after city-specific rules are verified."
    ),
    version="0.3.0",
)


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "project": "FairFare India",
        "message": "Know the route. Know the traffic. Know the fair fare.",
        "coverage": "India - city-by-city verified data",
        "status": "foundation",
    }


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
