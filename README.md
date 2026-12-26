# FairFare India

**Know the route. Know the traffic. Know the fair fare.**

FairFare India is an educational project exploring how passengers can estimate a reasonable auto-rickshaw or taxi fare before accepting a quoted price.

## Initial scope

The first version will be a small, transparent prototype:
- Accept pickup and destination locations.
- Retrieve a route and distance where routing data is available.
- Estimate a fare only when the relevant local fare rules and assumptions are documented.
- Show the calculation clearly so users can understand the estimate.
- Clearly label unavailable, approximate, or simulated information.

This project is not a ride-booking service and does not guarantee the fare a driver will charge.

## Development approach

The project will be built in stages, beginning with a simple Python backend. Mapping, routing, local fare data, and machine-learning experiments will be added only after their data sources and limitations are understood.

## Planned roadmap

1. Create a basic FastAPI backend and health endpoint.
2. Choose one pilot city and one vehicle type.
3. Research and document reliable local fare rules.
4. Add route-distance lookup using an appropriate mapping/routing source.
5. Implement a transparent fare-estimation calculation.
6. Add a simple interface and tests.
7. Explore data-driven improvements only if sufficient trustworthy data is available.

## Run locally

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000 or http://127.0.0.1:8000/health.

## Accuracy and data principles

- Do not present simulated traffic as live traffic.
- Do not invent city fare rates.
- Display the city, vehicle type, source, and assumptions behind each estimate.
- If verified fare information is unavailable, explain that rather than presenting a made-up price.

## Current status

Starter backend scaffold. No city-specific fare data or live traffic integration has been added yet.
