"""Inspect the project references exposed by selected MagiCAD objects."""

from collections import Counter
from pathlib import PureWindowsPath

from .policy import normalize_handle


def _path(text):
    if not isinstance(text, str) or not text.strip() or "\0" in text:
        return None
    p = PureWindowsPath(text)
    if not p.is_absolute() or p.suffix.lower() != ".epj" or ".." in p.parts:
        return None
    return p


def check_project(model, handles, expected_epj, expected_storey=None):
    """Compare path strings without resolving or opening untrusted drawing paths."""
    epj = _path(expected_epj)
    if epj is None:
        raise ValueError("Provide the full expected EPJ path")
    if expected_storey is not None and not expected_storey.strip():
        raise ValueError("Expected storey must not be blank")
    ids = [normalize_handle(h) for h in handles]
    if not 1 <= len(ids) <= 40 or len(set(ids)) != len(ids):
        raise ValueError("Request 1–40 distinct handles")
    fields = ["ProjectFilePathName", "StoreyName", "SystemUserCode", "IFCGuid"]
    rows = model.read(ids, fields)["items"]
    if [r["handle"] for r in rows] != ids:
        raise RuntimeError("Readback handle mismatch")
    counts = Counter()
    for row in rows:
        props = row["properties"]
        name = props.get(fields[0])
        if fields[0] not in props or fields[0] in props.get("_unavailable", []):
            state = "unavailable"
        elif not name or not str(name).strip():
            state = "empty"
        elif _path(name) != epj:
            state = "other_project"
        elif expected_storey is not None and props.get("StoreyName") != expected_storey:
            state = "other_storey"
        else:
            state = "match"
        row["link_state"] = state
        counts[state] += 1
    return {
        "checked": len(rows),
        "all_match": counts["match"] == len(rows),
        "counts": dict(counts),
        "items": rows,
        "scope": "Reported properties of requested handles only. No file or write validation.",
    }
