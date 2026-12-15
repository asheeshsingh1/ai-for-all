# Autonomous Inventory & Order Operations Agent (Graftcode + MCP)

An AI-powered **Inventory & Order Operations** system built for **PS11 (AI Agents & MCP)**. A plain Python backend service (`InventoryOrderService`) is hosted on **Graftcode Gateway (`gg`)** inside Docker, exposing all public static methods directly as live **Model Context Protocol (MCP)** tools at `/mcp` with zero custom tool wrappers, REST controllers, or API glue code.

A **Google Gemini** autonomous agent connects to `/mcp` over Streamable HTTP, dynamically discovers the exposed tools, and executes multi-step inventory, ordering, restocking, and refund workflows against persistent SQLite storage.

---

## Architecture

```mermaid
flowchart LR
    U[User / CLI] --> A["Gemini Autonomous Agent<br/>(agent/mcp_gemini_agent.py)"]
    C["External MCP Clients<br/>(Cursor / Claude via mcp-config.json)"] --> M
    A -- "MCP Streamable HTTP<br/>(initialize, tools/list, tools/call)" --> M["Graftcode Gateway (gg)<br/>POST http://localhost:8080/mcp"]
    M -- "Auto-discovered @staticmethod methods<br/>(zero wrapper code)" --> S["InventoryOrderService<br/>(inventory-service/inventory_order_service.py)"]
    S --> DB[(SQLite Database<br/>inventory_data volume)]
```

### How Graftcode Works Here
1. **Plain Python Backend (`inventory-service/`)**: `InventoryOrderService` exposes 7 `@staticmethod` methods with type hints and docstrings. No FastAPI, Flask, or manual MCP server boilerplate is written.
2. **Graftcode Gateway (`Dockerfile` + `docker-compose.yml`)**: `gg --runtime python --modules ./inventory-service/` inspects the Python module, builds the Unified Graft Model (`/libraries`), hosts Graftcode Vision (`http://localhost:8080`), and serves the live MCP endpoint (`http://localhost:8080/mcp`).
3. **Autonomous Gemini Agent (`agent/mcp_gemini_agent.py`)**: Uses the official `mcp` Python SDK (`streamable_http_client`) to discover tools at runtime via `session.list_tools()`, maps their JSON schemas to Gemini `FunctionDeclaration`s, and executes autonomous multi-turn tool calls via `session.call_tool()`.

---

## Exposed Backend Methods (`InventoryOrderService`)

| Method | Parameters | Description |
| :--- | :--- | :--- |
| `list_products` | `category: str = ""` | List catalog products as JSON, optionally filtered by category (`electronics`, `accessories`, `office`). |
| `get_product` | `sku: str` | Fetch product details, price, and current stock level by SKU (e.g. `SKU-LAP-001`). |
| `restock_product` | `sku: str, quantity: int` | Add inventory units to an existing SKU and return the updated record. |
| `place_order` | `customer_email: str, sku: str, quantity: int` | Validate stock, atomically deduct inventory, and create a `CONFIRMED` order. |
| `get_order` | `order_id: str` | Retrieve order details by `order_id` (e.g. `ORD-1001`). |
| `list_orders` | `status: str = ""` | List orders, optionally filtered by status (`CONFIRMED` or `REFUNDED`). |
| `process_refund` | `order_id: str, reason: str` | Mark a `CONFIRMED` order as `REFUNDED` and restock its ordered quantity back into inventory. |

---

## Project Structure

```text
.
├── inventory-service/              # Isolated Graftcode-hosted Python module
│   ├── pyproject.toml
│   └── inventory_order_service.py
├── agent/                          # Gemini autonomous MCP client
│   ├── requirements.txt
│   └── mcp_gemini_agent.py
├── tests/                          # Unit tests (backend & agent helpers)
│   ├── test_inventory_service.py
│   └── test_agent_helpers.py
├── Dockerfile                      # Multi-arch (amd64/arm64) Graftcode Gateway image
├── docker-compose.yml              # Runs Gateway on :8080 with persistent SQLite volume
├── mcp-config.json                 # Ready-to-use MCP config for Cursor / Claude / MCP clients
├── .env.example                    # Environment variable template (never commit .env)
└── .gitignore
```

---

## Quick Start

### 1. Configure Secrets (`.env`)
Copy `.env.example` to `.env` and fill in your keys:
```bash
cp .env.example .env
```
Required variables in `.env`:
- `GC_PROJECT_KEY` — Project key from the [Graftcode Portal](https://portal.graftcode.com)
- `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) — API key from [Google AI Studio](https://aistudio.google.com)

> **Security:** `.env` is listed in `.gitignore` and must never be committed to GitHub.

### 2. Start Graftcode Gateway (`gg`) in Docker
```bash
docker compose up -d --build
```
Verify the gateway is ready:
```bash
curl -sS -o /dev/null -w "HTTP %{http_code}\n" http://localhost:8080/libraries
```
- **Graftcode Vision:** `http://localhost:8080`
- **Live MCP Endpoint:** `http://localhost:8080/mcp`

### 3. Install & Run the Gemini Autonomous Agent
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r agent/requirements.txt
```

Run the automated multi-step demo (catalog lookup → order placement → stock verification → refund → restock verification):
```bash
python agent/mcp_gemini_agent.py --demo
```

Or run interactive chat mode:
```bash
python agent/mcp_gemini_agent.py
```

Or pass a single prompt:
```bash
python agent/mcp_gemini_agent.py --prompt "Check stock for SKU-CHR-006, restock 4 units, and confirm the new stock."
```

### 4. Connect Cursor / Claude / Other MCP Clients
Use the configuration in `mcp-config.json` (or copy it from Graftcode Vision):
```json
{
  "mcpServers": {
    "graftcode-inventory-service": {
      "type": "http",
      "url": "http://localhost:8080/mcp"
    }
  }
}
```

---

## Running Tests
```bash
python3 -m unittest discover -s tests -v
```
