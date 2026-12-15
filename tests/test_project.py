import unittest
from unittest.mock import Mock

from magicad_mcp.project import check_project


class LinkTest(unittest.TestCase):
    path = r"C:\sample\test.epj"

    def run_check(self, *rows, storey=None):
        model = Mock()
        model.read.return_value = {
            "items": [{"handle": str(i + 1), "properties": r} for i, r in enumerate(rows)]
        }
        hs = [f"0{i + 1}" for i in range(len(rows))]
        return check_project(model, hs, self.path, storey)

    def test_match(self):
        r = self.run_check(
            {"ProjectFilePathName": "c:/SAMPLE/test.EPJ", "StoreyName": "L2"}, storey="L2"
        )
        self.assertTrue(r["all_match"])
        self.assertEqual(r["counts"], {"match": 1})

    def test_mixed(self):
        r = self.run_check(
            {"ProjectFilePathName": self.path},
            {"ProjectFilePathName": ""},
            {"ProjectFilePathName": r"C:\other\test.epj"},
            {"_unavailable": ["ProjectFilePathName"]},
        )
        self.assertFalse(r["all_match"])
        self.assertEqual(
            r["counts"], {"match": 1, "other_project": 1, "empty": 1, "unavailable": 1}
        )

    def test_storey(self):
        r = self.run_check(
            {"ProjectFilePathName": self.path, "StoreyName": "B1"},
            {"ProjectFilePathName": self.path},
            storey="L2",
        )
        self.assertEqual(r["counts"], {"other_storey": 2})

    def test_validation(self):
        for hs, p in (
            ([], self.path),
            (["01", "1"], self.path),
            (["A"], "test.epj"),
            (["A"], r"C:\sample\bad.qpd"),
            (["A"], r"C:\..\test.epj"),
        ):
            with self.assertRaises(ValueError):
                check_project(Mock(), hs, p)

    def test_partial_read(self):
        m = Mock()
        m.read.return_value = {"items": []}
        with self.assertRaises(RuntimeError):
            check_project(m, ["F"], self.path)
