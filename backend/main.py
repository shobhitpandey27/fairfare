from fastapi import FastAPI, HTTPException

from backend.city_registry import get_city, list_cities

app = FastAPI(
    title="FairFare India API",
    description=(
        "A nationwide-ready prototype for transparent local travel fare estimates. "
        "Fare estimates are enabled only after city-specific rules are verified."
    ),
    version="0.2.0",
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
    """Explain whether verified fare estimates are available for a city."""
    city = get_city(city_code)
    if city is None:
        raise HTTPException(
            status_code=404,
            detail="City is not in the registry yet. No fare estimate is available.",
        )

    verified = city["fare_rules_status"] == "verified"
    return {
        "city": city["city"],
        "state": city["state"],
        "supported_vehicle_types": city["supported_vehicle_types"],
        "fare_rules_status": city["fare_rules_status"],
        "estimate_available": verified,
        "fare_source": city["fare_source"],
        "last_verified": city["last_verified"],
        "message": (
            "Verified city fare rules are available."
            if verified
            else "Fare rules are not verified yet. FairFare will not show a made-up estimate."
        ),
    }
