"""Use the active AutoCAD automation server. Never start, close, or switch drawings."""

import os
import re
import time
from collections import Counter
from pathlib import Path

import pythoncom
import pywintypes
import win32com.client as win
import win32process

from .policy import DEFAULT, check_bounds, normalize_handle, overlaps, validate_fields

PROGID = os.getenv("MAGICAD_ACAD_PROGID", "AutoCAD.Application.24.3")


def connect():
    if not re.fullmatch(r"AutoCAD\.Application(?:\.\d+(?:\.\d+)?)?", PROGID):
        raise ValueError("Invalid AutoCAD ProgID")
    try:
        app = win.GetActiveObject(PROGID)
    except pywintypes.com_error as exc:
        raise RuntimeError(f"No running {PROGID} in this session") from exc
    return app


def identity(app):
    return win32process.GetWindowThreadProcessId(app.HWND)[1]


def collection_size(collection):
    # Dynamic IDispatch wrappers sometimes fail to resolve Count during startup.
    raw = collection._oleobj_
    return fetch(raw, raw.GetIDsOfNames("Count"))


def status():
    # During UI transitions pywin32 can briefly report a missing Count or
    # FullName property. Retry just the status read, never an edit.
    for delay in (0.15, 0.4, None):
        try:
            return _read_status()
        except AttributeError as exc:
            if delay is None:
                raise RuntimeError(
                    "AutoCAD is not ready. Check open dialogs and retry status."
                ) from exc
            time.sleep(delay)


def _read_status():
    app = connect()
    state = {
        "pid": identity(app),
        "progid": PROGID,
        "autocad": app.Version,
        "idle": bool(app.GetAcadState().IsQuiescent),
        "documents": collection_size(app.Documents),
    }
    if not state["idle"] or not state["documents"]:
        return state
    doc = app.ActiveDocument
    state.update(
        dwg=doc.FullName,
        read_only=doc.ReadOnly,
        layout=doc.GetVariable("CTAB"),
        model_entries=collection_size(doc.ModelSpace),
        insunits=doc.GetVariable("INSUNITS"),
        dbmod=doc.GetVariable("DBMOD"),
    )
    try:
        service = app.GetInterfaceObject("MagiComSrv.MagiCAD")
        state["magicad_interface"] = service._oleobj_.GetTypeInfo().GetDocumentation(-1)[0]
        state["magicad_version"] = service.getVersion()
    except (AttributeError, pywintypes.com_error):
        state["warning"] = (
            "MagiComSrv unavailable. Check MagiCAD is loaded. Entity properties may still work."
        )
    return state


def typename(dispatch):
    return dispatch.GetTypeInfo().GetDocumentation(-1)[0]


def catalog(dispatch):
    """Only scalar property getters. No method is callable by supplying its name."""
    info = dispatch.GetTypeInfo()
    readable = {}
    writable = set()
    for i in range(info.GetTypeAttr().cFuncs):
        f = info.GetFuncDesc(i)
        if (
            f.invkind == pythoncom.INVOKE_PROPERTYGET
            and not f.args
            and f.rettype[0]
            in (
                pythoncom.VT_BSTR,
                pythoncom.VT_I4,
                pythoncom.VT_INT,
                pythoncom.VT_BOOL,
                pythoncom.VT_R8,
                pythoncom.VT_R4,
                pythoncom.VT_I2,
                pythoncom.VT_UI4,
                pythoncom.VT_I8,
            )
        ):
            name = info.GetNames(f.memid)[0]
            readable[name] = f.memid
        if f.invkind == pythoncom.INVOKE_PROPERTYPUT:
            writable.add(f.memid)
    return readable, sorted(k for k, v in readable.items() if v in writable)


def fetch(dispatch, dispid):
    return dispatch.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYGET, True)


def missing(value):
    return value is None or (isinstance(value, str) and not value.strip())


class Model:
    def __init__(self, pid, dwg):
        self.app = connect()
        self.pid = pid
        self.path = Path(dwg)
        if not self.path.is_absolute() or self.path.suffix.lower() != ".dwg":
            raise ValueError("Use the full DWG path returned by magicad_status")
        self.guard()
        self.doc = self.app.ActiveDocument
        self.space = self.doc.ModelSpace
        self.size = collection_size(self.space)
        self.ids = {}

    def guard(self, *, after_write=False):
        if (
            identity(self.app) != self.pid
            or not self.app.GetAcadState().IsQuiescent
            or not collection_size(self.app.Documents)
        ):
            raise RuntimeError("AutoCAD PID mismatch, no open drawing or AutoCAD is busy")
        current = self.app.ActiveDocument
        if Path(current.FullName) != self.path or current.GetVariable("CMDACTIVE") != 0:
            raise RuntimeError("Active drawing changed or command in progress")
        if hasattr(self, "space"):
            if self.space.ObjectID != current.ModelSpace.ObjectID:
                raise RuntimeError("Model space changed during request")
            size = collection_size(self.space)
            if after_write:
                # A native edit can regenerate dependent entities. Recheck target separately.
                self.size = size
            elif size != self.size:
                raise RuntimeError("Model changed during request. Inspect again")

    def refresh_after_write(self):
        self.guard(after_write=True)

    def bounding_box(self, raw, api):
        # Direct IDispatch avoids late-bound wrapper/type library setup per scanned entity.
        if not hasattr(self, "_bounds_ids"):
            self._bounds_ids = {}
        if api not in self._bounds_ids:
            self._bounds_ids[api] = raw.GetIDsOfNames("GetBoundingBox")
        out = (pythoncom.VT_BYREF | pythoncom.VT_VARIANT, pythoncom.PARAMFLAG_FOUT)
        return raw.InvokeTypes(
            self._bounds_ids[api], 0, pythoncom.DISPATCH_METHOD, (pythoncom.VT_VOID, 0), (out, out)
        )

    def entity(self, handle):
        h = normalize_handle(handle)
        entity = self.doc.HandleToObject(h)
        if (
            entity.Handle.upper() != h
            or entity.OwnerID != self.space.ObjectID
            or Path(entity.Document.FullName) != self.path
        ):
            raise ValueError("Handle is not a top-level entity in this model space")
        interface = typename(entity._oleobj_)
        if not interface.startswith("IMC") or not entity.ObjectName.upper().startswith("MAGI"):
            raise ValueError(f"{h} exposes {interface} only ({entity.ObjectName})")
        return entity, interface

    def schema(self, handle):
        entity, interface = self.entity(handle)
        fields, put = catalog(entity._oleobj_)
        return {
            "interface": interface,
            "readable": sorted(fields),
            "com_setters": put,
            "note": "Setters are type information, not permission to change properties.",
        }

    def values(self, raw, interface, fields, explicit=True):
        if interface not in self.ids:
            self.ids[interface] = catalog(raw)[0]
        mapping = self.ids[interface]
        props = {}
        unavailable = []
        for key in fields:
            if key not in mapping:
                if explicit:
                    unavailable.append(key)
                continue
            try:
                value = fetch(raw, mapping[key])
            except pywintypes.com_error as e:
                if e.hresult not in (-2147352567, -2147467259, -2147352573):
                    raise
                unavailable.append(key)
                continue
            if explicit or value not in (None, ""):
                props[key] = value
        if unavailable:
            props["_unavailable"] = unavailable
        return props

    def read(self, handles, fields=None, bounds=False):
        if not 1 <= len(handles) <= 40:
            raise ValueError("Expected 1–40 handles")
        keys = DEFAULT if fields is None else validate_fields(fields)
        result = []
        for h in handles:
            entity, api = self.entity(h)
            row = {
                "handle": entity.Handle,
                "interface": api,
                "layer": entity.Layer,
                "object_name": entity.ObjectName,
                "properties": self.values(entity._oleobj_, api, keys, fields is not None),
            }
            if bounds:
                row["bounds_wcs"] = entity.GetBoundingBox()
            result.append(row)
        return {"items": result}

    def scan(self):
        # IEnumVARIANT.Next avoids creating thousands of dynamic Python COM wrappers.
        if not self.size:
            return
        enum = self.space._oleobj_.Invoke(-4, 0, 3, True).QueryInterface(pythoncom.IID_IEnumVARIANT)
        total = 0
        while total < self.size:
            self.guard()
            wanted = min(128, self.size - total)
            try:
                batch = enum.Next(wanted)
            except pywintypes.com_error as exc:
                raise RuntimeError(
                    f"AutoCAD interrupted scan at {total}/{self.size} ({exc.hresult}). "
                    "No partial totals returned. Check AutoCAD and stop concurrent automation."
                ) from exc
            if len(batch) != wanted:
                raise RuntimeError(f"Incomplete scan ({total + len(batch)} / {self.size})")
            for raw in batch:
                total += 1
                yield raw, typename(raw)
        self.guard()

    def inventory(self):
        kinds = Counter()
        other = Counter()
        sample = {}
        for raw, api in self.scan():
            if api.startswith("IMC"):
                kinds[api] += 1
                if api not in sample:
                    sample[api] = fetch(raw, raw.GetIDsOfNames("Handle"))
            elif api == "IAcadEntity":
                name = fetch(raw, raw.GetIDsOfNames("ObjectName"))
                other[name] += 1
        return {
            "model_entries": self.size,
            "typed_count": sum(kinds.values()),
            "types": [
                {"interface": k, "count": v, "sample_handle": sample[k]}
                for k, v in kinds.most_common()
            ],
            "generic_entities": dict(other),
            "scope": "Top-level model space. No nested blocks or xrefs.",
        }

    def query(
        self,
        interfaces=None,
        system=None,
        layer=None,
        rect=None,
        fields=None,
        offset=0,
        limit=20,
        group_by=None,
        bounds=False,
    ):
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid page")
        if interfaces is not None and not interfaces:
            raise ValueError("Pass exact interface names, or omit interfaces")
        check_bounds(rect)
        groups = Counter()
        samples = {}
        rows = []
        matches = 0
        names = DEFAULT if fields is None else validate_fields(fields)
        if group_by is not None:
            validate_fields(group_by)
            if not interfaces or len(group_by) > 6:
                raise ValueError("Specify interfaces and 1–6 grouping fields")
        rejected = 0
        for raw, api in self.scan():
            if not api.startswith("IMC") or (interfaces and api not in interfaces):
                continue
            if layer and layer.casefold() not in fetch(raw, raw.GetIDsOfNames("Layer")).casefold():
                continue
            box = self.bounding_box(raw, api) if rect is not None else None
            if rect is not None and not overlaps(rect, box):
                continue
            if system is not None:
                code = self.values(raw, api, ["SystemUserCode"]).get("SystemUserCode")
                if missing(code) or not isinstance(code, str):
                    rejected += 1
                    continue
                if code.casefold() != system.casefold():
                    continue
            matches += 1
            if group_by:
                vals = self.values(raw, api, group_by)
                group = tuple(vals.get(k) for k in group_by)
                if "_unavailable" in vals or any(missing(v) for v in group):
                    rejected += 1
                    matches -= 1
                    continue
                groups[group] += 1
                if group not in samples:
                    samples[group] = fetch(raw, raw.GetIDsOfNames("Handle"))
            elif offset < matches <= offset + limit:
                rows.append(
                    {
                        "handle": fetch(raw, raw.GetIDsOfNames("Handle")),
                        "interface": api,
                        "layer": fetch(raw, raw.GetIDsOfNames("Layer")),
                        "properties": self.values(raw, api, names, fields is not None),
                    }
                )
                if bounds:
                    if box is None:
                        box = self.bounding_box(raw, api)
                    rows[-1]["bounds_wcs"] = box
        if group_by:
            rows = [
                {"values": dict(zip(group_by, key)), "count": n, "sample_handle": samples[key]}
                for key, n in groups.most_common()[offset : offset + limit]
            ]
        count = len(groups) if group_by else matches
        return {
            "matched_objects": matches,
            "skipped_missing_property": rejected,
            "total_rows": count,
            "items": rows,
            "next_offset": offset + limit if offset + limit < count else None,
        }
