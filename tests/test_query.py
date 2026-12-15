"""Model-space query tests with a small fake IDispatch implementation."""

import os
import unittest


class Entity:
    def __init__(self, handle, system, width):
        self.data = {
            "Handle": handle,
            "SystemUserCode": system,
            "WidthB": width,
            "Layer": "Ducting",
        }

    def GetIDsOfNames(self, name):
        return name

    def Invoke(self, key, *_args):
        return self.data[key]


@unittest.skipUnless(os.name == "nt", "pywin32 required")
class QueryTests(unittest.TestCase):
    def setUp(self):
        from magicad_mcp.cad import Model

        self.m = Model.__new__(Model)
        self.m.ids = {
            "IMCDistributionBox": {"WidthB": "WidthB", "SystemUserCode": "SystemUserCode"},
            "IMCDuct": {"SystemUserCode": "SystemUserCode"},
        }
        fixture = [
            (Entity("A", "SA", "440 mm"), "IMCDistributionBox"),
            (Entity("B", "sa", "440 mm"), "IMCDistributionBox"),
            (Entity("C", "EA", "440 mm"), "IMCDistributionBox"),
            (Entity("D", "SA", "640 mm"), "IMCDistributionBox"),
            (Entity("E", "SA", None), "IMCDuct"),
            (Entity("F", "SA", None), "IAcadLine"),
        ]
        self.m.scan = lambda: iter(fixture)
        self.m.size = len(fixture)

    def test_inventory(self):
        result = self.m.inventory()
        self.assertEqual(result["typed_count"], 5)
        self.assertEqual(result["types"][0]["count"], 4)

    def test_paging(self):
        args = {
            "interfaces": ["IMCDistributionBox"],
            "layer": "duct",
            "fields": ["WidthB"],
            "system": "SA",
            "limit": 2,
        }
        page = self.m.query(**args)
        self.assertEqual(page["matched_objects"], 3)
        self.assertEqual(page["next_offset"], 2)
        self.assertEqual([x["handle"] for x in page["items"]], ["A", "B"])
        last = self.m.query(**args, offset=page["next_offset"])
        self.assertEqual(last["items"][0]["handle"], "D")
        self.assertIsNone(last["next_offset"])

    def test_schedule(self):
        page = self.m.query(
            interfaces=["IMCDistributionBox", "IMCDuct"], system="SA", group_by=["WidthB"]
        )
        self.assertEqual(page["matched_objects"], 3)
        self.assertEqual(page["skipped_missing_property"], 1)
        self.assertEqual([r["count"] for r in page["items"]], [2, 1])
        self.assertEqual(page["items"][0]["values"], {"WidthB": "440 mm"})

    def test_missing_fields(self):
        page = self.m.query(interfaces=["IMCDuct"], fields=["WidthB"])
        self.assertEqual(page["items"][0]["properties"]["_unavailable"], ["WidthB"])
