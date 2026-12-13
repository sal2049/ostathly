"""Start the Ostathly MCP server exactly as Claude Desktop does and list its tools.

    python scripts/mcp_selftest.py /Users/you/.local/bin/ostathly [mcp]

Exits 0 and prints the tool names when the server answers; exits 1 with the reason otherwise.
The server's own messages (stderr) show in the terminal as they happen.
Needs the `mcp` package, so run it with the ostathly tool's own Python: "$(uv tool dir)/ostathly/bin/python".
"""

from __future__ import annotations

import asyncio
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters

TIMEOUT_S = 30


async def list_tools(command: str, args: list[str]) -> list[str]:
    async with Client(StdioServerParameters(command=command, args=args)) as client:
        result = await client.list_tools()
        return sorted(t.name for t in result.tools)


def root_cause(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    command, args = sys.argv[1], sys.argv[2:] or ["mcp"]
    try:
        tools = asyncio.run(asyncio.wait_for(list_tools(command, args), TIMEOUT_S))
    except Exception as exc:  # noqa: BLE001 - any failure means Claude Desktop won't see the tools
        cause = root_cause(exc)
        print(f"  ✘ The Ostathly server didn't start: {type(cause).__name__}: {cause}")
        return 1
    shown = ", ".join(t for t in tools if t in {"whoami", "list_courses", "get_upcoming", "browse_course", "submit_attempt"})
    print(f"  ✔ The Ostathly server starts and offers {len(tools)} tools ({shown}, ...)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
