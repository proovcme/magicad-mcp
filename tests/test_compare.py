import unittest

from magicad_mcp.compare import compare


def row(handle="A", guid="1" * 22, width="100 mm"):
    return {
        "handle": handle,
        "interface": "IMCDistributionBox",
        "properties": {"IFCGuid": guid, "WidthB": width},
    }


class CompareTests(unittest.TestCase):
    def test_handles_can_change(self):
        result = compare([row()], [row("B")], ["WidthB"])
        self.assertEqual(result["unchanged_pairs"], 1)
        self.assertFalse(result["items"])

    def test_case_sensitive_and_paged(self):
        args = ([row(guid="0" + "A" * 21)], [row(guid="0" + "a" * 21)], ["WidthB"])
        first = compare(*args, limit=1)
        self.assertEqual(first["issue_counts"], {"only_before": 1, "only_after": 1})
        self.assertEqual(first["next_offset"], 1)
        second = compare(*args, offset=1, limit=1)
        self.assertIsNone(second["next_offset"])
        self.assertEqual(second["items"][0]["status"], "only_after")

    def test_no_false_matches(self):
        for guid in ("", None, "invalid", "0" * 22):
            result = compare([row(guid=guid)], [row(guid=guid)], ["WidthB"])
            self.assertEqual(result["issue_counts"], {"invalid_guid": 2})
        result = compare([row(), row("B")], [row()], ["WidthB"])
        self.assertEqual(result["issue_counts"], {"ambiguous_guid": 1})

    def test_partial(self):
        a, b = row(), row(width="200 mm")
        item = compare([a], [b], ["WidthB", "HeightB"])["items"][0]
        self.assertEqual(item["status"], "incomplete")
        self.assertEqual(item["changes"]["WidthB"]["after"], "200 mm")
        self.assertEqual(item["unavailable"], ["HeightB"])
        self.assertEqual(compare([a], [b], ["WidthB"])["items"][0]["status"], "changed")

    def test_different_types(self):
        b = row()
        b["interface"] = "IMCDuct"
        result = compare([row()], [b], ["WidthB"])
        self.assertEqual(result["issue_counts"], {"interface_mismatch": 1})

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            compare([row(), row("0a")], [], ["WidthB"])
        for fields in ([], ["IFCGuid"], ["WidthB", "WidthB"]):
            with self.assertRaises(ValueError):
                compare([], [], fields)
