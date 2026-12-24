import contextlib
import logging
import sys
from fastapi import FastAPI
from mcp.server import MCPServer

logging.basicConfig(stream=sys.stderr, level=logging.INFO)
logger = logging.getLogger("mcp-demo")

mcp = MCPServer("inventory-demo")

INVENTORY = {
    "SKU-100": {"name": "USB-C Hub", "available": 12, "price_usd": 29.0},
    "SKU-200": {"name": "Mechanical Keyboard", "available": 4, "price_usd": 85.0},
}


@mcp.tool()
def get_stock_status(sku: str) -> dict:
    """Return current availability and price for a SKU before creating an order."""
    item = INVENTORY.get(sku.upper())
    if not item:
        return {"error": "not_found", "sku": sku}
    return {"sku": sku.upper(), **item}


@mcp.tool()
def reserve_stock(sku: str, qty: int) -> dict:
    """Reserve qty units of a SKU if enough stock is available."""
    key = sku.upper()
    item = INVENTORY.get(key)
    if not item:
        return {"ok": False, "error": "not_found", "sku": sku}
    if qty <= 0:
        return {"ok": False, "error": "invalid_qty"}
    if item["available"] < qty:
        return {"ok": False, "error": "insufficient_stock", "available": item["available"]}
    item["available"] -= qty
    return {"ok": True, "sku": key, "reserved": qty, "remaining": item["available"]}


class ForceLocalHostASGI:
    """Dev-only wrapper: rewrites Host so MCP transport_security accepts ngrok traffic."""

    def __init__(self, app, host: str = "127.0.0.1:8000"):
        self.app = app
        self.host = host.encode("latin-1")

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = [(k, v) for (k, v) in scope.get("headers", []) if k.lower() != b"host"]
            headers.append((b"host", self.host))
            scope = {**scope, "headers": headers}
        await self.app(scope, receive, send)


if hasattr(mcp, "streamable_http_app"):
    mcp_asgi = mcp.streamable_http_app()
else:
    raise RuntimeError("Check your mcp v2 ASGI app factory method on MCPServer.")

guarded_mcp_asgi = ForceLocalHostASGI(mcp_asgi, host="127.0.0.1:8000")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    manager = getattr(mcp, "session_manager", None) or getattr(mcp_asgi, "session_manager", None)
    if manager is None:
        raise RuntimeError("Could not locate session_manager on mcp or mcp_asgi.")
    async with manager.run():
        yield


app = FastAPI(title="Inventory + MCP", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


app.mount("/mcp", guarded_mcp_asgi)