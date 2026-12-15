"""Model-space query tests with a small fake IDispatch implementation."""

import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, call, patch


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
class ScanTests(unittest.TestCase):
    def setUp(self):
        from magicad_mcp.cad import Model

        self.m = Model.__new__(Model)
        self.m.size = 129
        self.m.guard = Mock()
        self.m.space = Mock()
        self.next = self.m.space._oleobj_.Invoke.return_value.QueryInterface.return_value.Next

    @patch("magicad_mcp.cad.typename", return_value="IAcadLine")
    def test_exact_batch_size(self, _typename):
        self.next.side_effect = [tuple(range(128)), (128,)]
        self.assertEqual([obj for obj, _ in self.m.scan()], list(range(129)))
        self.assertEqual(self.next.call_args_list, [call(128), call(1)])

    def test_empty_model(self):
        self.m.size = 0
        self.assertEqual(list(self.m.scan()), [])
        self.m.space._oleobj_.Invoke.assert_not_called()

    @patch("magicad_mcp.cad.typename", return_value="IAcadLine")
    def test_interrupted_scan(self, _typename):
        import pywintypes

        for last in [(), pywintypes.com_error(-2147467259, "test failure", None, None)]:
            self.next.side_effect = [tuple(range(128)), last]
            with self.assertRaisesRegex(RuntimeError, r"scan"):
                self.m.inventory()

    def test_session_lock(self):
        from magicad_mcp.worker import cad_session

        name = "Local\\MagiCAD-MCP-test-" + uuid.uuid4().hex

        def claim():
            with cad_session(name):
                return True

        with ThreadPoolExecutor(max_workers=1) as pool:
            with cad_session(name), self.assertRaisesRegex(RuntimeError, "Another MagiCAD MCP"):
                pool.submit(claim).result(timeout=3)
            self.assertTrue(pool.submit(claim).result(timeout=3))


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

    @patch("magicad_mcp.cad.win.Dispatch")
    def test_bounds_for_page_only(self, dispatch):
        box = ((0, 0, 0), (1, 1, 1))
        dispatch.return_value.GetBoundingBox.return_value = box
        result = self.m.query(fields=["WidthB"], bounds=True, offset=1, limit=1)
        self.assertEqual(result["items"][0]["bounds_wcs"], box)
        dispatch.assert_called_once()
        dispatch.reset_mock()
        result = self.m.query(fields=["WidthB"], bounds=True, rect=[0, 0, 1, 1])
        self.assertEqual(dispatch.call_count, 5)
        self.assertEqual(result["matched_objects"], 5)
        self.assertNotIn("bounds_wcs", self.m.query(fields=["WidthB"])["items"][0])
