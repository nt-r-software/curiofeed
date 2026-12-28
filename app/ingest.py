from .classify import suggest_tags
from .db import connect
from .models import ItemIn
from .urls import canonical_url


def ingest_item(connection, item: ItemIn) -> tuple[int, bool]:
    """Insert an item once. Returns (id, created).

    The canonical URL is UNIQUE, so replays and concurrent retries cannot create
    a second row. An existing row is never updated: notes, status and tag
    decisions made by the reader survive any re-import.
    """
    key = canonical_url(item.url)
    cursor = connection.execute(
        "INSERT INTO items (canonical_url, url, title, summary, source, published_at)"
        " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (canonical_url) DO NOTHING",
        (key, item.url, item.title, item.summary, item.source,
         item.published_at.isoformat() if item.published_at else None),
    )
    if cursor.rowcount == 0:
        row = connection.execute("SELECT id FROM items WHERE canonical_url = ?", (key,)).fetchone()
        return row["id"], False
    item_id = cursor.lastrowid
    for tag in {*item.tags, *suggest_tags(f"{item.title} {item.summary}")}:
        connection.execute("INSERT INTO item_tags (item_id, tag) VALUES (?, ?)", (item_id, tag))
    return item_id, True


def ingest_items(items: list[ItemIn]) -> dict:
    results = []
    with connect() as connection:
        for item in items:
            item_id, created = ingest_item(connection, item)
            results.append({"id": item_id, "status": "created" if created else "duplicate"})
    created = sum(result["status"] == "created" for result in results)
    return {"created": created, "duplicates": len(results) - created, "results": results}
