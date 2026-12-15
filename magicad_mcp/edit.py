"""A single compare-and-set on a sandbox object. No implicit Save/Close/Undo."""

import os
import time
from pathlib import Path

from .policy import normalize_change, valid_guid
from .sandbox import validate_copy


def edit_box(model, handle, guid, field, expected, value, apply=False):
    if apply and os.getenv("MAGICAD_ALLOW_COPY_EDITS") != "1":
        raise PermissionError(
            "Copy edits disabled. Enable MAGICAD_ALLOW_COPY_EDITS=1 at server startup."
        )
    model.guard()
    obj, api = model.entity(handle)
    target = normalize_change(api, field, value)
    if not valid_guid(guid) or obj.IFCGuid != guid:
        raise ValueError("IFC GUID mismatch")
    old = getattr(obj, field)
    if old != expected:
        raise ValueError(f"Stale property. Read {field} again")
    result = {
        "handle": obj.Handle,
        "guid": guid,
        "field": field,
        "before": old,
        "proposed": target,
        "applied": False,
        "saved": False,
    }
    if not apply:
        return result
    if model.doc.ReadOnly or model.doc.GetVariable("WRITESTAT") != 1:
        raise PermissionError("Drawing is read-only")
    validate_copy(model.path, obj.ProjectFilePathName)
    if model.doc.Layers.Item(obj.Layer).Lock:
        raise PermissionError("Locked layer")
    model.guard()
    if (
        Path(obj.Document.FullName) != model.path
        or obj.IFCGuid != guid
        or getattr(obj, field) != expected
    ):
        raise RuntimeError("Object changed since preflight")
    if target == old:
        return dict(result, after=old)
    error = None
    try:
        setattr(obj, field, target)
    except Exception as exc:  # noqa: BLE001 - COM may raise after committing a write
        # A COM setter can fail after applying its value. Never replay a write.
        error = exc
    for delay in (0, 0.15, 0.4):
        if delay:
            time.sleep(delay)
        try:
            refresh = getattr(model, "refresh_after_write", model.guard)
            refresh()
            check, kind = model.entity(handle)
            if (
                kind != api
                or check.IFCGuid != guid
                or Path(check.Document.FullName) != model.path
                or check.Handle != result["handle"]
            ):
                raise RuntimeError("Identity changed during readback")
            actual = getattr(check, field)
            if actual != target:
                raise RuntimeError(f"Readback differs: {actual!r}")
            model.guard()
            if error is not None:
                result["warning"] = "Setter raised, but the new value was verified by readback."
            return dict(result, applied=True, after=actual)
        except Exception as exc:  # noqa: BLE001 - COM may raise after committing a write
            last = exc
    raise RuntimeError(f"Write not verified. Inspect the copy before retrying. {last}") from last
