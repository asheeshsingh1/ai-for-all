"""Autonomous Gemini AI agent that discovers and invokes backend methods via Graftcode MCP."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

DEFAULT_MCP_URL = "http://localhost:8080/mcp"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

SYSTEM_INSTRUCTION = (
    "You are an autonomous Inventory & Order Operations AI assistant connected to a live "
    "Graftcode Gateway MCP server. Always use the discovered MCP tools to inspect real "
    "catalog stock and order records—never invent SKUs, prices, stock quantities, or order IDs. "
    "For optional filter parameters like 'category' on list_products or 'status' on list_orders, "
    "pass an empty string '' when no filter is requested. If a tool returns an error (such as "
    "insufficient stock or duplicate refund), explain the exact constraint clearly or suggest "
    "next steps (like restocking)."
)

DEMO_PROMPTS = [
    "List all products in the electronics category and tell me their current stock.",
    "Place an order for 2 units of SKU-MON-002 for customer carol@example.com, then confirm the updated stock of SKU-MON-002.",
    "Actually, carol@example.com wants to cancel that order. Refund the order you just placed with reason 'Customer requested cancellation before shipment' and verify the stock was restored.",
]


def _normalize_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Convert MCP JSON Schema (including type arrays) into Gemini-compatible JSON Schema."""
    if not schema:
        return {"type": "object", "properties": {}}

    normalized: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "type" and isinstance(value, list):
            # Graftcode emits e.g. ["string", "integer", "number"]; prefer string for text fields.
            if "string" in value:
                normalized[key] = "string"
            else:
                normalized[key] = value[0]
        elif key == "properties" and isinstance(value, dict):
            normalized[key] = {prop: _normalize_schema(sub) for prop, sub in value.items()}
        elif key == "items" and isinstance(value, dict):
            normalized[key] = _normalize_schema(value)
        else:
            normalized[key] = value
    return normalized


def _mcp_tools_to_gemini_tool(mcp_tools: list[Any]) -> types.Tool:
    """Convert discovered MCP tool descriptors into a Gemini Tool object."""
    declarations = [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description or tool.title or tool.name,
            parameters_json_schema=_normalize_schema(
                getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
            ),
        )
        for tool in mcp_tools
    ]
    return types.Tool(function_declarations=declarations)


def _extract_tool_payload(result: Any) -> dict[str, Any]:
    """Unpack a Graftcode MCP CallToolResult into a clean JSON-serializable dictionary."""
    if getattr(result, "is_error", getattr(result, "isError", False)):
        texts = [getattr(c, "text", str(c)) for c in (result.content or [])]
        return {"error": " ".join(texts).strip() or "Tool execution failed."}

    raw_value: Any = None
    structured = getattr(result, "structured_content", getattr(result, "structuredContent", None))
    if isinstance(structured, dict) and "value" in structured:
        raw_value = structured["value"]
    elif result.content:
        raw_value = getattr(result.content[0], "text", None)

    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        try:
            parsed = json.loads(stripped)
            # Handle double-encoded JSON text if present.
            if isinstance(parsed, str):
                try:
                    parsed = json.loads(parsed)
                except json.JSONDecodeError:
                    pass
            return {"result": parsed}
        except json.JSONDecodeError:
            return {"result": stripped}

    return {"result": raw_value}


async def run_agent_turn(
    client: genai.Client,
    model: str,
    session: ClientSession,
    gemini_tool: types.Tool,
    history: list[types.Content],
    user_prompt: str,
    max_tool_rounds: int = 10,
) -> str:
    """Run one user prompt through the Gemini <-> MCP tool-calling loop."""
    history.append(types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)]))

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        tools=[gemini_tool],
        temperature=0.2,
    )

    for _ in range(max_tool_rounds):
        response = client.models.generate_content(
            model=model,
            contents=history,
            config=config,
        )

        candidate = response.candidates[0] if response.candidates else None
        if candidate and candidate.content:
            history.append(candidate.content)

        function_calls = response.function_calls or []
        if not function_calls:
            return (response.text or "").strip()

        response_parts: list[types.Part] = []
        for fc in function_calls:
            args = dict(fc.args or {})
            print(f"  [MCP call] {fc.name}({json.dumps(args)})")
            try:
                mcp_result = await session.call_tool(fc.name, args)
                payload = _extract_tool_payload(mcp_result)
            except Exception as exc:  # noqa: BLE001
                payload = {"error": str(exc)}
            print(f"  [MCP resp] {fc.name} -> {json.dumps(payload)[:180]}")

            response_parts.append(
                types.Part.from_function_response(name=fc.name, response=payload)
            )

        history.append(types.Content(role="user", parts=response_parts))

    return "Reached maximum tool-calling rounds without a final response."


async def run_session(mcp_url: str, model: str, prompts: list[str] | None, interactive: bool) -> None:
    """Connect to Graftcode MCP, discover tools, and run prompts or interactive chat."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Missing GEMINI_API_KEY or GOOGLE_API_KEY in environment/.env."
        )

    client = genai.Client(api_key=api_key)

    print(f"Connecting to Graftcode MCP endpoint: {mcp_url}")
    async with streamable_http_client(mcp_url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            mcp_tools = tools_result.tools
            gemini_tool = _mcp_tools_to_gemini_tool(mcp_tools)

            tool_names = ", ".join(t.name for t in mcp_tools)
            print(f"Discovered {len(mcp_tools)} MCP tools: {tool_names}\n")

            history: list[types.Content] = []

            if prompts:
                for idx, prompt in enumerate(prompts, start=1):
                    print(f"=== Prompt {idx} ===")
                    print(f"User: {prompt}")
                    answer = await run_agent_turn(client, model, session, gemini_tool, history, prompt)
                    print(f"Agent:\n{answer}\n")

            if interactive:
                print("Interactive Inventory & Order Agent (type 'exit' or 'quit' to stop)")
                while True:
                    try:
                        user_input = input("\nYou: ").strip()
                    except (EOFError, KeyboardInterrupt):
                        print("\nExiting.")
                        break
                    if not user_input:
                        continue
                    if user_input.lower() in {"exit", "quit"}:
                        print("Goodbye!")
                        break
                    answer = await run_agent_turn(client, model, session, gemini_tool, history, user_input)
                    print(f"\nAgent: {answer}")


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Gemini AI agent connected to Graftcode Gateway /mcp."
    )
    parser.add_argument(
        "--mcp-url",
        default=os.getenv("MCP_SERVER_URL", DEFAULT_MCP_URL),
        help=f"Graftcode MCP endpoint URL (default: {DEFAULT_MCP_URL})",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        help=f"Gemini model name (default: {DEFAULT_GEMINI_MODEL})",
    )
    parser.add_argument(
        "--prompt",
        action="append",
        help="Run one or more single prompts non-interactively.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run the built-in multi-step end-to-end demo scenario.",
    )
    args = parser.parse_args()

    prompts = DEMO_PROMPTS if args.demo else args.prompt
    interactive = not bool(prompts)

    try:
        asyncio.run(run_session(args.mcp_url, args.model, prompts, interactive))
    except BaseException as exc:  # noqa: BLE001
        if isinstance(exc, ExceptionGroup):
            for sub in exc.exceptions:
                print(f"Error: {sub}", file=sys.stderr)
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
