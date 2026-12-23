"""Run MCP tests with unittest in the isolated Python 3.12 research environment.

The default Python 3.13 application lock deliberately contains no MCP client or server.
The Linux backend job executes this module explicitly with the pinned research lock.
"""

collect_ignore = ["test_research_mcp.py"]
