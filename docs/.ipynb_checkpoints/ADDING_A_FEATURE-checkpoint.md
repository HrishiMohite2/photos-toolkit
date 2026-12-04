# Adding a feature to photos-toolkit

A **feature** is a folder under `src/photos_toolkit_mcp_server/features/` that gives the server new
tools, resources or prompts. You never edit `server.py`. Two steps connect a feature:

1. a folder with an `__init__.py` that has `register(mcp, ctx)`;
2. its name added to `FEATURES` in `features/__init__.py`.

## Naming rules

| Thing | Pattern | Example |
|---|---|---|
| Feature folder | one lower-case word | `albums` |
| Tool | `<area>_<action>_<object>` (the object may be left out: `system_bootstrap`) | `albums_create_local` |
| Resource | `photo://<area>/<name>` | `photo://reports/latest` |
| Prompt | `<area>_<workflow>` | `albums_organize_by_similarity` |

`<area>` is the feature's folder name. Tool descriptions are written for an AI reader: say what it
does, when to use it, what it changes, and what comes back.

## Layout

```
features/myarea/
  __init__.py    register(mcp, ctx): calls the register_* functions below
  models.py      Pydantic result models (what tools return)
  service.py     the real logic: plain functions taking ctx. No MCP code here.
  tools.py       register_tools(mcp, ctx): thin wrappers around service.py
  resources.py   optional
  prompts.py     optional
tests/test_myarea.py
```

Keeping logic in `service.py` means you can test it without a server, and the CLI and web app can
reuse it.

## Worked example: a `hello` feature

`features/hello/__init__.py`

```python
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext
from .tools import register_tools


def register(mcp: MCPServer, ctx: AppContext) -> None:
    register_tools(mcp, ctx)
```

`features/hello/tools.py`

```python
from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from ...core.context import AppContext


def register_tools(mcp: MCPServer, ctx: AppContext) -> None:
    @mcp.tool(
        name="hello_say_hello",
        description="Greet someone by name. Use it to check that the server answers. Changes nothing.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    def hello_say_hello(name: str = "world") -> dict[str, str]:
        return {"greeting": f"Hello, {name}!"}
```

Then add `"hello"` to `FEATURES` in `features/__init__.py`, restart the server, and the tool appears.

## Rules every feature follows

- **Return types:** annotate what a tool returns (a Pydantic model, or `dict[str, str]`). A bare `dict` gives callers no structured result.
- **Errors the person can fix:** raise `ToolError("plain message")` (from
  `mcp.server.mcpserver.exceptions`). Any other exception is shown only as "Error executing tool".
  Resources hide errors, so return `{"error": "..."}` JSON from them instead.
- **Never write to stdout.** It is the protocol channel. Use `ctx.logger`.
- **Long work:** make the tool `async` and run the work with `asyncio.to_thread`.
- **Never modify or delete originals.** Writing tools default to `dry_run=True` and need `confirm=True`.
  Write into a folder chosen with `core/outputs.py` (`resolve_output_dir`, `ensure_outside_library`).
- **Database changes:** append a new string to `MIGRATIONS` in `core/db.py`. Never edit an old one.
- **Tests:** one `tests/test_<area>.py`. Test `service.py` directly, plus one test through the server.

## Checklist

1. `features/<area>/` with `__init__.py` and `register(mcp, ctx)`
2. Name added to `FEATURES`
3. Tool, resource and prompt names follow the table above
4. Tests written; `uv run pytest -q` is green
5. Mention the feature in `README.md`