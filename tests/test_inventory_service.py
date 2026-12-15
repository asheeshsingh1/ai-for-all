"""Unit tests for InventoryOrderService business logic."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "inventory-service"))

from inventory_order_service import InventoryOrderService  # noqa: E402


class TestInventoryOrderService(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["INVENTORY_DB_PATH"] = os.path.join(self._tmpdir.name, "test_inventory.db")

    def tearDown(self) -> None:
        os.environ.pop("INVENTORY_DB_PATH", None)
        self._tmpdir.cleanup()

    def test_list_and_filter_products(self) -> None:
        all_products = json.loads(InventoryOrderService.list_products())
        self.assertEqual(all_products["count"], 6)

        electronics = json.loads(InventoryOrderService.list_products("electronics"))
        self.assertEqual(electronics["count"], 2)
        self.assertTrue(all(p["category"] == "electronics" for p in electronics["products"]))

    def test_place_order_deducts_stock_and_refund_restocks(self) -> None:
        initial = json.loads(InventoryOrderService.get_product("SKU-LAP-001"))
        self.assertEqual(initial["stock_qty"], 12)

        order = json.loads(InventoryOrderService.place_order("dev@example.com", "SKU-LAP-001", 3))
        self.assertEqual(order["status"], "CONFIRMED")
        self.assertAlmostEqual(order["total_amount"], 3897.00)

        after_order = json.loads(InventoryOrderService.get_product("SKU-LAP-001"))
        self.assertEqual(after_order["stock_qty"], 9)

        refund = json.loads(InventoryOrderService.process_refund(order["order_id"], "Changed mind"))
        self.assertEqual(refund["status"], "REFUNDED")
        self.assertEqual(refund["restocked_qty"], 3)

        after_refund = json.loads(InventoryOrderService.get_product("SKU-LAP-001"))
        self.assertEqual(after_refund["stock_qty"], 12)

        with self.assertRaises(Exception) as ctx:
            InventoryOrderService.process_refund(order["order_id"], "Duplicate refund")
        self.assertIn("already been refunded", str(ctx.exception))

    def test_insufficient_stock_raises_clear_error(self) -> None:
        with self.assertRaises(Exception) as ctx:
            InventoryOrderService.place_order("dev@example.com", "SKU-CHR-006", 99)
        self.assertIn("Insufficient stock", str(ctx.exception))

    def test_restock_product(self) -> None:
        updated = json.loads(InventoryOrderService.restock_product("SKU-CHR-006", 4))
        self.assertEqual(updated["stock_qty"], 10)


if __name__ == "__main__":
    unittest.main()
