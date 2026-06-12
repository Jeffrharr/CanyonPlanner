"""
FastAPI application that exposes canyon-planner as an HTTP API.

Why FastAPI over Flask or plain WSGI?
- FastAPI is async-native (ASGI), which matters here because run_planner()
  makes many sequential HTTP requests inside a blocking loop. Using
  asyncio.to_thread() lets the server handle other requests while one
  planning session is in progress, rather than blocking the whole process.
- FastAPI auto-generates an OpenAPI schema at /docs, which makes it easy
  to explore and test the API without writing a client first.
- Pydantic is already a dependency (used by our models), and FastAPI uses
  Pydantic natively for request/response validation — no extra glue needed.

Current limitation: run_planner() is synchronous (it uses the Anthropic SDK's
blocking client). We run it in a thread pool via asyncio.to_thread() so the
event loop stays unblocked. A future improvement would be to use the async
Anthropic client throughout.
"""
from __future__ import annotations

import asyncio
import json as _json
import logging
import queue
import threading

import uvicorn
from dotenv import load_dotenv

# Load .env at import time so ANTHROPIC_API_KEY is available when the
# Anthropic client initialises. The CLI does this in cli.py; the API
# needs its own call since it has a different entry point.
load_dotenv()

# Attach a handler directly to the canyon_planner package logger so INFO
# records (cache hits, misses, saves) appear in uvicorn's output.
# uvicorn configures the root logger at WARNING, which would swallow our
# INFO records if we relied on propagation alone. propagate=False prevents
# duplicate output for WARNING+ records.
_pkg_log = logging.getLogger("canyon_planner")
_pkg_log.setLevel(logging.INFO)
_pkg_log.addHandler(logging.StreamHandler())
_pkg_log.propagate = False
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .models import PlannerResponse
from .orchestrator import parse_constraints_from_prompt, run_planner

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

# FastAPI() creates the ASGI application. The title and version appear in the
# auto-generated /docs UI.
app = FastAPI(title="Canyon Planner API", version="0.1.0")

# CORS (Cross-Origin Resource Sharing) middleware.
#
# Browsers block JavaScript from calling an API on a different origin (domain
# + port) unless the server explicitly allows it. Our React dev server will
# run on localhost:5173 and the API on localhost:8000 — different ports =
# different origins, so we need CORS.
#
# allow_origins=["*"] allows any origin. This is fine for local development
# but should be locked down (e.g. ["http://localhost:5173"]) before
# deploying publicly.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class PlanRequest(BaseModel):
    """
    Body of POST /plan and POST /plan/stream.

    prompt is the only required field. origin_lat/origin_lon are the browser's
    geolocation coordinates — sent when the user has granted location permission
    and no origin is mentioned in the prompt. Used as a fallback for drive-time
    calculation; ignored if Haiku extracts an origin from the prompt text.
    """
    prompt: str
    origin_lat: float | None = None
    origin_lon: float | None = None


# PlannerResponse (from models.py) is already a Pydantic BaseModel, so
# FastAPI can serialize it directly to JSON. No adapter needed.

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health() -> dict:
    """
    Lightweight liveness check. Returns 200 immediately with no side effects.
    Useful for load balancers and for confirming the server is up before
    sending a slow /plan request.
    """
    return {"status": "ok"}


@app.post("/plan", response_model=PlannerResponse)
async def plan(request: PlanRequest) -> PlannerResponse:
    """
    Run the canyon planner for a given natural-language prompt.

    This is a slow endpoint — expect 30–90 seconds depending on how many
    canyons need to be researched and how many cache hits there are.

    Why async + asyncio.to_thread?
    FastAPI routes are async functions, which means they run on the event
    loop. If we called run_planner() directly, it would block the entire
    event loop for the duration of the planning session — no other requests
    could be served. asyncio.to_thread() offloads the blocking call to a
    thread pool, freeing the event loop to handle other requests concurrently.
    """
    try:
        # Step 1: parse natural language into structured UserConstraints.
        # This is a fast (~1s) Haiku call.
        constraints = await asyncio.to_thread(parse_constraints_from_prompt, request.prompt)
        browser_coords = (
            (request.origin_lat, request.origin_lon)
            if request.origin_lat is not None and request.origin_lon is not None
            else None
        )

        # Step 2: run the full agentic planning loop.
        # This is the slow part (30–90s) — it researches each canyon.
        result = await asyncio.to_thread(
            run_planner, constraints, False, request.prompt, None, browser_coords
        )

        return result

    except ValueError as e:
        # ValueError is raised for user-facing problems like "could not geocode origin"
        # or "no canyons match constraints". 422 Unprocessable Entity is the right
        # HTTP status — the request was well-formed but semantically invalid.
        raise HTTPException(status_code=422, detail=str(e))


@app.post("/plan/stream")
async def plan_stream(request: PlanRequest) -> StreamingResponse:
    """
    SSE (Server-Sent Events) variant of /plan. Emits live progress updates as
    the planning loop runs so the browser can show status without polling.

    Why threads + a queue?
    run_planner() is synchronous and long-running. We spin it off into a daemon
    thread and use a queue to relay progress events back to the async generator
    that drives the StreamingResponse. asyncio.to_thread (q.get, timeout=…) keeps
    the event loop unblocked while waiting for the next event.

    SSE frame format:
        event: <kind>\ndata: <json>\n\n
    kinds: "progress" (status update), "result" (final payload), "error"
    """
    q: queue.Queue = queue.Queue()

    browser_coords = (
        (request.origin_lat, request.origin_lon)
        if request.origin_lat is not None and request.origin_lon is not None
        else None
    )

    def _run() -> None:
        # Runs in a daemon thread. Pushes (kind, payload) tuples into the queue.
        try:
            constraints = parse_constraints_from_prompt(request.prompt)
            q.put(("progress", {"stage": "parsed", "constraints": constraints.model_dump()}))
            result = run_planner(
                constraints,
                False,
                request.prompt,
                on_progress=lambda stage, data: q.put(("progress", {"stage": stage, **data})),
                browser_coords=browser_coords,
            )
            q.put(("result", result.model_dump(mode="json")))
        except Exception as e:
            q.put(("error", {"message": str(e)}))

    threading.Thread(target=_run, daemon=True).start()

    async def generate():
        # Reads events from the queue and yields SSE frames until the thread
        # signals completion (result or error). Timeout of 120s guards against
        # a hung thread leaving the connection open indefinitely.
        while True:
            try:
                kind, payload = await asyncio.to_thread(q.get, timeout=120)
                yield f"event: {kind}\ndata: {_json.dumps(payload)}\n\n"
                if kind in ("result", "error"):
                    break
            except Exception:
                yield 'event: error\ndata: {"message": "timeout"}\n\n'
                break

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def serve() -> None:
    """
    Start the uvicorn server. Registered as the `canyon-planner-api` script
    in pyproject.toml so you can run it with: canyon-planner-api

    reload=True watches for file changes and restarts automatically — handy
    during development, should be False in production.
    """
    uvicorn.run("canyon_planner.api:app", host="0.0.0.0", port=8000, reload=True)
