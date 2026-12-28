import inspect
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import feeds, summarize
from .db import connect, init_db
from .ingest import ingest_item, ingest_items
from .models import IngestRequest, normalize_tag

BASE = Path(__file__).resolve().parent
MAX_BODY_BYTES = 1_000_000
STATUSES = ("inbox", "saved", "archived")
CSP = ("default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
       "base-uri 'none'; frame-ancestors 'none'")
templates = Jinja2Templates(directory=BASE / "templates")


def import_fixture(name: str) -> dict:
    items, rejected = feeds.load_fixture(name)
    return {**ingest_items(items), "rejected": rejected}


@asynccontextmanager
async def lifespan(_app):
    init_db()
    if os.environ.get("CURIOFEED_SEED", "1") == "1":
        with connect() as connection:
            empty = connection.execute("SELECT 1 FROM items LIMIT 1").fetchone() is None
        if empty:
            for name in feeds.FIXTURES:
                import_fixture(name)
    yield


class BodyLimit:
    """Reject oversized bodies, including chunked ones without Content-Length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        messages, size, more = [], 0, True
        while more:
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if size > MAX_BODY_BYTES:
                response = PlainTextResponse("Request body too large", status_code=413)
                return await response(scope, receive, send)
            more = message["type"] == "http.request" and message.get("more_body", False)

        async def replay():
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


app = FastAPI(title="CurioFeed", version="0.1.0", lifespan=lifespan,
              docs_url=None, redoc_url=None)  # the bundled docs UIs load from a CDN
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.middleware("http")
async def security(request: Request, call_next):
    # There is no login, so block writes that another website triggers in the browser.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        cross_origin = origin and urlsplit(origin).netloc != request.headers.get("host")
        if cross_origin or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return PlainTextResponse("Cross-origin request refused", status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


app.add_middleware(BodyLimit)
# Host allow-list prevents DNS rebinding against a local, unauthenticated app.
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=os.environ.get("CURIOFEED_HOSTS", "localhost,127.0.0.1,testserver").split(","),
)


def render(request: Request, template: str, **context):
    return templates.TemplateResponse(request, template, context)


def redirect(url: str):
    return RedirectResponse(url, status_code=303)


def get_item(connection, item_id: int):
    row = connection.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Item not found")
    return row


def tags_for(connection, ids: list[int]) -> dict[int, list]:
    tags: dict[int, list] = {item_id: [] for item_id in ids}
    marks = ",".join("?" * len(ids))
    for row in connection.execute(
        f"SELECT * FROM item_tags WHERE item_id IN ({marks}) ORDER BY confirmed DESC, tag", ids
    ):
        tags[row["item_id"]].append(row)
    return tags


def search_items(connection, q: str = "", tag: str = "", status: str = ""):
    where, params = [], []
    for word in q.casefold().split()[:10]:
        where.append("instr(casefold(title || ' ' || summary || ' ' || source || ' ' || note), ?)")
        params.append(word)
    if tag:
        where.append("id IN (SELECT item_id FROM item_tags WHERE tag = ?)")
        params.append(tag)
    if status:
        where.append("status = ?")
        params.append(status)
    else:
        where.append("status != 'archived'")
    return connection.execute(
        f"SELECT * FROM items WHERE {' AND '.join(where)}"
        " ORDER BY published_at DESC, id DESC LIMIT 100", params,
    ).fetchall()


Q = Annotated[str, Query(max_length=200)]


@app.get("/")
def index(request: Request, q: Q = "", tag: Annotated[str, Query(max_length=40)] = "",
          status: Literal["", "inbox", "saved", "archived"] = ""):
    with connect() as connection:
        items = search_items(connection, q, tag, status)
        tags = tags_for(connection, [item["id"] for item in items])
        all_tags = connection.execute(
            "SELECT tag, COUNT(*) AS n FROM item_tags GROUP BY tag ORDER BY n DESC, tag"
        ).fetchall()

    def link(**changes):
        params = {"q": q, "tag": tag, "status": status, **changes}
        return "/?" + urlencode({k: v for k, v in params.items() if v})

    return render(request, "index.html", items=items, tags=tags, all_tags=all_tags,
                  q=q, tag=tag, status=status, statuses=STATUSES, link=link)


@app.get("/items/{item_id}")
def item_page(request: Request, item_id: int, error: str = ""):
    with connect() as connection:
        item = get_item(connection, item_id)
        tags = tags_for(connection, [item_id])[item_id]
    return render(request, "item.html", item=item, tags=tags, statuses=STATUSES,
                  summarizer=summarize.mode(), error=bool(error))


@app.post("/items/{item_id}/status")
def set_status(item_id: int, status: Annotated[Literal["inbox", "saved", "archived"], Form()]):
    with connect() as connection:
        get_item(connection, item_id)
        connection.execute("UPDATE items SET status = ? WHERE id = ?", (status, item_id))
    return redirect(f"/items/{item_id}")


@app.post("/items/{item_id}/note")
def set_note(item_id: int, note: Annotated[str, Form(max_length=5000)] = ""):
    with connect() as connection:
        get_item(connection, item_id)
        connection.execute("UPDATE items SET note = ? WHERE id = ?", (note.strip(), item_id))
    return redirect(f"/items/{item_id}")


@app.post("/items/{item_id}/tags")
def change_tag(item_id: int, tag: Annotated[str, Form(max_length=40)],
               action: Annotated[Literal["add", "remove"], Form()] = "add"):
    try:
        tag = normalize_tag(tag)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with connect() as connection:
        get_item(connection, item_id)
        if action == "remove":
            connection.execute("DELETE FROM item_tags WHERE item_id = ? AND tag = ?",
                               (item_id, tag))
        else:  # adding or accepting a suggestion confirms it
            connection.execute(
                "INSERT INTO item_tags (item_id, tag, confirmed) VALUES (?, ?, 1)"
                " ON CONFLICT (item_id, tag) DO UPDATE SET confirmed = 1", (item_id, tag))
    return redirect(f"/items/{item_id}")


@app.post("/items/{item_id}/summary")
def make_summary(item_id: int):
    if summarize.mode() == "off":
        raise HTTPException(404, "Summaries are disabled")
    with connect() as connection:
        item = get_item(connection, item_id)
    try:  # outside the transaction: a slow model must not hold the database
        text, label = summarize.summarize(item["title"], item["summary"])
    except summarize.SummaryError:
        return redirect(f"/items/{item_id}?error=summary")
    with connect() as connection:
        connection.execute(
            "UPDATE items SET generated_summary = ?, generated_by = ? WHERE id = ?",
            (text, label, item_id))
    return redirect(f"/items/{item_id}")


@app.get("/demo")
def demo(request: Request):
    return render(request, "demo.html", fixtures=feeds.FIXTURES, result=None)


@app.post("/demo/import")
def demo_import(request: Request, name: Annotated[str, Form(max_length=50)]):
    if name not in feeds.FIXTURES:
        raise HTTPException(404, "Unknown fixture")
    return render(request, "demo.html", fixtures=feeds.FIXTURES,
                  result={"name": name, **import_fixture(name)})


@app.get("/how-it-works")
def how_it_works(request: Request):
    return render(request, "design.html", snippet=inspect.getsource(ingest_item))


@app.get("/fixtures/{name}")
def fixture(name: str):
    if name not in feeds.FIXTURES:
        raise HTTPException(404, "Unknown fixture")
    return FileResponse(feeds.FIXTURE_DIR / name, media_type="application/xml")


@app.post("/api/ingest")
def api_ingest(body: IngestRequest):
    return ingest_items(body.items)


@app.get("/api/items")
def api_items(q: Q = "", tag: Annotated[str, Query(max_length=40)] = "",
              status: Literal["", "inbox", "saved", "archived"] = ""):
    with connect() as connection:
        items = search_items(connection, q, tag, status)
        tags = tags_for(connection, [item["id"] for item in items])
    return [
        {**{k: item[k] for k in ("id", "url", "title", "summary", "source", "status")},
         "tags": [{"tag": t["tag"], "confirmed": bool(t["confirmed"])} for t in tags[item["id"]]]}
        for item in items
    ]


@app.get("/health")
def health():
    with connect() as connection:
        connection.execute("SELECT 1")
    return {"status": "ok"}
