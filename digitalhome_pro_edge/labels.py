# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 D-LAB-5
"""
labels.py — what each label of a design says, and what to look at first.

The labels themselves are made and printed in DigitalHome.Cloud (darkfactory
ADR 0024): the Portal's Labels page (BUILD → Labels) builds the board strips,
QR labels, tags, cable labels and blank survey tags from the home's
configuration, which this edge publishes. This edge prints nothing.

What stays here is design data, which reaches the cloud with the design:
the text, short line and pictogram of an item (designs.set_label), its phase
(designs.set_phase), and the checks the Labels tab shows next to them.
`layout()` puts each device at the row and module where it sits
(designs.position), numbers the modules as the board does, and keeps the
empty modules as blanks; the Portal's port of it is src/labels/board.ts.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import symbols

PT_MM = 0.3528                         # one typographic point
CHAR_EM = 0.55                         # an average character's width, in em

# The Portal's default sizes, which the length check measures against
DEFAULTS: Dict[str, Any] = {"module_mm": 17.5, "strip_h": 30.0, "font_pt": 7.5, "tag_mm": 20.0, "show_symbol": True}

def _n(v, unit: str) -> str:
    """A value with its unit, or "?" for one a survey has not read yet."""
    return f"{v:g} {unit}" if v is not None else f"? {unit}"


# ---------------------------------------------------------------- what is labelled


def board_labels(design: Dict) -> List[Dict]:
    """The labels of every board in the design's order: each RCD and the
    circuits below it (their own breaker), the circuits below no RCD, then
    the other devices. Each knows its width and, if read, its position."""
    out: List[Dict] = []

    def add(b: Dict, x: Dict, kind: str, modules: int, short: str, detail: str, **extra) -> None:
        out.append({"board": b["label"], "board_tag": b.get("label_short") or "", "board_id": b["id"],
                    "item": x["id"], "kind": kind, "modules": max(1, int(modules or 1)),
                    "title": x.get("label_text") or x["label"], "name": x["label"],
                    "short": x.get("label_short") or short, "detail": detail,
                    "symbol": x.get("symbol") or symbols.default_for(kind, x.get("type", ""), x.get("appliance", "")),
                    "symbol_set": bool(x.get("symbol")), "text_set": bool(x.get("label_text") or x.get("label_short")),
                    "label_text": x.get("label_text", ""), "label_short": x.get("label_short", ""), "derived_short": short,
                    "phase_own": x.get("phase_conductor", ""),
                    "phase": x.get("phase") or x.get("phase_conductor") or "",
                    "row": x.get("row"), "slot": x.get("slot"), "to_verify": bool(x.get("to_verify")), **extra})

    def circuit(b: Dict, c: Dict, upstream: str) -> None:
        detail = f"{_n(c['rated_current'], 'A')} · {_n(c['cross_section'], 'mm²')}" + (f" · {upstream}" if upstream else "")
        add(b, c, "circuit", c.get("modules", 1), _n(c["rated_current"], "A"), detail,
            rated_current=c.get("rated_current"), cross_section=c.get("cross_section"),
            three_phase=bool(c.get("three_phase")))

    for b in design["boards"]:
        for r in b["rcds"]:
            add(b, r, "rcd", r.get("modules", 2),
                f"{_n(r['sensitivity_ma'], 'mA')} {r['rcd_type'] or '?'}",
                f"{_n(r['rated_current'], 'A')} · {_n(r['sensitivity_ma'], 'mA')} · type {r['rcd_type'] or '?'}")
            for c in r["circuits"]:
                circuit(b, c, r["label"])
        for c in b.get("circuits", []):
            circuit(b, c, "")
        for d in b["devices"]:
            if not d.get("modules"):
                continue                                  # upstream of the board (a main breaker): no place on it
            rc = d.get("rated_current")
            add(b, d, d["kind"], d["modules"], f"{rc:g} A" if rc is not None else "",
                f"{rc:g} A" if rc is not None else d["kind"].replace("_", " "))
    return out


def point_labels(design: Dict) -> List[Dict]:
    """A label per point (socket, light, switch, appliance, outlet), with its
    room, and the board, module number and phase of the circuit that feeds
    it: what someone at the outlet needs to switch it off."""
    rooms = {r["id"]: r["label"] for r in design.get("rooms", [])}
    where = {c["item"]: c for b in layout(design) for r in b["rows"] for c in r["cells"] if not c.get("free")}
    out = []
    for b in design["boards"]:
        for c in [c for r in b["rcds"] for c in r["circuits"]] + b.get("circuits", []):
            cell = where.get(c["id"], {})
            for p in c.get("point_list", []):
                out.append({"board": b["label"], "board_tag": b.get("label_short") or "", "board_id": b["id"],
                            "item": p["id"], "kind": "point", "point_kind": p.get("kind", ""),
                            "title": p.get("label_text") or p["label"], "name": p["label"],
                            "short": p.get("label_short") or "", "label_text": p.get("label_text", ""),
                            "label_short": p.get("label_short", ""), "derived_short": "",
                            "symbol": p.get("symbol") or symbols.default_for("point", c.get("type", ""),
                                                                          c.get("appliance", ""), p.get("kind", "")),
                            "symbol_set": bool(p.get("symbol")),
                            "text_set": bool(p.get("label_text") or p.get("label_short")),
                            "room": rooms.get(p.get("room", ""), ""), "circuit": c["label"],
                            "circuit_item": c["id"], "number": numbers(cell) if cell else "",
                            "phase": c.get("phase") or c.get("phase_conductor") or "", "phase_own": "",
                            "to_verify": bool(c.get("to_verify")), "modules": 0})
    return out


def phase_text(phase: str) -> str:
    """ "L1", "L1-L2", "L1-L2-L3" """
    return "-".join(phase[i:i + 2] for i in range(0, len(phase), 2)) if phase else ""


def _three_phase(design: Dict) -> bool:
    return design.get("supply") in ("3N~400V", "3~230V")


def warnings(design: Dict, s: Optional[Dict] = None) -> List[Dict]:
    """What to look at before the labels are made, per label: text that will not fit
    its cell at the chosen size, a rating not read, an item to verify, a
    phase missing on a three-phase supply, two labels that say the same."""
    s = {**DEFAULTS, **(s or {})}
    out = []
    labs = [c for b in layout(design) for r in b["rows"] for c in r["cells"] if not c.get("free")]
    seen: Dict[tuple, str] = {}
    char = s["font_pt"] * PT_MM * CHAR_EM
    for c in labs:
        w: List[Dict] = []
        if c["modules"] == 1:            # upright text: the strip's height, less number, symbol and rating
            room = (s["strip_h"] - 4 - (6 if s["show_symbol"] else 0) - 3) / char
        else:
            room = 2 * (c["modules"] * s["module_mm"] - 1.5) / char      # two lines
        if len(c["title"]) > room:
            w.append({"code": "too_long", "text": f"“{c['title']}” is {len(c['title'])} characters; about "
                                                  f"{int(room)} fit at {s['font_pt']:g} pt"})
        if c["kind"] == "circuit" and c.get("rated_current") is None and not c["text_set"]:
            w.append({"code": "no_rating", "text": "rating not read: the label says “? A”"})
        if c["to_verify"]:
            w.append({"code": "to_verify", "text": "marked to verify on site"})
        if _three_phase(design) and c["kind"] in ("circuit", "rcd") and not c["phase"]:
            w.append({"code": "no_phase", "text": "no phase on a three-phase supply"})
        key = (c["board_id"], c["title"].strip().lower())
        if key in seen:
            w.append({"code": "duplicate", "text": "says the same as another label on this board"})
        seen[key] = c["item"]
        if c.get("first") is None or not c.get("placed"):
            w.append({"code": "position", "text": "position on the board not read"})
        out.append({"item": c["item"], "kind": c["kind"], "board": c["board"], "title": c["title"],
                    "name": c["name"], "short": c["short"], "symbol": c["symbol"], "symbol_set": c["symbol_set"],
                    "text_set": c["text_set"], "label_text": c["label_text"], "label_short": c["label_short"],
                    "derived_short": c["derived_short"], "phase": c["phase"], "phase_own": c["phase_own"],
                    "number": numbers(c), "modules": c["modules"],
                    "warnings": w})
    tag_chars = 2 * (s["tag_mm"] + 2) / (6 * PT_MM * CHAR_EM)
    for p in point_labels(design):
        w = []
        if len(p["title"]) > tag_chars:
            w.append({"code": "too_long", "text": f"“{p['title']}” is {len(p['title'])} characters; about "
                                                  f"{int(tag_chars)} fit on a {s['tag_mm']:g} mm tag"})
        if not p["room"]:
            w.append({"code": "no_room", "text": "no room"})
        out.append({"item": p["item"], "kind": "point", "board": p["board"], "title": p["title"], "name": p["name"],
                    "short": p["short"], "symbol": p["symbol"],
                    "symbol_set": p["symbol_set"], "text_set": p["text_set"], "label_text": p["label_text"],
                    "label_short": p["label_short"], "derived_short": p["room"] or p["circuit"],
                    "phase": p["phase"], "phase_own": "", "number": p["number"], "modules": 0,
                    "point_kind": p["point_kind"], "room": p["room"], "circuit": p["circuit"], "warnings": w})
    return out



def layout(design: Dict) -> List[Dict]:
    """Every board as built: {board, board_id, per, rows: [{row, cells}]}.
    A cell is a device ({**label, start, width, first, last, placed}) or a
    run of empty modules ({free: True, start, width, first, last}); `start`
    counts from 1 in its row, `first`/`last` are the board's own module
    numbers. Devices that do not fit go to an extra row, marked overflow."""
    labels = board_labels(design)
    out = []
    for b in design["boards"]:
        per, nrows = int(b["modules_per_row"]), int(b["rows"])
        taken = [[None] * per for _ in range(nrows)]
        rows: List[List[Dict]] = [[] for _ in range(nrows)]
        mine = [x for x in labels if x["board_id"] == b["id"]]

        def put(r: int, s: int, lab: Dict, placed: bool) -> None:
            for k in range(s, s + lab["modules"]):
                taken[r][k] = lab["item"]
            rows[r].append({**lab, "start": s + 1, "width": lab["modules"], "placed": placed})

        def fits(r: int, s: int, w: int) -> bool:
            return s + w <= per and all(taken[r][k] is None for k in range(s, s + w))

        waiting = []
        for lab in mine:
            r, s = lab.get("row"), lab.get("slot")
            if r and s and 1 <= r <= nrows and fits(r - 1, s - 1, lab["modules"]):
                put(r - 1, s - 1, lab, True)
            else:
                waiting.append(lab)
        overflow: List[Dict] = []
        for lab in waiting:
            spot = next(((r, s) for r in range(nrows) for s in range(per) if fits(r, s, lab["modules"])), None)
            if spot:
                put(*spot, lab, False)
            else:
                overflow.append(lab)
        board_rows = []
        for r in range(nrows):
            cells = sorted(rows[r], key=lambda c: c["start"])
            filled: List[Dict] = []
            pos = 1
            for c in cells + [None]:
                end = c["start"] if c else per + 1
                if end > pos:
                    filled.append({"free": True, "start": pos, "width": end - pos})
                if c:
                    filled.append(c)
                    pos = c["start"] + c["width"]
            for c in filled:
                c["first"] = r * per + c["start"]
                c["last"] = c["first"] + c["width"] - 1
            board_rows.append({"row": r + 1, "cells": filled, "overflow": False})
        if overflow:
            cells, pos = [], 1
            for lab in overflow:
                cells.append({**lab, "start": pos, "width": lab["modules"], "placed": False,
                              "first": None, "last": None})
                pos += lab["modules"]
            board_rows.append({"row": nrows + 1, "cells": cells, "overflow": True})
        out.append({"board": b["label"], "board_id": b["id"], "per": per, "rows": board_rows})
    return out


def numbers(cell: Dict) -> str:
    """The board's module numbers of a cell: "7", "17–19", or "" off the board."""
    if not cell.get("first"):
        return ""
    return str(cell["first"]) if cell["first"] == cell["last"] else f"{cell['first']}–{cell['last']}"


