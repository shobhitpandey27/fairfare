# FairFare India

**Know the route. Know the traffic. Know the fair fare.**

FairFare India is an educational project exploring how passengers can understand route information and compare a quoted auto-rickshaw or taxi fare with documented local fare information.

## Nationwide vision

FairFare is designed for **India-wide coverage**. It uses a city registry so each city can have its own verified fare rules, vehicle categories, sources, and verification dates. One city's rates will never be applied to another city.

Mathura, Uttar Pradesh is the first research pilot, not the project's geographic limit.

## Current backend features

- FastAPI application with a health endpoint and a responsive browser-based homepage.
- The homepage lets users enter pickup and destination places and view route distance and estimated duration.
- `POST /route` geocodes two Indian places and returns driving distance and estimated duration using OpenStreetMap-based services.
- Route duration is clearly labelled as a routing estimate, not live traffic. Route lookup does not invent or calculate fares.
- India-wide city registry structure.
- `GET /cities` lists cities currently entered in the registry.
- `GET /cities/{city_code}/fare-status` reports whether automated estimates are enabled.
- `GET /cities/{city_code}/fare-rules` returns sourced fare-rule research and its verification status.
- Automated estimates remain disabled until the applicable local rules are confirmed from primary sources.

## Mathura research status (26 December 2026)

Research has identified:
- A Uttar Pradesh Government notification dated 28 November 2024 setting a maximum fare rate of **₹8.30 per kilometre or part thereof** for e-rickshaws operating as contract carriages in Uttar Pradesh. This is not a conventional auto-rickshaw or taxi tariff.
- A Navbharat Times report dated 8 December 2025 stating that the Mathura Junction Railway Station to Shri Krishna Janmabhoomi route fare was set at **₹20**, under a route plan reported to take effect on 1 January 2026.
- An Amar Ujala report dated 5 February 2026 confirming that route-chart and fare-list banners for e-rickshaws and auto-rickshaws were installed in Mathura.

The route fare is currently recorded as **reported by local news, pending the primary official route-fare order or a legible official fare-chart copy**. The ₹8.30 state notification is recorded separately and must not be confused with the route fare. No verified local taxi tariff or general conventional auto-rickshaw meter tariff has been established.

Sources:
- [Uttar Pradesh Government notification (PDF)](https://upidadv.up.gov.in/upload/PublicationRequest/158093/SachivalyaLKO291124Notification638684828353936739.pdf)
- [Navbharat Times: Mathura-Vrindavan route fares](https://navbharattimes.indiatimes.com/state/uttar-pradesh/mathura/auto-rickshaws-and-e-rickshaws-fares-and-routes-fixed-in-mathura-and-vrindavan-here-is-rate-list/articleshow/125831011.cms)
- [Amar Ujala: route and fare-list banners installed](https://www.amarujala.com/amp/uttar-pradesh/mathura/banners-displaying-new-routes-and-fare-lists-for-e-rickshaws-and-auto-rickshaws-have-been-put-up-mathura-news-c-369-1-mt11002-142121-2026-02-05)

## Data and accuracy principles

- Never use one fare rate for all Indian cities.
- Never invent city fare rates or present unverified rates as official.
- Store the source, scope, vehicle type, and verification date for every fare rule.
- Distinguish official notifications, local route-fare reports, platform prices, and user-reported quotes.
- Do not present simulated traffic as live traffic.
- If reliable fare information is unavailable, say so instead of displaying a made-up estimate.

## Roadmap

1. Build the nationwide city registry and API foundation.
2. Verify Mathura's route-fare chart from primary local sources.
3. Research separate auto-rickshaw, e-rickshaw, and taxi rules.
4. Add transparent fare calculations only for verified city/vehicle combinations.
5. Expand the registry city by city across India.
6. Add automated tests and improve the user interface.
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

Open http://127.0.0.1:8000 to use the FairFare web interface, then visit:
- http://127.0.0.1:8000/health
- http://127.0.0.1:8000/cities
- http://127.0.0.1:8000/cities/mathura/fare-status
- http://127.0.0.1:8000/cities/mathura/fare-rules
- http://127.0.0.1:8000/docs

## Current status

Nationwide-ready backend foundation with a responsive route-search homepage, India-focused place-to-place route lookup, and initial Mathura fare research. Route distance is available through OpenStreetMap-based services; live traffic and automated fare estimates are not enabled.
