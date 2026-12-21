from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool

from gol import assess, configure_logging, log_event

server = FastMCP("gol")


@server.tool()
def check(goal_id: str, completed: StrictBool) -> str:
    """Report your own assessment of the original goal using the ID supplied by Gol.
    Pass true only when the whole task is complete. On false, continue working.
    """
    try:
        return assess(goal_id, completed)
    except Exception as error:
        log_event("tool_error", goal_id=goal_id, error_type=type(error).__name__)
        raise


def main():
    configure_logging()
    server.run()


if __name__ == "__main__":
    main()  # pragma: no cover
