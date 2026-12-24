"""CricpredAI: the whole site on one server.

    uvicorn web.server:app --port 7860

/                   the Lab (landing, teams, settings)
/results[/{id}]     a run's results
/matchups, /model   batter against bowler; how the model works
/auction/...        the multiplayer auction and season (auction/server.py)
/api/lab/...        the Lab's JSON API (web/lab_api.py)
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from auction import server as auction
from liquid_metal import liquid_metal_html
from particles import particles_html
from web import lab_api

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await auction.hub.start()
    warm = asyncio.create_task(lab_api.warm())
    yield
    warm.cancel()
    await auction.hub.stop()


app = FastAPI(title="CricpredAI", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def revalidate_code(request, call_next):
    """Scripts and styles change with every deploy: browsers must check for a
    newer copy each visit (a cheap 304 when nothing changed), so nobody keeps
    running an old page after an update."""
    response = await call_next(request)
    path = request.url.path
    if path.startswith(("/static/", "/auction/static/")) and path.endswith((".js", ".css", ".html")):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response
app.include_router(lab_api.router)
app.include_router(auction.router, prefix="/auction")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/assets", StaticFiles(directory=ROOT / "static"), name="assets")
app.mount("/icons", StaticFiles(directory=ROOT / "assets"), name="icons")
app.mount("/auction/static", StaticFiles(directory=auction.STATIC), name="auction-static")

NO_CACHE = {"Cache-Control": "no-cache"}
EMBED_CACHE = {"Cache-Control": "public, max-age=3600"}


@app.get("/health")
async def health():
    return {"ok": True, "rooms": len(auction.hub.rooms), "runs": len(lab_api.RUNS)}


@app.get("/embed/metal.html", response_class=HTMLResponse)
async def metal():
    return HTMLResponse(liquid_metal_html(), headers=EMBED_CACHE)


@app.get("/embed/particles.html", response_class=HTMLResponse)
async def particles():
    return HTMLResponse(particles_html(), headers=EMBED_CACHE)


@app.get("/auction")
@app.get("/auction/")
@app.get("/auction/r/{code}")
async def auction_page(code: str = ""):
    return Response(auction.index_html("/auction"), media_type="text/html", headers=NO_CACHE)


@app.get("/r/{code}")
async def old_room_link(code: str):
    return RedirectResponse(f"/auction/r/{code}", status_code=301)


@app.get("/")
@app.get("/results")
@app.get("/results/{run_id}")
@app.get("/matchups")
@app.get("/model")
async def page(run_id: str = ""):
    return FileResponse(STATIC / "index.html", headers=NO_CACHE)
