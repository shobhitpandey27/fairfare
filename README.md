# FairFare India

**Know the route. Know the traffic. Know the fair fare.**

FairFare India is an educational project exploring how passengers can estimate a reasonable auto-rickshaw or taxi fare before accepting a quoted price.

## Nationwide vision

FairFare is designed for **India-wide coverage**. It uses a city registry so that each city can have its own verified fare rules, vehicle categories, sources, and verification dates. We will not apply one city's rates to another city.

The first pilot city in the registry is Mathura, Uttar Pradesh. This is a development starting point, not a limit on the project's intended coverage. More cities can be added through data entries without redesigning the API.

## Current backend features

- FastAPI application with health endpoint.
- India-wide city registry structure.
- `GET /cities` lists cities currently entered in the registry.
- `GET /cities/{city_code}/fare-status` reports whether that city's fare rules have been verified.
- Fare estimates remain disabled for a city until its local fare rules are verified and documented.

## Data and accuracy principles

- Never use a single fare rate for all Indian cities.
- Never invent city fare rates or present unverified rates as official.
- Record the source and last verification date for every city's fare rules.
- Do not present simulated traffic as live traffic.
- Clearly distinguish official fare rules, estimates, user-reported quotes, and unavailable data.
- This project is not a ride-booking service and does not guarantee the fare a driver will charge.

## Roadmap

1. Build the nationwide city registry and API foundation.
2. Research and verify Mathura auto-rickshaw and taxi fare rules.
3. Add routing and distance lookup.
4. Implement transparent estimates only for cities with verified rules.
5. Expand the registry city by city across India.
6. Add a simple user interface and automated tests.
7. Explore machine-learning features only after collecting enough reliable, consented data.

## Run locally

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000, then visit:
- http://127.0.0.1:8000/health
- http://127.0.0.1:8000/cities
- http://127.0.0.1:8000/docs

## Current status

Nationwide-ready backend foundation. Mathura is the first pilot registry entry. No city fare rules have been marked verified, so fare estimates are not yet enabled.
