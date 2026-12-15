"""Synthetic tests. No running AutoCAD instance or customer data required."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from magicad_mcp import sandbox
from magicad_mcp.edit import edit_box
from magicad_mcp.policy import (
    check_bounds,
    normalize_change,
    normalize_handle,
    overlaps,
    validate_fields,
)


class InputTests(unittest.TestCase):
    def test_handles(self):
        self.assertEqual(normalize_handle("001afe"), "1AFE")
        for value in ("0", "", "x21", "1 A", "1" * 17):
            with self.assertRaises(ValueError):
                normalize_handle(value)

    def test_fields(self):
        self.assertEqual(validate_fields(["UserVar11"]), ["UserVar11"])
        for value in ([], ["A", "A"], ["__dict__"], ["App.Name"], ["Copy()"]):
            with self.assertRaises(ValueError):
                validate_fields(value)

    def test_geometry(self):
        rect = [1, 2, 3, 5]
        check_bounds(rect)
        self.assertTrue(overlaps(rect, ((0, 0, 9), (1, 2, 10))))
        self.assertFalse(overlaps(rect, ((0, 0, 0), (1, 1, 1))))
        for value in ([1, 2], [1, 2, 0, 3], [0, 0, float("nan"), 4]):
            with self.assertRaises(ValueError):
                check_bounds(value)

    def test_whitelist(self):
        self.assertEqual(normalize_change("IMCDistributionBox", "HeightB", "420.0 mm"), "420 mm")
        for field, value in (
            ("HeightB", "-30"),
            ("WidthB", "1 cm"),
            ("LengthBV", "4.1"),
            ("HeightB", "0"),
            ("HeightB", "10000"),
            ("UserVar15", "\n"),
            ("Description", "%<field>"),
            ("Layer", "B"),
        ):
            with self.assertRaises(ValueError):
                normalize_change("IMCDistributionBox", field, value)
        with self.assertRaises(ValueError):
            normalize_change("IMCDuct", "HeightB", "300")


class ChangeTests(unittest.TestCase):
    def setUp(self):
        self.p = Path("example.dwg")
        self.obj = SimpleNamespace(
            Handle="ABC",
            IFCGuid="0AAAAAAAAAAAAAAAAAAAAA",
            WidthB="440 mm",
            Layer="test",
            ProjectFilePathName="example.epj",
            Document=SimpleNamespace(FullName=str(self.p)),
        )
        doc = SimpleNamespace(
            ReadOnly=False,
            GetVariable=lambda _: 1,
            Layers=SimpleNamespace(Item=lambda _: SimpleNamespace(Lock=False)),
        )
        self.model = SimpleNamespace(
            guard=lambda: None,
            entity=lambda h: (self.obj, "IMCDistributionBox"),
            doc=doc,
            path=self.p,
        )
        self.args = {
            "model": self.model,
            "handle": "ABC",
            "guid": "0AAAAAAAAAAAAAAAAAAAAA",
            "field": "WidthB",
            "expected": "440 mm",
            "value": "450",
        }

    def test_invalid_guid_even_if_identical(self):
        for v in ("0" * 22, "4" + "a" * 21, "A", " ", None):
            self.obj.IFCGuid = v
            with self.assertRaises(ValueError):
                edit_box(**{**self.args, "guid": v})

    @patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="1")
    def test_setter_error_after_commit(self):
        class ComObject:
            writes = 0
            value = "440 mm"

            @property
            def WidthB(self):
                return self.value

            @WidthB.setter
            def WidthB(self, value):
                self.value = value
                self.writes += 1
                raise RuntimeError("after commit")

        obj = ComObject()
        obj.__dict__.update(vars(self.obj))
        self.obj = obj
        with patch("magicad_mcp.edit.validate_copy"):
            r = edit_box(**self.args, apply=True)
        self.assertTrue(r["applied"])
        self.assertIn("warning", r)
        self.assertEqual(obj.writes, 1)

    @patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="1")
    def test_retry_read_only(self):
        from unittest.mock import Mock

        self.model.refresh_after_write = Mock(side_effect=[RuntimeError("busy"), None])
        with patch("magicad_mcp.edit.validate_copy"), patch("magicad_mcp.edit.time.sleep"):
            r = edit_box(**self.args, apply=True)
        self.assertTrue(r["applied"])
        self.assertEqual(self.model.refresh_after_write.call_count, 2)

    def test_preview(self):
        self.assertFalse(edit_box(**self.args)["applied"])
        self.assertEqual(self.obj.WidthB, "440 mm")

    def test_disabled(self):
        with (
            patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="0"),
            self.assertRaises(PermissionError),
        ):
            edit_box(**self.args, apply=True)

    @patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="1")
    def test_refuse_stale_data(self):
        for key, bad in (("expected", "441 mm"), ("guid", "other")):
            with self.assertRaises(ValueError):
                edit_box(**{**self.args, key: bad}, apply=True)
        self.assertEqual(self.obj.WidthB, "440 mm")

    @patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="1")
    def test_read_only(self):
        self.model.doc.ReadOnly = True
        with self.assertRaises(PermissionError):
            edit_box(**self.args, apply=True)

    @patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="1")
    def test_wrong_project(self):
        with (
            patch("magicad_mcp.edit.validate_copy", side_effect=ValueError("mismatch")),
            self.assertRaises(ValueError),
        ):
            edit_box(**self.args, apply=True)
        self.assertEqual(self.obj.WidthB, "440 mm")

    @patch.dict(os.environ, MAGICAD_ALLOW_COPY_EDITS="1")
    def test_readback(self):
        with patch("magicad_mcp.edit.validate_copy"):
            result = edit_box(**self.args, apply=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["after"], "450 mm")
        self.assertFalse(result["saved"])


@unittest.skipUnless(os.name == "nt", "Local fixed Windows drive needed")
class CopyTests(unittest.TestCase):
    def test_canonical_copy_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            alias = root / "directory with spaces"
            alias.mkdir()
            drawing = root / "a.dwg"
            project = root / "p.epj"
            for f in (drawing, project, project.with_suffix(".qpd")):
                f.write_bytes(b"synthetic")
            with patch.dict(os.environ, LOCALAPPDATA=str(alias / "..")):
                meta = sandbox.prepare(drawing, project)
                self.assertEqual(Path(meta["dwg"]), Path(meta["dwg"]).resolve(strict=True))
                sandbox.validate_copy(meta["dwg"], meta["epj"])

    def test_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
            src = Path(tmp) / "source.dwg"
            epj = Path(tmp) / "sample.epj"
            for p in (src, epj, epj.with_suffix(".qpd"), epj.with_suffix(".lin")):
                p.write_bytes(b"synthetic data for file-copy tests only")
            first = sandbox.prepare(src, epj)
            second = sandbox.prepare(src, epj)
            self.assertEqual(len(first["hashes"]), 4)
            self.assertNotEqual(first["dwg"], second["dwg"])
            sandbox.validate_copy(first["dwg"], first["epj"])
            for p, q in ((src, epj), (first["dwg"], epj), (first["dwg"], second["epj"])):
                with self.assertRaises(ValueError):
                    sandbox.validate_copy(p, q)
            os.link(first["dwg"], Path(tmp) / "link.dwg")
            with self.assertRaises(ValueError):
                sandbox.validate_copy(first["dwg"], first["epj"])

    def test_nonlocal(self):
        for x in (r"\\example.invalid\data\demo.dwg", "test.dwg", r"C:\f:other.dwg"):
            with self.assertRaises(ValueError):
                sandbox.local_file(x, {".dwg"})


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        config = StdioServerParameters(command=sys.executable, args=["-m", "magicad_mcp.server"])
        async with stdio_client(config) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            self.assertEqual(len(tools), 10)
            self.assertTrue(tools["magicad_check_project"].annotations.readOnlyHint)
            self.assertTrue(tools["magicad_find"].annotations.readOnlyHint)
            self.assertIn("bounds", tools["magicad_find"].inputSchema["properties"])
            self.assertTrue(tools["magicad_compare"].annotations.readOnlyHint)
            data = {"before": [], "after": [], "fields": ["WidthB"]}
            result = await session.call_tool("magicad_compare", data)
            self.assertFalse(result.isError)
            self.assertEqual(json.loads(result.content[0].text)["before_count"], 0)
            self.assertFalse(tools["magicad_edit_box"].annotations.readOnlyHint)
            self.assertFalse(
                tools["magicad_edit_box"].inputSchema["properties"]["apply"]["default"]
            )
            result = await session.call_tool(
                "magicad_find", {"pid": 1, "dwg": "demo.dwg", "limit": 0}
            )
            self.assertTrue(result.isError)


if __name__ == "__main__":
    unittest.main()
