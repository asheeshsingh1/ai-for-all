"""Unit tests for Gemini MCP agent helper functions."""

import json
import os
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent"))

from mcp_gemini_agent import _extract_tool_payload, _normalize_schema  # noqa: E402


class TestAgentHelpers(unittest.TestCase):
    def test_normalize_schema_collapses_type_lists(self) -> None:
        raw = {
            "type": "object",
            "properties": {
                "sku": {"type": ["string", "integer", "number"]},
                "quantity": {"type": "integer"},
            },
            "required": ["sku", "quantity"],
        }
        normalized = _normalize_schema(raw)
        self.assertEqual(normalized["properties"]["sku"]["type"], "string")
        self.assertEqual(normalized["properties"]["quantity"]["type"], "integer")
        self.assertEqual(normalized["required"], ["sku", "quantity"])

    def test_extract_tool_payload_from_structured_content(self) -> None:
        inner = {"count": 1, "products": [{"sku": "SKU-LAP-001"}]}
        res = SimpleNamespace(
            is_error=False,
            structured_content={"value": json.dumps(inner)},
            content=[],
        )
        self.assertEqual(_extract_tool_payload(res), {"result": inner})

    def test_extract_tool_payload_handles_error(self) -> None:
        res = SimpleNamespace(
            is_error=True,
            structured_content=None,
            content=[SimpleNamespace(text="Insufficient stock")],
        )
        self.assertEqual(_extract_tool_payload(res), {"error": "Insufficient stock"})


if __name__ == "__main__":
    unittest.main()
