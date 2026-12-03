"""Entry file for the MCP Inspector (`mcp dev` needs a plain Python file, not a package)."""
from photos_toolkit_mcp_server.server import create_server

mcp = create_server()