from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool

from gol import assess

server = FastMCP("gol")


@server.tool()
def check(goal_id: str, completed: StrictBool) -> str:
    """Report your own assessment of the original goal using the ID supplied by Gol.
    Pass true only when the whole task is complete. On false, continue working.
    """
    return assess(goal_id, completed)


if __name__ == "__main__":
    server.run()
