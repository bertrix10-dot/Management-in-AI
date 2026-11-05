# The server: serves the frontend page and the API on one port. Run: uvicorn backend.main:app --reload
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

load_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Customer Review Analyzer")


@app.get("/health")
def health():
    return {"ok": True}


# Mounted last so the API routes above take priority over the static files.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
