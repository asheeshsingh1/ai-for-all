"""Inventory & Order Operations service exposed via Graftcode Gateway."""

from dataclasses import asdict as _asdict, dataclass as _dataclass
from datetime import datetime as _datetime, timezone as _timezone
import json as _json
import os as _os
import sqlite3 as _sqlite3
import uuid as _uuid

__all__ = ["InventoryOrderService"]

_DEFAULT_DB_PATH = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "data", "inventory.db")

_SEED_PRODUCTS = (
    ("SKU-LAP-001", "ProBook 14 Laptop", "electronics", 1299.00, 12),
    ("SKU-MON-002", "UltraView 27 4K Monitor", "electronics", 449.50, 8),
    ("SKU-KEY-003", "MechKey Tactile Keyboard", "accessories", 129.00, 25),
    ("SKU-MOU-004", "ErgoGlide Wireless Mouse", "accessories", 69.99, 40),
    ("SKU-HUB-005", "ThunderDock USB-C Hub", "accessories", 89.00, 15),
    ("SKU-CHR-006", "AeroMesh Ergonomic Chair", "office", 349.00, 6),
)

_SEED_ORDERS = (
    ("ORD-1001", "alice@example.com", "SKU-KEY-003", 2, 258.00, "CONFIRMED", "2026-12-10T10:15:00+00:00"),
    ("ORD-1002", "bob@example.com", "SKU-MON-002", 1, 449.50, "CONFIRMED", "2026-12-12T14:30:00+00:00"),
)


class _InventoryError(Exception):
    """Module-private domain error; Graftcode surfaces its message to callers."""


@_dataclass
class _Product:
    sku: str
    name: str
    category: str
    price: float
    stock_qty: int


@_dataclass
class _Order:
    order_id: str
    customer_email: str
    sku: str
    quantity: int
    total_amount: float
    status: str
    created_at: str


@_dataclass
class _RefundResult:
    order_id: str
    status: str
    refunded_amount: float
    restocked_qty: int
    reason: str


def _get_db_path() -> str:
    return _os.environ.get("INVENTORY_DB_PATH", _DEFAULT_DB_PATH)


def _now_iso() -> str:
    return _datetime.now(_timezone.utc).isoformat()


def _connect() -> _sqlite3.Connection:
    db_path = _get_db_path()
    parent = _os.path.dirname(db_path)
    if parent:
        _os.makedirs(parent, exist_ok=True)
    conn = _sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = _sqlite3.Row
    _init_db(conn)
    return conn


def _init_db(conn: _sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS products (
                sku TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price REAL NOT NULL,
                stock_qty INTEGER NOT NULL CHECK (stock_qty >= 0)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_email TEXT NOT NULL,
                sku TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                total_amount REAL NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                refund_reason TEXT NOT NULL DEFAULT ''
            )
            """
        )
        count_row = conn.execute("SELECT COUNT(*) AS cnt FROM products").fetchone()
        if count_row["cnt"] == 0:
            conn.executemany(
                "INSERT INTO products (sku, name, category, price, stock_qty) VALUES (?, ?, ?, ?, ?)",
                _SEED_PRODUCTS,
            )
            conn.executemany(
                """
                INSERT INTO orders (order_id, customer_email, sku, quantity, total_amount, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                _SEED_ORDERS,
            )


def _row_to_product(row: _sqlite3.Row) -> _Product:
    return _Product(
        sku=str(row["sku"]),
        name=str(row["name"]),
        category=str(row["category"]),
        price=float(row["price"]),
        stock_qty=int(row["stock_qty"]),
    )


def _row_to_order(row: _sqlite3.Row) -> _Order:
    return _Order(
        order_id=str(row["order_id"]),
        customer_email=str(row["customer_email"]),
        sku=str(row["sku"]),
        quantity=int(row["quantity"]),
        total_amount=float(row["total_amount"]),
        status=str(row["status"]),
        created_at=str(row["created_at"]),
    )


class InventoryOrderService:
    """Stateless Graftcode facade for inventory lookup, ordering, restocking, and refunds."""

    @staticmethod
    def list_products(category: str = "") -> str:
        """List products in the catalog as JSON, optionally filtered by category (electronics, accessories, office). Pass empty string '' for all."""
        clean_category = category.strip().lower()
        conn = _connect()
        try:
            if clean_category:
                rows = conn.execute(
                    "SELECT sku, name, category, price, stock_qty FROM products WHERE LOWER(category) = ? ORDER BY sku",
                    (clean_category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT sku, name, category, price, stock_qty FROM products ORDER BY sku"
                ).fetchall()
            products = [_asdict(_row_to_product(r)) for r in rows]
            return _json.dumps({"count": len(products), "products": products})
        finally:
            conn.close()

    @staticmethod
    def get_product(sku: str) -> str:
        """Fetch details and current stock quantity for a product by SKU (e.g., SKU-LAP-001) as JSON."""
        clean_sku = sku.strip().upper()
        if not clean_sku:
            raise _InventoryError("SKU cannot be empty.")

        conn = _connect()
        try:
            row = conn.execute(
                "SELECT sku, name, category, price, stock_qty FROM products WHERE sku = ?",
                (clean_sku,),
            ).fetchone()
            if row is None:
                raise _InventoryError(f"Product '{clean_sku}' was not found.")
            return _json.dumps(_asdict(_row_to_product(row)))
        finally:
            conn.close()

    @staticmethod
    def restock_product(sku: str, quantity: int) -> str:
        """Add incoming inventory units to an existing product SKU and return the updated product as JSON."""
        clean_sku = sku.strip().upper()
        if not clean_sku:
            raise _InventoryError("SKU cannot be empty.")
        if quantity <= 0:
            raise _InventoryError("Restock quantity must be greater than zero.")

        conn = _connect()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE products SET stock_qty = stock_qty + ? WHERE sku = ?",
                    (quantity, clean_sku),
                )
                if cursor.rowcount == 0:
                    raise _InventoryError(f"Product '{clean_sku}' was not found.")
                row = conn.execute(
                    "SELECT sku, name, category, price, stock_qty FROM products WHERE sku = ?",
                    (clean_sku,),
                ).fetchone()
                return _json.dumps(_asdict(_row_to_product(row)))
        finally:
            conn.close()

    @staticmethod
    def place_order(customer_email: str, sku: str, quantity: int) -> str:
        """Place a new customer order if sufficient stock exists, deducting inventory and returning the created order as JSON."""
        clean_email = customer_email.strip().lower()
        clean_sku = sku.strip().upper()
        if not clean_email or "@" not in clean_email:
            raise _InventoryError("A valid customer_email is required.")
        if not clean_sku:
            raise _InventoryError("SKU cannot be empty.")
        if quantity <= 0:
            raise _InventoryError("Order quantity must be greater than zero.")

        conn = _connect()
        try:
            with conn:
                product_row = conn.execute(
                    "SELECT sku, name, price, stock_qty FROM products WHERE sku = ?",
                    (clean_sku,),
                ).fetchone()
                if product_row is None:
                    raise _InventoryError(f"Product '{clean_sku}' was not found.")

                available = int(product_row["stock_qty"])
                if available < quantity:
                    raise _InventoryError(
                        f"Insufficient stock for '{clean_sku}': requested {quantity}, available {available}."
                    )

                updated = conn.execute(
                    "UPDATE products SET stock_qty = stock_qty - ? WHERE sku = ? AND stock_qty >= ?",
                    (quantity, clean_sku, quantity),
                )
                if updated.rowcount == 0:
                    raise _InventoryError(f"Insufficient stock for '{clean_sku}'.")

                order_id = f"ORD-{_uuid.uuid4().hex[:8].upper()}"
                total_amount = round(float(product_row["price"]) * quantity, 2)
                created_at = _now_iso()
                status = "CONFIRMED"

                conn.execute(
                    """
                    INSERT INTO orders (order_id, customer_email, sku, quantity, total_amount, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (order_id, clean_email, clean_sku, quantity, total_amount, status, created_at),
                )
                order = _Order(
                    order_id=order_id,
                    customer_email=clean_email,
                    sku=clean_sku,
                    quantity=quantity,
                    total_amount=total_amount,
                    status=status,
                    created_at=created_at,
                )
                return _json.dumps(_asdict(order))
        finally:
            conn.close()

    @staticmethod
    def get_order(order_id: str) -> str:
        """Retrieve a single order by order_id (e.g., ORD-1001) as JSON."""
        clean_id = order_id.strip().upper()
        if not clean_id:
            raise _InventoryError("order_id cannot be empty.")

        conn = _connect()
        try:
            row = conn.execute(
                "SELECT order_id, customer_email, sku, quantity, total_amount, status, created_at FROM orders WHERE order_id = ?",
                (clean_id,),
            ).fetchone()
            if row is None:
                raise _InventoryError(f"Order '{clean_id}' was not found.")
            return _json.dumps(_asdict(_row_to_order(row)))
        finally:
            conn.close()

    @staticmethod
    def list_orders(status: str = "") -> str:
        """List all orders as JSON, optionally filtered by status (CONFIRMED or REFUNDED). Pass empty string '' for all."""
        clean_status = status.strip().upper()
        conn = _connect()
        try:
            if clean_status:
                rows = conn.execute(
                    """
                    SELECT order_id, customer_email, sku, quantity, total_amount, status, created_at
                    FROM orders WHERE UPPER(status) = ? ORDER BY created_at DESC
                    """,
                    (clean_status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT order_id, customer_email, sku, quantity, total_amount, status, created_at
                    FROM orders ORDER BY created_at DESC
                    """
                ).fetchall()
            orders = [_asdict(_row_to_order(r)) for r in rows]
            return _json.dumps({"count": len(orders), "orders": orders})
        finally:
            conn.close()

    @staticmethod
    def process_refund(order_id: str, reason: str) -> str:
        """Refund a CONFIRMED order, mark it REFUNDED, restock the ordered quantity back into inventory, and return result as JSON."""
        clean_id = order_id.strip().upper()
        clean_reason = reason.strip()
        if not clean_id:
            raise _InventoryError("order_id cannot be empty.")
        if not clean_reason:
            raise _InventoryError("A refund reason must be provided.")

        conn = _connect()
        try:
            with conn:
                order_row = conn.execute(
                    "SELECT order_id, sku, quantity, total_amount, status FROM orders WHERE order_id = ?",
                    (clean_id,),
                ).fetchone()
                if order_row is None:
                    raise _InventoryError(f"Order '{clean_id}' was not found.")

                if str(order_row["status"]).upper() == "REFUNDED":
                    raise _InventoryError(f"Order '{clean_id}' has already been refunded.")

                sku = str(order_row["sku"])
                qty = int(order_row["quantity"])
                amount = float(order_row["total_amount"])

                conn.execute(
                    "UPDATE orders SET status = 'REFUNDED', refund_reason = ? WHERE order_id = ?",
                    (clean_reason, clean_id),
                )
                conn.execute(
                    "UPDATE products SET stock_qty = stock_qty + ? WHERE sku = ?",
                    (qty, sku),
                )
                result = _RefundResult(
                    order_id=clean_id,
                    status="REFUNDED",
                    refunded_amount=amount,
                    restocked_qty=qty,
                    reason=clean_reason,
                )
                return _json.dumps(_asdict(result))
        finally:
            conn.close()
