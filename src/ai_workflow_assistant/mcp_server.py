"""Two read-only tools over stdio. Reads live synthetic status, never mail or files."""
import argparse
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from . import view

def create_server(root, mode):
    mcp = FastMCP("AI Workflow Assistant Demo", instructions="Read-only synthetic test data; demo transports are simulated. No write tools.")
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    def current():
        try:
            return view.read_status(root, mode)
        except Exception:
            raise ValueError("Synthetic state unavailable") from None
    @mcp.tool(annotations=read)
    def get_test_shipment() -> dict:
        """Return current synthetic application status from SQLite; demo transport is simulated."""
        return current()
    @mcp.tool(annotations=read)
    def list_test_documents() -> dict:
        """Return verification flags only, without retrieving document content."""
        x=current()
        return {k:x[k] for k in ("application_number","synthetic","mode","simulated_transports","state","documents","complete")}
    return mcp

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["demo"], default="demo")
    a=parser.parse_args()
    create_server(Path.home()/view.ROOTS[a.mode],a.mode).run(transport="stdio")
