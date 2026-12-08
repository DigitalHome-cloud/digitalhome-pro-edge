# SPDX-License-Identifier: GPL-3.0-or-later
"""The page's API, what the Labels tab reads, and the chat's allowed calls. Invented data."""

from __future__ import annotations

import re

import pytest

from digitalhome_pro_edge import app as web
from digitalhome_pro_edge.core import version
from digitalhome_pro_edge.edge import settings



@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DHPRO_EDGE_EDGE_STATE", str(tmp_path / "cloud.json"))
    monkeypatch.setenv("DHPRO_EDGE_EDGE_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(version, "UPDATE_CHECK", False)
    monkeypatch.setattr(web, "_designs", None)
    # linked to a cloud that lists the invented home the tests build in (ADR-0008)
    from digitalhome_pro_edge import homes as hm
    from digitalhome_pro_edge.edge import cloud
    monkeypatch.setattr(cloud, "call", lambda path, body, profile=None:
                        {"homes": [{"smartHomeId": "demo-house", "label": "Demo house"}]})
    hm.reset()
    web.app.config["TESTING"] = True
    yield web.app.test_client()
    hm.reset()


def build(client):
    w = client.post("/api/workspaces", json={"title": "Board swap", "home": "demo-house"}).get_json()["workspace"]
    b = client.post(f"/api/workspaces/{w}/boards", json={"label": "Main", "rows": 2, "modules_per_row": 13}).get_json()["id"]
    r = client.post(f"/api/workspaces/{w}/rcds", json={"board": b, "label": "RCD 1", "rcd_type": "A"}).get_json()["id"]
    c = client.post(f"/api/workspaces/{w}/circuits", json={"rcd": r, "label": "Lights", "circuit_type": "lighting",
                                                         "rated_current": 16, "cross_section": 1.5}).get_json()["id"]
    return w, b, r, c


def test_build_read_and_report_over_http(client):
    w, b, r, c = build(client)
    d = client.get(f"/api/workspaces/{w}").get_json()
    assert d["boards"][0]["rcds"][0]["circuits"][0]["id"] == c
    rep = client.get(f"/api/workspaces/{w}/report?lang=de").get_json()
    assert any("FI" in f["message"] for f in rep["findings"])          # only one RCD
    assert client.post(f"/api/workspaces/{w}/rcds", json={"board": b, "label": "X", "rcd_type": "Q"}).status_code == 422
    assert client.get("/api/workspaces/nope").status_code == 404
    assert client.get(f"/api/workspaces/{w}/export.ttl").mimetype == "text/turtle"


def test_the_labels_are_made_in_the_portal_not_here(client):
    w, b, r, c = build(client)                                         # never attached to a linked connection
    draft = client.get(f"/api/workspaces/{w}/labels").get_json()
    assert draft["portal"] is None                                     # publish to a home first (ADR 0024)
    assert [x["title"] for x in draft["labels"]] == ["RCD 1", "Lights"]
    assert client.get(f"/workspaces/{w}/labels").status_code == 404   # no print page on the edge any more
    for path in (f"/api/workspaces/{w}/labels/settings", f"/api/workspaces/{w}/labels/blank"):
        assert client.post(path, json={}).status_code in (404, 405)


def test_every_change_the_tools_propose_is_allowed(client):
    w, b, r, c = build(client)
    paths = [("POST", "/api/workspaces"), ("POST", f"/api/workspaces/{w}"), ("POST", f"/api/workspaces/{w}/attach"),
             ("POST", f"/api/workspaces/{w}/circuits"), ("POST", f"/api/workspaces/{w}/boards/{b}"),
             ("POST", f"/api/workspaces/{w}/circuits/{c}/move"),
             ("POST", f"/api/workspaces/{w}/items/{r}/rename"), ("DELETE", f"/api/workspaces/{w}/items/{c}")]
    for method, path in paths:
        assert any(m == method and re.fullmatch(rx, path) for m, rx in settings.CHAT_ALLOWED), path


def test_partner_imports_and_credentials_are_not_for_the_chat():
    for path in ("/api/partners/maker-a/credentials", "/api/partners/maker-a/import", "/api/partners/store"):
        assert not any(re.fullmatch(rx, path) for _, rx in settings.CHAT_ALLOWED)


def test_selection_is_what_the_page_has_open(client):
    w, b, r, c = build(client)
    client.post("/api/selection", json={"workspace": w, "item": c})
    assert client.get("/api/selection").get_json() == {"workspace": w, "item": c}
    assert settings.CHAT_SELECTION() == f"{w}/{c}/"


def test_a_dropped_file_becomes_the_chats_selection(client):
    import io
    w, b, r, c = build(client)
    client.post("/api/selection", json={"workspace": w, "item": c})
    res = client.post("/api/inbox", data={"file": (io.BytesIO(b"reference;description;price\nQ-1;RCD;9\n"), "q.csv")},
                      content_type="multipart/form-data")
    assert res.status_code == 200 and res.get_json()["kind"] == "csv"
    fid = res.get_json()["id"]
    assert client.get("/api/selection").get_json() == {"workspace": w, "item": c, "file": fid}
    assert "Q-1" in client.get(f"/api/inbox/{fid}").get_json()["text"]
    assert client.get("/api/inbox/in-0000000000").status_code == 404
    assert client.get("/api/inbox/nope").status_code == 400
    assert client.delete(f"/api/inbox/{fid}").status_code == 200


def test_a_linked_edge_only_starts_workspaces_for_its_cloud_homes(client, monkeypatch):
    from digitalhome_pro_edge import homes as hm
    from digitalhome_pro_edge.edge import cloud
    calls = []

    def call(path, body, profile=None):
        calls.append(path)
        return {"homes": [{"smartHomeId": "DE-39576-0001", "label": "Main street 1, Town", "linked": True}]}
    monkeypatch.setattr(cloud, "call", call)
    hm.reset()
    got = client.get("/api/cloud-homes").get_json()
    assert got["linked"] and got["homes"][0]["smartHomeId"] == "DE-39576-0001"
    bad = client.post("/api/workspaces", json={"title": "Kitchen", "home": "made-up", "country": "DE"})
    assert bad.status_code == 400 and "Portal" in bad.get_json()["errors"][0]
    ok = client.post("/api/workspaces", json={"title": "Kitchen", "home": "DE-39576-0001", "country": "DE"})
    assert ok.status_code == 200 and ok.get_json()["instance"] == "default"
    assert calls == ["homes"]                      # cached for the page's polling


def test_an_unlinked_edge_starts_no_workspace(client, monkeypatch):
    from digitalhome_pro_edge import homes as hm
    from digitalhome_pro_edge.edge import cloud

    def call(path, body, profile=None):
        raise cloud.NotLinked("not linked")
    monkeypatch.setattr(cloud, "call", call)
    hm.reset()
    assert client.get("/api/cloud-homes").get_json()["linked"] is False
    r = client.post("/api/workspaces", json={"title": "Draft", "home": "rue-des-lilas"})
    assert r.status_code == 400 and "not linked" in r.get_json()["errors"][0]


def test_a_cloud_that_cannot_list_homes_starts_no_workspace(client, monkeypatch):
    from digitalhome_pro_edge import homes as hm
    from digitalhome_pro_edge.edge import cloud

    def call(path, body, profile=None):
        raise cloud.CloudError("down")
    monkeypatch.setattr(cloud, "call", call)
    hm.reset()
    assert client.post("/api/workspaces", json={"title": "K", "home": "demo-house"}).status_code == 400


def test_switching_connection_shows_that_clouds_homes(client, monkeypatch):
    from digitalhome_pro_edge import homes as hm
    from digitalhome_pro_edge.edge import cloud
    current = {"name": "stage"}
    monkeypatch.setattr(cloud, "active_profile", lambda: current["name"])
    monkeypatch.setattr(cloud, "call", lambda path, body, profile=None:
                        {"homes": [{"smartHomeId": f"{current['name']}-home", "label": current["name"]}]})
    hm.reset()
    assert client.get("/api/cloud-homes").get_json()["homes"][0]["smartHomeId"] == "stage-home"
    current["name"] = "prod"
    got = client.get("/api/cloud-homes").get_json()
    assert got["homes"][0]["smartHomeId"] == "prod-home" and got["connection"] == "prod"
