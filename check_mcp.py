import sys
import asyncio
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    server = StdioServerParameters(
        command=sys.executable,
        args=["-X", "utf8", str(Path(__file__).with_name("server.py"))],
    )
    async with stdio_client(server) as (r, w):
        async with ClientSession(r, w) as c:
            await c.initialize()
            print([t.name for t in (await c.list_tools()).tools])
            for name, params in [
                ("get_context", {}),
                ("preview_resources", {"action": "pods", "quantity": 6}),
                ("preview_resources", {"action": "caster_board", "quantity": 7}),
                ("inventory", {"kind": "materials", "query": "遗灵盒"}),
                (
                    "preview_maintenance",
                    {"action": "skills", "targets": [0, 9, 0], "name": "示例从者"},
                ),
                ("preview_run", {"mode": "repeat7", "max_runs": 4, "gold_limit": 1}),
            ]:
                res = await c.call_tool(name, params)
                print(name, res.content[0].text[:450])
                assert not res.isError
            for args in [
                dict(action="sell_exp", targets=[1]),
                dict(action="skills", targets=[10] * 3),
            ]:
                assert (await c.call_tool("preview_maintenance", args)).isError


if __name__ == "__main__":
    asyncio.run(main())
