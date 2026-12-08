# SPDX-License-Identifier: GPL-3.0-or-later
"""The Labels tab: what a label says (overrides, pictograms, phases), its
warnings and its routes. The labels are made in the Portal (ADR 0024).
Invented data."""

from __future__ import annotations

import re

import pytest

from digitalhome_pro_edge import app as web
from digitalhome_pro_edge import designs as dz
from digitalhome_pro_edge import labels as lb
from digitalhome_pro_edge import symbols
from digitalhome_pro_edge.core import version
from digitalhome_pro_edge.edge import settings



@pytest.fixture
def d(tmp_path):
    return dz.Designs(dz.WorkspaceKB(tmp_path))


@pytest.fixture
def house(d):
    ws = d.new_workspace("Haus", "DE-00000-ABC1-01", country="DE")["workspace"]
    b = d.add_board(ws, "UV", rows=1, modules_per_row=12)["id"]
    r = d.add_rcd(ws, b, "FI 1", poles=4)["id"]
    light = d.add_circuit(ws, rcd=r, label="Licht Wohnzimmer und Flur und Treppenhaus oben", circuit_type="lighting",
                          rated_current=10, cross_section=1.5)["id"]
    wash = d.add_circuit(ws, rcd=r, label="Waschmaschine", circuit_type="dedicated", appliance="washing_machine",
                         rated_current=16, cross_section=2.5)["id"]
    hob = d.add_circuit(ws, rcd=r, label="Herd", circuit_type="cooking", rated_current=16, cross_section=2.5,
                        poles=3)["id"]
    return ws, b, r, light, wash, hob


def by_item(labels):
    return {x["item"]: x for x in labels}


def test_pictograms_follow_the_design_and_an_override_wins(d, house):
    ws, b, r, light, wash, hob = house
    labs = by_item(lb.board_labels(d.design(ws)))
    assert (labs[r]["symbol"], labs[light]["symbol"], labs[wash]["symbol"], labs[hob]["symbol"]) == \
        ("rcd", "lighting", "washing_machine", "hob")
    d.set_label(ws, wash, text="WaMa Keller", short="16 A B", symbol="dryer")
    lab = by_item(lb.board_labels(d.design(ws)))[wash]
    assert (lab["title"], lab["short"], lab["symbol"], lab["name"]) == ("WaMa Keller", "16 A B", "dryer", "Waschmaschine")
    d.set_label(ws, wash, text="", symbol="")                        # back to the design's; short stays
    lab = by_item(lb.board_labels(d.design(ws)))[wash]
    assert (lab["title"], lab["short"], lab["symbol"]) == ("Waschmaschine", "16 A B", "washing_machine")
    with pytest.raises(ValueError):
        d.set_label(ws, wash, symbol="rocket")
    with pytest.raises(ValueError):
        d.set_label(ws, wash, text="x" * 61)
    assert len(symbols.ALL) >= 22 and all(symbols.svg(s["id"]).startswith("<svg") for s in symbols.ALL)


def test_warnings_name_what_to_look_at_first(d, house):
    ws, b, r, light, wash, hob = house
    d.add_circuit(ws, rcd=r, label="Waschmaschine", rated_current=16)       # the same text twice
    got = {x["item"]: {w["code"] for w in x["warnings"]} for x in lb.warnings(d.design(ws))}
    assert "too_long" in got[light]                                 # a 1-module cell, upright text
    assert "no_phase" in got[light] and "no_phase" in got[r]        # 3N~400V, nothing set
    assert any("duplicate" in v for v in got.values())
    d.set_phase(ws, r, "L1L2L3")
    d.set_phase(ws, light, "L2")
    got = {x["item"]: {w["code"] for w in x["warnings"]} for x in lb.warnings(d.design(ws))}
    assert "no_phase" not in got[light] and "no_phase" not in got[r]
    fr = d.new_workspace("FR", "FR-00000-ABC1-01")["workspace"]
    fb = d.add_board(fr, "TD")["id"]
    fc = d.add_circuit(fr, rcd=d.add_rcd(fr, fb, "30 mA")["id"], label="Prises", rated_current=20)["id"]
    assert "no_phase" not in {w["code"] for w in by_item(lb.warnings(d.design(fr)))[fc]["warnings"]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DHPRO_EDGE_EDGE_STATE", str(tmp_path / "cloud.json"))
    monkeypatch.setenv("DHPRO_EDGE_EDGE_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(version, "UPDATE_CHECK", False)
    monkeypatch.setattr(web, "_designs", None)
    from digitalhome_pro_edge import homes as hm
    from digitalhome_pro_edge.edge import cloud
    monkeypatch.setattr(cloud, "call", lambda path, body, profile=None:
                        {"homes": [{"smartHomeId": "demo-house", "label": "Demo house"}]})
    hm.reset()
    web.app.config["TESTING"] = True
    yield web.app.test_client()
    hm.reset()


def test_the_wizard_routes(client):
    w = client.post("/api/workspaces", json={"title": "Board", "home": "demo-house", "country": "BE"}).get_json()["workspace"]
    b = client.post(f"/api/workspaces/{w}/boards", json={"label": "Main", "rows": 1, "modules_per_row": 13}).get_json()["id"]
    r = client.post(f"/api/workspaces/{w}/rcds", json={"board": b, "label": "300 mA", "sensitivity_ma": 300,
                                                       "poles": 4}).get_json()["id"]
    c = client.post(f"/api/workspaces/{w}/circuits", json={"rcd": r, "label": "Prises", "circuit_type": "socket",
                                                         "rated_current": 16, "poles": 2}).get_json()["id"]
    draft = client.get(f"/api/workspaces/{w}/labels").get_json()
    assert draft["supply"] == "" and draft["portal"] is None and len(draft["labels"]) == 2
    assert client.post(f"/api/workspaces/{w}/items/{c}/phase", json={"phase": "L1L2"}).status_code == 400  # no supply
    assert client.post(f"/api/workspaces/{w}", json={"supply": "3~230V"}).status_code == 200
    assert client.post(f"/api/workspaces/{w}/items/{c}/phase", json={"phase": "L1L2"}).status_code == 200
    assert client.post(f"/api/workspaces/{w}/items/{c}/label", json={"text": "Prises cuisine"}).status_code == 200
    again = {x["item"]: x for x in client.get(f"/api/workspaces/{w}/labels").get_json()["labels"]}
    assert again[c]["title"] == "Prises cuisine" and again[c]["phase_own"] == "L1L2"
    assert client.get(f"/api/workspaces/{w}/phase-plan").get_json()["supply"] == "3~230V"
    assert {x["id"] for x in client.get("/api/symbols").get_json()} == symbols.IDS
    assert client.get("/symbols/socket.svg").mimetype == "image/svg+xml"
    assert client.get("/symbols/nope.svg").status_code == 404


def test_the_chat_may_propose_labels_and_phases():
    ws, item = "ws-abcdefgh", "circuit-abcdefgh"
    for path in (f"/api/workspaces/{ws}/items/{item}/label", f"/api/workspaces/{ws}/items/{item}/phase"):
        assert any(m == "POST" and re.fullmatch(rx, path) for m, rx in settings.CHAT_ALLOWED), path


def test_points_carry_their_room_circuit_and_phase(d, house):
    ws, b, r, light, wash, hob = house
    kitchen = d.add_room(ws, "Küche")["id"]
    p = d.add_point(ws, wash, "socket", "Steckdose Spüle", room=kitchen)["id"]
    sw = d.add_point(ws, light, "switch", "Schalter Flur")["id"]
    d.set_phase(ws, wash, "L3")
    pts = {x["item"]: x for x in lb.point_labels(d.design(ws))}
    assert pts[p]["room"] == "Küche" and pts[p]["symbol"] == "socket" and pts[p]["phase"] == "L3"
    assert pts[sw]["symbol"] == "switch" and pts[sw]["circuit"].startswith("Licht")
    rows = {x["item"]: x for x in lb.warnings(d.design(ws))}
    assert rows[p]["kind"] == "point" and rows[p]["room"] == "Küche"
    assert "no_room" in {w["code"] for w in rows[sw]["warnings"]}
