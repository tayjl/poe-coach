# poe-coach in OpenCode, Claude Desktop and Claude Code

Ask an AI app about your own character: "is this ring better?", "what should I fix next?". The app
gets its answer from poe-coach on your PC, so the numbers are Path of Building's and not a guess.

There are two ways to connect. You only need one:

| Way | Works in | How |
|---|---|---|
| **Skill** | OpenCode, Claude Code | A text file that teaches the agent the `poecoach` command |
| **MCP server** | OpenCode, Claude Desktop, Claude Code | The app starts `poecoach mcp` and gets the same commands as tools |

Choose your character in the poe-coach app first. The app can be closed after that.

These commands send nothing over the internet themselves. What they return (your character's name, gear and
numbers) does go to the AI service you use, as part of the chat.

## Get the `poecoach` command

poe-coach is not released yet, so install it from its folder, with [uv](https://docs.astral.sh/uv/):

```
uv tool install "C:\path\to\poe-coach[mcp]"
```

`[mcp]` adds the package the MCP server needs. Run `uv tool update-shell` if uv says its folder is not
on your PATH, then open a new terminal and check with `poecoach status`. After updating poe-coach, run
the install command again with `--reinstall`.

Working on poe-coach itself? Run `uv sync --extra mcp` in its folder, and use the full path
`C:\path\to\poe-coach\.venv\Scripts\poecoach.exe` wherever `poecoach` is written below.

## Skill

The skill is the folder `integrations/opencode/skills/poe-coach`. It needs `poecoach` on your PATH.

**OpenCode:** copy the folder to `~/.config/opencode/skills/`, so that you have
`~/.config/opencode/skills/poe-coach/SKILL.md`. Or point OpenCode at the folder in `opencode.jsonc`,
which keeps it up to date:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "skills": ["C:/path/to/poe-coach/integrations/opencode/skills"]
}
```

**Claude Code:** copy the folder to `~/.claude/skills/`. OpenCode reads that folder too, so one copy
does for both.

The agent loads the skill when you ask about your character. In OpenCode you can also type
`@poe-coach` in your message.

## MCP server

If the app can't find `poecoach`, use the full path that `(Get-Command poecoach).Source` prints in
PowerShell.

### OpenCode

```
opencode mcp add poe-coach --global -- poecoach mcp
opencode mcp list
```

Or by hand, in `opencode.jsonc`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "poe-coach": {
        "type": "local",
        "command": ["poecoach", "mcp"]
      }
    }
  }
}
```

### Claude Desktop

Settings > Developer > Edit Config opens `%APPDATA%\Claude\claude_desktop_config.json`. Add this, then
quit Claude Desktop completely and start it again:

```json
{
  "mcpServers": {
    "poe-coach": {
      "command": "poecoach",
      "args": ["mcp"]
    }
  }
}
```

### Claude Code

```
claude mcp add --scope user poe-coach -- poecoach mcp
claude mcp list
```

`--scope user` makes it available in every project.

### The tools

| Tool | Same as | Read-only |
|---|---|---|
| `status` | `poecoach status --json` | yes |
| `evaluate_item` | `poecoach item --json` | no: the check is added to the item history in the app |
| `guide_next` | `poecoach guide next --json` | yes |
| `gear` | `poecoach gear --json` | yes |
| `stats` | `poecoach stats --json` | yes |
| `next_steps` | `poecoach steps --json` | yes |

None of them touches the game, or changes your character, build or guide in the app.

## If something goes wrong

- **"needs the optional mcp package"**: install again with `[mcp]`, as above.
- **"database is busy"**: the app was writing. Ask again.
- **Every item gives "Can't tell"**: poe-coach has no PoB numbers. The answer says why, for example that
  Path of Building isn't installed (Settings > Engine) or that you have no build yet.
- **The first item check is slow**: each check starts Path of Building again.
- Messages from the server go to stderr, which the AI app keeps in its own log. Claude Desktop's are in
  `%APPDATA%\Claude\logs`.
