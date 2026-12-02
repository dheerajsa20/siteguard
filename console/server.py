"""SiteGuard web console: the FastAPI backend.

Start it with   python -m console   (http://localhost:8000).

Every /api route only reads siteguard.db, the snapshots and the live frame,
except the supervisor's actions: incident status, zones and settings.
Database work runs in a thread pool so the live stream and events never wait.
"""
import asyncio
import csv
import io
import json
import os
import time
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
from console import data

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def _static_version():
    """Changes whenever a console file changes. The pages load their files from
    /static/v-<version>/..., so after an update a browser can never keep using old cached
    JavaScript (an old live.js kept showing "Connection lost" after the fix was installed)."""
    newest, count = 0.0, 0
    for folder, _, files in os.walk(STATIC_DIR):
        for name in files:
            newest = max(newest, os.path.getmtime(os.path.join(folder, name)))
            count += 1
    return f"{int(newest)}{count}"


STATIC_VERSION = _static_version() if os.path.isdir(STATIC_DIR) else "0"
PAGES = {"/", "/overview", "/incidents", "/zones", "/reports", "/settings"}


@asynccontextmanager
async def lifespan(app):
    try:
        data.ensure_schema()
    except Exception as e:  # noqa: BLE001  the console must still start (it shows the error)
        print(f"[console] database problem: {e}")
    yield


app = FastAPI(title="SiteGuard console", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)


@app.middleware("http")
async def static_versions(request, call_next):
    """/static/v-<anything>/x is served as /static/x; console files are always re-checked
    with the server (cheap 304 answers) instead of being cached by guesswork."""
    path = request.scope["path"]
    if path.startswith("/static/v-"):
        rest = path.split("/", 3)[3] if path.count("/") >= 3 else ""
        request.scope["path"] = "/static/" + rest
    response = await call_next(request)
    if request.scope["path"].startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def run(fn, *args, **kwargs):
    """Run a blocking database/file function in a worker thread."""
    return asyncio.to_thread(fn, *args, **kwargs)


def day_or_400(value):
    try:
        return data.parse_day(value)
    except ValueError:
        raise HTTPException(400, "date must look like 2026-11-30")


def camera_or_400(value):
    if value in (None, "", "all"):
        return None
    if not data.CAMERA_RE.match(value):
        raise HTTPException(400, "unknown camera name")
    return value


def list_or_400(value, allowed, what):
    if not value:
        return None
    items = [v.strip() for v in value.split(",") if v.strip()]
    bad = [v for v in items if v not in allowed]
    if bad:
        raise HTTPException(400, f"unknown {what}: {', '.join(bad)} (use {', '.join(allowed)})")
    return items


@app.exception_handler(Exception)
async def unexpected_error(request, exc):  # noqa: ARG001
    print(f"[console] error on {request.url.path}: {exc!r}")
    return JSONResponse({"detail": "Something went wrong on the server. Check the console window for details."},
                        status_code=500)


# ------------------------------------------------------------------ summary, timeline, incidents
@app.get("/api/summary")
async def summary(date: str = None, camera: str = None):
    return await run(data.summary, day_or_400(date), camera_or_400(camera))


@app.get("/api/timeline")
async def timeline(date: str = None, camera: str = None):
    day = day_or_400(date)
    series = await run(data.hourly_counts, day, camera_or_400(camera))
    return {"date": day.isoformat(), "hours": list(range(24)), "series": series,
            "labels": data.LABELS, "severity": data.SEVERITY}


def incident_filters(date, date_from, date_to, type, camera, status, before, q):
    return dict(day=data.parse_day(date) if date else None,
                date_from=day_or_400(date_from) if date_from else None,
                date_to=day_or_400(date_to) if date_to else None,
                types=list_or_400(type, data.TYPES, "type"),
                camera=camera_or_400(camera),
                statuses=list_or_400(status, data.STATUSES, "status"),
                before=before, q=q)


@app.get("/api/incidents")
async def incidents(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), before: int = None,
                    type: str = None, camera: str = None, status: str = None, date: str = None,
                    date_from: str = None, date_to: str = None, q: str = Query(None, max_length=40),
                    sort: str = "ts", order: str = "desc"):
    if date:
        day_or_400(date)
    if sort not in data.SORTS:
        raise HTTPException(400, f"sort must be one of {', '.join(data.SORTS)}")
    filters = incident_filters(date, date_from, date_to, type, camera, status, before, q)
    return await run(data.list_incidents, limit=limit, offset=offset, sort=sort,
                     order="asc" if order == "asc" else "desc", **filters)


@app.get("/api/incidents.csv")
async def incidents_csv(type: str = None, camera: str = None, status: str = None, date: str = None,
                        date_from: str = None, date_to: str = None, q: str = Query(None, max_length=40)):
    if date:
        day_or_400(date)
    rows = await run(data.all_incidents, **incident_filters(date, date_from, date_to, type, camera, status, None, q))
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "time", "camera", "worker", "type", "violation", "severity", "status", "note",
                "snapshot", "sample_data"])
    for r in rows:
        w.writerow([r["id"], r["ts"], r["camera"], r["track_id"], r["type"], r["label"], r["severity"],
                    r["status"], r["note"], (r["snapshot"] or "").rsplit("/", 1)[-1], "yes" if r["fake"] else "no"])
    name = f"siteguard_incidents_{date or 'all'}.csv"
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/incidents/{violation_id}")
async def incident(violation_id: int):
    item = await run(data.get_incident, violation_id)
    if item is None:
        raise HTTPException(404, "No incident with that number")
    return item


class StatusIn(BaseModel):
    status: str
    note: str = ""


@app.post("/api/incidents/{violation_id}/status")
async def incident_status(violation_id: int, body: StatusIn):
    if body.status not in data.STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(data.STATUSES)}")
    if len(body.note) > 500:
        raise HTTPException(400, "the note can be at most 500 characters")
    item = await run(data.set_status, violation_id, body.status, body.note)
    if item is None:
        raise HTTPException(404, "No incident with that number")
    return item


@app.get("/api/cameras")
async def cameras():
    return {"cameras": await run(data.cameras), "default": config.CAMERA}


# ------------------------------------------------------------------ snapshots and live frame
@lru_cache(maxsize=512)
def _thumbnail(path, mtime, width):  # noqa: ARG001  mtime is part of the cache key
    import cv2
    img = cv2.imread(path)
    if img is None:
        return None
    h, w = img.shape[:2]
    if width < w:
        img = cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return buf.tobytes() if ok else None


@app.get("/api/snapshots/{name}")
async def snapshot(name: str, w: int = Query(0, ge=0, le=1920)):
    path = data.snapshot_file(name)
    if path is None:
        raise HTTPException(404, "Snapshot not found")
    headers = {"Cache-Control": "public, max-age=86400"}       # snapshots never change
    if w:
        body = await run(_thumbnail, path, os.path.getmtime(path), max(64, w))
        if body is None:
            raise HTTPException(404, "Snapshot could not be read")
        return Response(body, media_type="image/jpeg", headers=headers)
    return FileResponse(path, media_type="image/jpeg", headers=headers)


def _read_live():
    """(bytes of a complete JPEG or None, mtime or None)."""
    try:
        mtime = os.path.getmtime(config.LIVE_FRAME)
        with open(config.LIVE_FRAME, "rb") as f:
            body = f.read()
    except OSError:
        return None, None
    if len(body) < 4 or body[:2] != b"\xff\xd8" or body.rstrip(b"\x00")[-2:] != b"\xff\xd9":
        return None, mtime                                     # half-written: skip it
    return body, mtime


def _live_tag():
    try:
        return f'"{os.path.getmtime(config.LIVE_FRAME):.6f}"'
    except OSError:
        return None


@app.get("/api/frame")
async def frame(request: Request):
    """The current live frame as one JPEG. The live view asks for it a few times a second
    (short requests, so the browser never runs out of connections) and the zones editor draws
    on it. Send If-None-Match with the last ETag: an unchanged frame is a tiny 304 answer."""
    tag = _live_tag()
    if tag is not None and request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers={"Cache-Control": "no-store", "ETag": tag})
    body, mtime = await run(_read_live)
    if body is None:
        raise HTTPException(404, "No live frame yet. Start main.py.")
    return Response(body, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "ETag": f'"{mtime:.6f}"'})


@app.get("/api/stream/live")
async def live_stream(request: Request, frames: int = Query(0, ge=0, le=1000)):
    """MJPEG stream of the live frame: a new part whenever main.py replaces the file,
    at most LIVE_FPS per second. frames=N stops after N frames (used by tests)."""
    gap = 1.0 / max(1, config.LIVE_FPS)

    async def parts():
        last, sent = None, 0
        while True:
            if await request.is_disconnected():
                break
            body, mtime = await run(_read_live)
            if body is not None and mtime != last:
                last = mtime
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(body)).encode() + b"\r\n\r\n" + body + b"\r\n")
                sent += 1
                if frames and sent >= frames:
                    break
                await asyncio.sleep(gap)
            else:
                await asyncio.sleep(0.05)

    return StreamingResponse(parts(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ live events (Server-Sent Events)
def _sse(event, payload, event_id=None):
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(payload)}\n\n"


@app.get("/api/events")
async def events(request: Request, since: int = None, duration: float = Query(0, ge=0, le=3600)):
    """Pushes 'incident' for every new violation, 'summary' (today, all cameras) when anything
    changes, and 'health' every 5 s. The database is polled cheaply (by last id) twice a second.
    since: last incident id the browser has; duration: stop after N seconds (used by tests)."""
    last_event = request.headers.get("last-event-id")
    start_id = since if since is not None else (int(last_event) if last_event and last_event.isdigit() else None)

    async def stream():
        last_id = start_id if start_id is not None else await run(data.max_id)
        mark = await run(data.status_mark)
        started, last_health = time.time(), 0.0
        yield "retry: 3000\n\n"
        yield _sse("hello", {"last_id": last_id})
        while True:
            if await request.is_disconnected():
                break
            try:
                new = await run(data.incidents_after, last_id)
                for item in new:
                    last_id = item["id"]
                    yield _sse("incident", item, item["id"])
                new_mark = await run(data.status_mark)
                if new or new_mark != mark:
                    mark = new_mark
                    yield _sse("summary", await run(data.summary, data.parse_day(None), None))
                if time.time() - last_health >= 5:
                    last_health = time.time()
                    yield _sse("health", await run(data.health))
            except Exception as e:  # noqa: BLE001  keep the stream alive; the browser shows a banner
                yield _sse("problem", {"message": f"Database not readable right now ({type(e).__name__})"})
            if duration and time.time() - started >= duration:
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ zones and settings
class ZonesIn(BaseModel):
    zones: list


@app.get("/api/zones/{camera}")
async def zones_get(camera: str):
    return await run(data.get_zones, camera_or_400(camera) or config.CAMERA)


@app.put("/api/zones/{camera}")
async def zones_put(camera: str, body: ZonesIn):
    saved, errors = await run(data.save_zones, camera_or_400(camera) or config.CAMERA, body.zones)
    if errors:
        return JSONResponse({"detail": "The zones were not saved.", "errors": errors}, status_code=422)
    return saved


@app.get("/api/settings")
async def settings_get():
    return await run(data.get_settings)


@app.put("/api/settings")
async def settings_put(request: Request):
    try:
        values = await request.json()
    except ValueError:
        raise HTTPException(400, "send the settings as JSON")
    if not isinstance(values, dict):
        raise HTTPException(400, "send the settings as a JSON object")
    saved, errors = await run(data.save_settings, values.get("values", values))
    if errors:
        return JSONResponse({"detail": "The settings were not saved.", "errors": errors}, status_code=422)
    return saved


@app.delete("/api/settings")
async def settings_reset():
    return await run(data.reset_settings)


@app.get("/api/health")
async def health():
    return await run(data.health)


@app.get("/api/{rest:path}")
async def api_not_found(rest: str):
    raise HTTPException(404, f"No API route /api/{rest}")


# ------------------------------------------------------------------ the web pages
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _page(name):
    path = os.path.join(STATIC_DIR, name)
    if not os.path.exists(path):
        return Response("The console files are missing (console/static).", media_type="text/plain", status_code=500)
    with open(path, encoding="utf-8") as f:
        html = f.read().replace('"/static/', f'"/static/v-{STATIC_VERSION}/')
    return Response(html, media_type="text/html", headers={"Cache-Control": "no-cache"})


@app.get("/styleguide")
async def styleguide():
    return _page("styleguide.html")


@app.get("/{rest:path}")
async def spa(rest: str):
    """Every other address is a page of the single-page app (its router shows 'not found' itself)."""
    return _page("index.html")


if __name__ == "__main__":
    # Self-test: call every read-only endpoint against the real database and print the status codes.
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        urls = ["/api/health", "/api/summary", "/api/timeline", "/api/incidents?limit=5", "/api/cameras",
                f"/api/zones/{config.CAMERA}", "/api/settings", "/"]
        if os.path.exists(config.LIVE_FRAME):
            urls.append("/api/stream/live?frames=1")          # waits for a frame, so only if one exists
        for url in urls:
            r = client.get(url)
            print(f"{r.status_code}  {url}  ({len(r.content)} bytes)")
