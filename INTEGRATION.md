# MCP PostgreSQL Server Integration Guide

This guide explains how to integrate the MCP PostgreSQL server with Claude Desktop and Claude Code CLI.

## Prerequisites

1. **PostgreSQL** running with your target database
2. **Python 3.10+** installed
3. **Server installed**: `pip install -e .` from the mcp-postgres directory

## Choosing a Transport

This server supports two transport modes:

| Transport | Command | Best For |
|-----------|---------|----------|
| **stdio** (default) | `python -m mcp_postgres` | Local Claude Desktop, Claude Code CLI |
| **HTTP** | `python -m mcp_postgres --mode http` | Remote access, web clients, team servers |

**Recommendation:** Start with stdio for local development. Use HTTP when you need remote access or team sharing.

## Claude Desktop Integration

### Step 1: Locate Configuration File

- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Linux**: `~/.config/claude/claude_desktop_config.json`

### Step 2: Add Server Configuration

Copy the contents of `claude_desktop_config.json` from this directory, or add manually:

```json
{
  "mcpServers": {
    "postgres": {
      "command": "python",
      "args": ["-m", "mcp_postgres"],
      "cwd": "/path/to/mcp-postgres",
      "env": {
        "POSTGRES_HOST": "localhost",
        "POSTGRES_DATABASE": "ExploreNepal",
        "POSTGRES_USER": "postgres",
        "POSTGRES_PASSWORD": "your-password"
      }
    }
  }
}
```

**Important:**
- Replace `/path/to/mcp-postgres` with the actual path to this directory
- Replace `your-password` with your PostgreSQL password
- Use forward slashes even on Windows

### Step 3: Restart Claude Desktop

After saving the configuration, restart Claude Desktop. The postgres server should appear in the MCP servers list.

### Troubleshooting Claude Desktop

**Server not appearing:**
- Check JSON syntax is valid
- Verify the cwd path exists
- Check Claude Desktop logs for errors

**Connection errors:**
- Verify PostgreSQL is running
- Check credentials are correct
- Ensure the database exists

## Claude Code CLI Integration

### Option 1: Add via CLI (Recommended)

```bash
# Add server with environment variables
claude mcp add --transport stdio \
  --env POSTGRES_HOST=localhost \
  --env POSTGRES_DATABASE=ExploreNepal \
  --env POSTGRES_USER=postgres \
  --env POSTGRES_PASSWORD=your-password \
  postgres -- python -m mcp_postgres
```

### Option 2: Add via JSON

```bash
claude mcp add-json postgres '{
  "type": "stdio",
  "command": "python",
  "args": ["-m", "mcp_postgres"],
  "env": {
    "POSTGRES_HOST": "localhost",
    "POSTGRES_DATABASE": "ExploreNepal",
    "POSTGRES_USER": "postgres",
    "POSTGRES_PASSWORD": "your-password"
  }
}'
```

### Option 3: Project Configuration

Copy `.mcp.json` to your project root. This enables the MCP server for anyone working on that project.

Note: `.mcp.json` uses environment variable substitution (`${VAR:-default}`), so set your variables:

```bash
export POSTGRES_HOST=localhost
export POSTGRES_DATABASE=ExploreNepal
export POSTGRES_USER=postgres
export POSTGRES_PASSWORD=your-password
```

### Managing Servers

```bash
# List configured servers
claude mcp list

# Remove a server
claude mcp remove postgres

# Check server status
claude mcp status
```

## HTTP Transport

### When to Use HTTP Transport

- Remote server access (MCP server on different machine)
- Web client integrations
- Hosting MCP server for team/organization access

### Local HTTP Testing

```bash
# Start server in HTTP mode
python -m mcp_postgres --mode http --host 127.0.0.1 --port 8080

# Test with curl (initialize request)
curl -X POST http://localhost:8080/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'

# Note the Mcp-Session-Id header in response - include in subsequent requests
```

### Remote Claude Desktop Connection

Claude Desktop does not support direct HTTP connections in config. Use mcp-remote bridge:

1. Install mcp-remote (requires Node.js 18+):
```bash
npm install -g mcp-remote
```

2. Add to claude_desktop_config.json:
```json
{
  "mcpServers": {
    "postgres-remote": {
      "command": "npx",
      "args": ["mcp-remote", "https://your-server.com/mcp"],
      "env": {}
    }
  }
}
```

3. Restart Claude Desktop

### Production Deployment

For deploying behind nginx with SSL, see `deploy/README.md`.

### HTTP vs stdio Comparison

| Aspect | stdio | HTTP |
|--------|-------|------|
| Use case | Local development | Remote/team access |
| Setup complexity | Simple | Requires web server |
| Security | Process isolation | Needs auth/SSL |
| Claude Desktop | Native support | Via mcp-remote |
| Session state | Per-process | Per Mcp-Session-Id |

## Verifying the Integration

Once configured, you can test the server by asking Claude to:

1. **List schemas**: "What schemas are in the database?"
2. **List tables**: "Show me all tables in the public schema"
3. **Query data**: "Select the first 5 destinations"
4. **Insert data**: "Insert a new category called 'Test' with slug 'test'"
5. **Commit**: "Commit the transaction"

## Available Tools

| Tool | Description |
|------|-------------|
| pg_list_schemas | List all database schemas |
| pg_list_tables | List tables in a schema |
| pg_describe_table | Get table structure (columns, types, keys) |
| pg_query | Execute SELECT queries with parameters |
| pg_execute | Execute INSERT/UPDATE/DELETE (pending) |
| pg_commit | Commit pending transaction |
| pg_rollback | Rollback pending transaction |
| pg_table_relations | Get foreign key relationships |

## Security Notes

- Database credentials are passed via environment variables
- Never commit actual passwords to version control
- Use `.mcp.json` with env var substitution for team projects
- The server has full database access - only use with trusted clients

## Troubleshooting

### "Malformed JSON" errors
The server may have stdout pollution. Run `python -m mcp_postgres 2>/dev/null` - if you see any output, there's a bug.

### "Connection refused"
- PostgreSQL not running
- Wrong host/port
- Firewall blocking connection

### "Authentication failed"
- Wrong username/password
- User doesn't have database access

### "Database does not exist"
- Check POSTGRES_DATABASE spelling
- Create the database first

### Windows-specific issues
The server sets `WindowsSelectorEventLoopPolicy` automatically. If you see event loop errors, ensure you're using Python 3.10+.

### HTTP Transport Issues

**"Connection refused"**
- Server not running: `python -m mcp_postgres --mode http`
- Wrong port: default is 8080

**"502 Bad Gateway" (nginx)**
- Check nginx proxy_pass points to correct port
- Verify MCP server is running: `curl http://localhost:8080/mcp`

**"Timeout" on operations**
- Increase nginx proxy_read_timeout
- Check database query performance
