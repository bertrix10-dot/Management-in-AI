# The server: serves the frontend page and the API on one port. Run: uvicorn backend.main:app --reload
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from backend import llm
from backend.converter import UploadError, convert_upload
from backend.pipeline import analyze

load_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
MAX_UPLOAD_BYTES = 5_000_000  # PROVISIONAL (NOTES.md): bigger files are refused, so an upload cannot start a huge, costly run
MODEL_CLIENT = None  # None = the real model (llm.py); only tests put a fake model here

app = FastAPI(title="Customer Review Analyzer")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/analyze")
async def analyze_upload(request: Request, filename: str = ""):
    """The page sends the chosen file as the request body: POST /api/analyze?filename=<name>.csv.
    The file is converted (converter.py), analysed (pipeline.py) and answered with the page data. It is read in
    memory and never kept. The answer comes when the analysis is finished, which can take a few minutes."""
    data = await request.body()
    if len(data) > MAX_UPLOAD_BYTES:
        return JSONResponse({"error": f"The file is too big: the limit is {MAX_UPLOAD_BYTES // 1_000_000} MB."}, status_code=413)
    try:
        upload = convert_upload(data, filename)
    except UploadError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    try:
        analysis = await run_in_threadpool(analyze, upload.reviews, client=MODEL_CLIENT)
    except llm.LLMError as error:
        return JSONResponse({"error": f"The analysis could not run: {error}"}, status_code=503)
    return {
        "page": analysis.page,
        "counts": {"reviews_analysed": len(upload.reviews), "reviews_skipped": len(upload.skipped)},
        "skipped": upload.skipped,
    }


# Mounted last so the API routes above take priority over the static files.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
