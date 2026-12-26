from fastapi import FastAPI

app = FastAPI(
    title="FairFare India API",
    description="A transparent prototype for estimating fair local travel fares.",
    version="0.1.0",
)


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "project": "FairFare India",
        "message": "Know the route. Know the traffic. Know the fair fare.",
        "status": "starter",
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}
