"""A single compare-and-set on a sandbox object. No implicit Save/Close/Undo."""

import os
from pathlib import Path

from .policy import normalize_change
from .sandbox import validate_copy


def edit_box(model, handle, guid, field, expected, value, apply=False):
    if apply and os.getenv("MAGICAD_ALLOW_COPY_EDITS") != "1":
        raise PermissionError(
            "Copy edits disabled. Enable MAGICAD_ALLOW_COPY_EDITS=1 at server startup."
        )
    model.guard()
    obj, api = model.entity(handle)
    target = normalize_change(api, field, value)
    if not guid or obj.IFCGuid != guid:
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
    try:
        setattr(obj, field, target)
        model.guard()
        check, kind = model.entity(handle)
        actual = getattr(check, field)
        if kind != api or check.IFCGuid != guid or actual != target:
            raise RuntimeError(f"Readback differs: {actual!r}")
    except Exception as exc:
        raise RuntimeError(
            f"Possible partial edit. Inspect the copy before retrying. {exc}"
        ) from exc
    return dict(result, applied=True, after=actual)
