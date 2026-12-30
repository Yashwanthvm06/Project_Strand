# Installing Strand DNA (`strand-dna`)

Strand DNA is a local Python MCP server (`stdio`) with zero external database or API key requirements.

## Option 1: `uvx` (Recommended)
Add to your MCP client configuration (`mcpServers`):

```json
{
  "mcpServers": {
    "strand-dna": {
      "command": "uvx",
      "args": ["--quiet", "strand-dna"],
      "env": {
        "STRAND_PROJECT_ROOT": "/path/to/project"
      }
    }
  }
}
```

## Option 2: `pip`
```bash
pip install strand-dna
```
Then run `strand-dna --project-root /path/to/project`.
