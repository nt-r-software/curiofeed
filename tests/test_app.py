import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import feeds, summarize
from app.main import app
from app.urls import UnsafeURL, canonical_url

ITEM = {"url": "https://example.org/post?b=2&a=1", "title": "Example post",
        "summary": "First sentence. Second one. Third one."}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIOFEED_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("CURIOFEED_SEED", "0")
    monkeypatch.delenv("CURIOFEED_SUMMARIZER", raising=False)
    with TestClient(app) as test_client:
        yield test_client


def ingest(client, **changes):
    return client.post("/api/ingest", json={"items": [{**ITEM, **changes}]})


def test_ingest_is_idempotent_and_keeps_user_decisions(client):
    first = ingest(client).json()
    item_id = first["results"][0]["id"]
    client.post(f"/items/{item_id}/status", data={"status": "saved"})
    client.post(f"/items/{item_id}/tags", data={"tag": "Keep Me"})
    again = ingest(client, url="HTTPS://Example.org:443/post/?a=1&utm_source=x&b=2#top",
                   title="Changed").json()
    assert first["created"] == 1 and again["duplicates"] == 1
    [stored] = client.get("/api/items").json()
    assert (stored["title"], stored["status"]) == ("Example post", "saved")
    assert {"tag": "keep me", "confirmed": True} in stored["tags"]


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "file:///etc/passwd", "http://localhost/x", "http://127.0.0.1/",
    "http://127.1/", "http://0x7f.0.0.1/", "http://2130706433/", "http://[::1]/",
    "http://10.0.0.5/", "http://169.254.169.254/latest", "http://intranet/",
    "http://db.internal/", "https://user:pw@example.org/", "https://example.org\\@evil.test/",
])
def test_unsafe_urls_are_rejected(client, url):
    with pytest.raises(UnsafeURL):
        canonical_url(url)
    assert ingest(client, url=url).status_code == 422


def test_invalid_input_rejects_whole_batch(client):
    batch = {"items": [ITEM, {**ITEM, "url": "https://example.org/2", "title": " "}]}
    assert client.post("/api/ingest", json=batch).status_code == 422
    assert ingest(client, unknown="x").status_code == 422
    assert client.get("/api/items").json() == []
    assert client.post("/api/ingest", content=b"x" * 1_000_001).status_code == 413


def test_output_is_escaped(client):
    payload = '<script>alert("x")</script>'
    item_id = ingest(client, title=payload, summary=payload).json()["results"][0]["id"]
    for path in ("/", f"/items/{item_id}"):
        response = client.get(path)
        assert "<script>" not in response.text
        assert "&lt;script&gt;" in response.text
        assert "default-src 'none'" in response.headers["content-security-policy"]


def test_cross_site_writes_and_unknown_hosts_are_refused(client):
    for headers in ({"origin": "https://evil.example"}, {"sec-fetch-site": "cross-site"}):
        response = client.post("/demo/import", data={"name": "research.xml"}, headers=headers)
        assert response.status_code == 403
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_feeds_import_once(client):
    for name, count in (("research.xml", 4), ("articles.xml", 3)):
        items, rejected = feeds.load_fixture(name)
        assert (len(items), rejected) == (count, 0)
        for created in (count, 0):
            page = client.post("/demo/import", data={"name": name})
            assert f"{created} created, {count - created} duplicates" in page.text
    assert client.get("/fixtures/..%2Fapp%2Fmain.py").status_code == 404


def test_hostile_feeds(client):
    with pytest.raises(Exception, match="(?i)dtd"):
        feeds.parse_feed(b'<!DOCTYPE rss [<!ENTITY a "a">]><rss><channel/></rss>')
    items, rejected = feeds.parse_feed(
        b"<rss><channel><item><title>bad</title><link>javascript:x</link></item>"
        b"<item><title>ok</title><link>https://example.org/ok</link><description>"
        b"&lt;b&gt;bold&lt;/b&gt;&lt;script&gt;x()&lt;/script&gt;</description></item>"
        b"</channel></rss>")
    assert (rejected, items[0].summary) == (1, "bold")


def test_search_and_tag_filter(client):
    client.post("/demo/import", data={"name": "research.xml"})
    assert len(client.get("/api/items", params={"q": "LUNAR telescope"}).json()) == 1
    assert client.get("/api/items", params={"tag": "space"}).json()
    assert client.get("/api/items", params={"q": "' OR 1=1 --"}).json() == []


def test_summaries_off_by_default_and_demo_is_labelled(client, monkeypatch):
    item_id = ingest(client).json()["results"][0]["id"]
    assert client.post(f"/items/{item_id}/summary").status_code == 404
    monkeypatch.setenv("CURIOFEED_SUMMARIZER", "demo")
    page = client.post(f"/items/{item_id}/summary")
    assert summarize.DEMO_LABEL in page.text
    assert summarize.summarize("t", ITEM["summary"])[0] == "First sentence. Second one."


def test_local_model_must_be_on_this_machine(monkeypatch):
    monkeypatch.setenv("CURIOFEED_SUMMARIZER", "local")
    monkeypatch.setenv("CURIOFEED_LLM_URL", "http://models.example.com")
    with pytest.raises(summarize.SummaryError, match="this machine"):
        summarize.summarize("t", "text")


def test_workflow_is_wired_to_the_ingest_api():
    workflow = json.loads(Path("n8n/curiofeed-ingest.json").read_text())
    names = {node["name"] for node in workflow["nodes"]}
    for source, outputs in workflow["connections"].items():
        assert {source, outputs["main"][0][0]["node"]} <= names
    assert any(n["parameters"].get("url", "").endswith("/api/ingest") for n in workflow["nodes"])


def test_demo_and_design_screens_show_decisions(client):
    demo, design = client.get("/demo").text, client.get("/how-it-works").text
    assert "Why it is built this way" in demo and 'href="/how-it-works"' in demo
    assert "PostgreSQL" in demo and "Rejected:" in design
