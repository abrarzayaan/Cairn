# Cairn MCP Server (`cairn-mcp`)

Connect AI coding agents (**Cursor**, **Claude Code**, **Antigravity**, **Gemini CLI**) directly to your Cairn desk using a scoped Personal Access Token (`crn_...`).

## 1. Create a Scoped Token
Open Cairn **Settings → API Tokens & MCP**, choose scopes (`read:notes`, `read:search`, `write:notes`), and copy the one-time `crn_...` token.

## 2. Configure Your AI Client

```json
{
  "mcpServers": {
    "cairn": {
      "command": "python",
      "args": ["C:/Project/test_projects/Cairn/mcp/cairn_mcp.py"],
      "env": {
        "CAIRN_API_URL": "http://localhost:8000",
        "CAIRN_API_TOKEN": "crn_your_scoped_token"
      }
    }
  }
}
```

For production, set `CAIRN_API_URL` to your deployed backend URL (e.g. `https://cairn-api.onrender.com`).

## Tools
- `search_cairn` — search your desk (`scope="mine"`) or published docs (`scope="all"`)
- `get_note` — read a visible note by `username` and `slug`
- `get_reading_path` — fetch topological prerequisite reading order
- `list_books` — list your desk books or public books
- `save_note` — create or update a note (supports `expected_version` optimistic locking)
- `add_reference` — append a video/image/link reference URL to an owned note

## Resources
- `cairn://desk/books`
- `cairn://note/{username}/{slug}`
