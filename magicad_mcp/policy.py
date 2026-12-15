"""Conservative field and edit policies, independent of COM."""

import math
import re

DEFAULT = [
    "PartType",
    "StoreyName",
    "SystemUserCode",
    "SystemName",
    "Description",
    "ProductTypeName",
    "UserCode",
    "IFCGuid",
    "PositionOfPartFCS",
    "WidthB",
    "LengthBV",
    "HeightB",
    "Diameter",
    "DOut",
    "DIn",
    "Width",
    "Height",
    "Length",
    "AirDeviceConnectionSize",
    "Flow",
    "CoolingPowerCB",
]
FIELDS = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,80}")
HANDLE = re.compile(r"[0-9a-fA-F]{1,16}")
GUID = re.compile(r"[0-3][0-9A-Za-z_$]{21}")


def valid_guid(value):
    return isinstance(value, str) and bool(GUID.fullmatch(value)) and value != "0" * 22


BOX = {"WidthB", "HeightB", "LengthBV"}
TEXT = {"Description", "UserVar15"}


def validate_fields(names):
    if not 1 <= len(names) <= 40 or len(set(names)) != len(names):
        raise ValueError("Request 1–40 distinct property names")
    if not all(FIELDS.fullmatch(s) for s in names):
        raise ValueError("Invalid property name")
    return names


def normalize_handle(value):
    if not HANDLE.fullmatch(value) or int(value, 16) == 0:
        raise ValueError("Expected a nonzero hexadecimal DWG handle")
    return value.upper().lstrip("0")


def normalize_change(interface, field, value):
    if interface != "IMCDistributionBox":
        raise ValueError("Edits are limited to IMCDistributionBox")
    if field in BOX:
        match = re.fullmatch(r"([1-9]\d{0,3})(?:\.0+)?(?: *mm)?", value.strip())
        if not match:
            raise ValueError("Use a positive whole millimetre value, 1 to 9999 mm")
        return match[1] + " mm"
    if field not in TEXT:
        raise ValueError("Field not editable")
    if len(value) > 120 or any(not c.isprintable() for c in value) or "%<" in value:
        raise ValueError("Only plain single-line text up to 120 characters")
    return value


def check_bounds(rect):
    if rect is not None and (
        len(rect) != 4
        or not all(math.isfinite(x) for x in rect)
        or rect[0] > rect[2]
        or rect[1] > rect[3]
    ):
        raise ValueError("Expected [xmin, ymin, xmax, ymax] in model WCS")


def overlaps(rect, bounds):
    low, high = bounds
    return low[0] <= rect[2] and high[0] >= rect[0] and low[1] <= rect[3] and high[1] >= rect[1]
