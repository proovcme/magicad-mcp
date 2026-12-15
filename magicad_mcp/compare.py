"""Compare two sets of exported MagiCAD rows without touching AutoCAD."""

import re
from collections import Counter, defaultdict

from .policy import normalize_handle, validate_fields

# Compressed IFC identifiers use a case-sensitive 64-character alphabet.
GUID = re.compile(r"[0-3][0-9A-Za-z_$]{21}")


def _index(rows, side, issues):
    index = defaultdict(list)
    handles = set()
    for row in rows:
        handle = normalize_handle(row["handle"])
        if handle in handles:
            raise ValueError(f"Repeated handle in {side}. Check for overlapping pages.")
        handles.add(handle)
        guid = row["properties"].get("IFCGuid")
        if not isinstance(guid, str) or not GUID.fullmatch(guid) or guid == "0" * 22:
            issues.append({"status": "invalid_guid", "side": side, "handle": handle})
        else:
            index[guid].append(row)
    return index


def compare(before, after, fields, offset=0, limit=30):
    """Match only unambiguous GUIDs. Missing properties never count as equal."""
    validate_fields(fields)
    if "IFCGuid" in fields:
        raise ValueError("IFCGuid is the join key. Select other fields to compare.")
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Invalid page")
    issues = []
    left = _index(before, "before", issues)
    right = _index(after, "after", issues)
    unchanged = 0
    for guid in sorted(left.keys() | right.keys()):
        old, new = left[guid], right[guid]
        info = {
            "guid": guid,
            "before_handles": [x["handle"] for x in old],
            "after_handles": [x["handle"] for x in new],
        }
        if len(old) > 1 or len(new) > 1:
            info["status"] = "ambiguous_guid"
        elif not old or not new:
            info["status"] = "only_before" if old else "only_after"
        elif old[0]["interface"] != new[0]["interface"]:
            info["status"] = "interface_mismatch"
        else:
            a, b = old[0]["properties"], new[0]["properties"]
            missing = []
            changes = {}
            for key in fields:
                if a.get(key) is None or b.get(key) is None:
                    missing.append(key)
                elif type(a[key]) is not type(b[key]) or a[key] != b[key]:
                    changes[key] = {"before": a[key], "after": b[key]}
            if not missing and not changes:
                unchanged += 1
                continue
            info.update(
                status="incomplete" if missing else "changed", changes=changes, unavailable=missing
            )
        issues.append(info)
    return {
        "before_count": len(before),
        "after_count": len(after),
        "unchanged_pairs": unchanged,
        "issue_counts": dict(Counter(x["status"] for x in issues)),
        "items": issues[offset : offset + limit],
        "next_offset": offset + limit if offset + limit < len(issues) else None,
    }
