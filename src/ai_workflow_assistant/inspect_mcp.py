"""Call the demo MCP server over local stdio; no ChatGPT account required."""
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def inspect():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ai_workflow_assistant.mcp_server"],
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print("TOOLS:", ", ".join(sorted(tool.name for tool in tools)))
            for name in ("get_test_shipment", "list_test_documents"):
                result = await session.call_tool(name, {})
                if result.isError:
                    raise RuntimeError("Demo MCP call failed")
                print(json.dumps(json.loads(result.content[0].text), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(inspect())
