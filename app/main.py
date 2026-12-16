"""Inventory System API."""

from fastapi import FastAPI

app = FastAPI(title="Inventory System")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
