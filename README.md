# MCP PostgreSQL Server

An MCP (Model Context Protocol) server that enables LLMs to interact with PostgreSQL databases through well-designed tools.

## Features

- **Schema Discovery**: List tables and inspect their structure
- **Safe Queries**: Execute parameterized SELECT queries with automatic limiting
- **CRUD Operations**: Insert, update, and delete data with safety guards
- **Relationship Mapping**: Explore foreign key relationships between tables

## Installation

```bash
cd mcp-postgres
pip install -e .
```

Or with pipenv:

```bash
pipenv install -e .
```

## Configuration

1. Copy the example environment file:

```bash
cp .env.example .env
```

2. Edit `.env` with your PostgreSQL credentials:

```env
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DATABASE=your_database
POSTGRES_USER=your_username
POSTGRES_PASSWORD=your_password
```

## Image upload and network restrictions

The `pg_upload_image` tool can accept either a **URL** or **base64** image data. When running inside **Claude Desktop**, the MCP server process often has **no outbound HTTP access** (sandbox). In that case, uploading from a URL fails with a network error and you may see placeholder paths.

**Workarounds:**

1. **Use base64**  
   If you can get the image as base64 (e.g. from another tool or by pasting a data URI), pass it as `source: "data:image/jpeg;base64,..."`. No network call is made.

2. **Run the server in HTTP mode with network**  
   Start the MCP server in HTTP mode from a terminal (or host with network access), then point your MCP client at that server via **mcp-proxy** (Claude Desktop only supports stdio; mcp-proxy bridges stdio → HTTP). See [Connecting Claude Desktop to the HTTP server](#connecting-claude-desktop-to-the-http-server) below.

3. **Manual upload**  
   Create the DB rows with placeholder paths (e.g. `activity_images/name.jpg`), then upload the real files into `DJANGO_MEDIA_ROOT` (or via Django admin) and overwrite if needed.

Set `DJANGO_MEDIA_ROOT` in the server `env` so uploads go to your Django media folder (e.g. `E:\\path\\to\\explore-nepali-api\\media`).

### Connecting Claude Desktop to the HTTP server

Claude Desktop only talks to MCP servers over **stdio**. To use the HTTP server (so it can download image URLs), use **mcp-proxy**: it runs as a stdio subprocess for Claude and connects to your HTTP server.

1. **Start the MCP server in HTTP mode** (in a terminal that has network access and your env):

   ```bash
   cd E:\projects\thimi_tech_projects\exploreNepal\explore-nepali-api\mcp-postgres
   set POSTGRES_HOST=localhost
   set POSTGRES_DATABASE=ExploreNepalNew
   set POSTGRES_USER=postgres
   set POSTGRES_PASSWORD=postgres
   set DJANGO_MEDIA_ROOT=E:\projects\thimi_tech_projects\exploreNepal\explore-nepali-api\media
   python -m mcp_postgres --mode http --host 127.0.0.1 --port 8848
   ```

   Leave this terminal running. The server exposes the Streamable HTTP endpoint at **`http://127.0.0.1:8848/mcp`**.

2. **Install mcp-proxy** (needed only if you don't use `uvx` below):
   ```bash
   uv tool install mcp-proxy
   ```
   or `pipx install mcp-proxy`. On Windows, Claude Desktop often can't see it on PATH; use the **uvx** config below to avoid PATH issues.

3. **Edit Claude Desktop config**  
   Config file location:
   - **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
   - **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
   - **Linux:** `~/.config/claude/claude_desktop_config.json`

   **Option A – Use `uvx` (recommended on Windows)**  
   No need for `mcp-proxy` on PATH; [uv](https://docs.astral.sh/uv/) runs it. Install uv if needed, then use:

   ```json
   {
     "mcpServers": {
       "postgres": {
         "command": "uvx",
         "args": [
           "mcp-proxy",
           "--transport", "streamablehttp",
           "http://127.0.0.1:8848/mcp"
         ]
       }
     }
   }
   ```

   **Option B – Use `mcp-proxy` directly**  
   If `mcp-proxy` is on your PATH (e.g. after `uv tool install mcp-proxy`), you can use `"command": "mcp-proxy"` with the same `args`. If Claude reports "mcp-proxy is not recognized", use the full path for `command` (run `where mcp-proxy` in a terminal and use that path, e.g. `C:\\Users\\You\\.local\\bin\\mcp-proxy.exe`).

4. **Restart Claude Desktop** completely so it picks up the new config.

5. **Use Claude as usual.** Tool calls go: Claude Desktop → stdio → mcp-proxy → HTTP → your server on port 8848. That server process has network access, so `pg_upload_image` with URLs will work.

## Usage

### Local Mode (stdio) - Claude Desktop

Add to your Claude Desktop configuration (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "postgres": {
      "command": "python",
      "args": ["-m", "mcp_postgres.server"],
      "env": {
        "POSTGRES_HOST": "localhost",
        "POSTGRES_PORT": "5432",
        "POSTGRES_DATABASE": "your_database",
        "POSTGRES_USER": "your_username",
        "POSTGRES_PASSWORD": "your_password"
      }
    }
  }
}
```

### Remote Mode (HTTP) - Host as a Server

Run the server in HTTP mode to allow remote MCP clients to connect:

```bash
# Set environment variables
export POSTGRES_HOST=localhost
export POSTGRES_DATABASE=your_database
export POSTGRES_USER=your_username
export POSTGRES_PASSWORD=your_password

# Start the HTTP server
python -m mcp_postgres.server --mode http --host 0.0.0.0 --port 8080
```python -m mcp_postgres.server --mode http --host 0.0.0.0 --port 8848

The server exposes:
- **SSE endpoint**: `http://your-server:8080/sse`
- **Health check**: `http://your-server:8080/health`

### Connect Remote Clients

For MCP clients that support SSE transport, use:
```
URL: http://your-server:8080/sse
```

### Docker Deployment

```dockerfile
FROM python:3.11-slim

WORKDIR /app
COPY . .
RUN pip install -e .

ENV POSTGRES_HOST=host.docker.internal
ENV POSTGRES_DATABASE=your_database
ENV POSTGRES_USER=your_username
ENV POSTGRES_PASSWORD=your_password

EXPOSE 8080
CMD ["python", "-m", "mcp_postgres.server", "--mode", "http", "--port", "8080"]
```

Build and run:
```bash
docker build -t mcp-postgres .
docker run -p 8080:8080 \
  -e POSTGRES_HOST=your-db-host \
  -e POSTGRES_DATABASE=your_database \
  -e POSTGRES_USER=your_username \
  -e POSTGRES_PASSWORD=your_password \
  mcp-postgres
```

## Available Tools

### `pg_list_tables`

List all tables in the database.

**Parameters:**
- `schema_name` (optional): Database schema (default: "public")

**Example:**
```json
{"schema_name": "public"}
```

### `pg_describe_table`

Get detailed schema information for a table.

**Parameters:**
- `table_name` (required): Name of the table
- `schema_name` (optional): Database schema (default: "public")

**Returns:** Columns, types, primary keys, foreign keys, and indexes.

### `pg_query`

Execute a read-only SELECT query.

**Parameters:**
- `query` (required): SQL SELECT query
- `params` (optional): Query parameters for %s placeholders
- `limit` (optional): Max rows to return (1-1000, default: 100)

**Example:**
```json
{
  "query": "SELECT * FROM users WHERE status = %s",
  "params": ["active"],
  "limit": 50
}
```

### `pg_insert`

Insert a new row into a table.

**Parameters:**
- `table_name` (required): Target table name
- `data` (required): Column-value pairs to insert
- `schema_name` (optional): Database schema (default: "public")

**Example:**
```json
{
  "table_name": "users",
  "data": {
    "name": "John Doe",
    "email": "john@example.com"
  }
}
```

### `pg_update`

Update existing rows in a table.

**Parameters:**
- `table_name` (required): Target table name
- `data` (required): Column-value pairs to update
- `where` (required): WHERE conditions (AND logic)
- `schema_name` (optional): Database schema (default: "public")

**Example:**
```json
{
  "table_name": "users",
  "data": {"status": "inactive"},
  "where": {"id": 123}
}
```

### `pg_delete`

Delete rows from a table.

**Parameters:**
- `table_name` (required): Target table name
- `where` (required): WHERE conditions (required for safety)
- `schema_name` (optional): Database schema (default: "public")

**Example:**
```json
{
  "table_name": "sessions",
  "where": {"user_id": 123}
}
```

### `pg_table_relations`

Get foreign key relationships for a table.

**Parameters:**
- `table_name` (required): Name of the table
- `schema_name` (optional): Database schema (default: "public")

**Returns:** Tables this table references and tables that reference it.

## Safety Features

- **Read-only queries**: `pg_query` only allows SELECT statements
- **Required WHERE clauses**: UPDATE and DELETE require WHERE conditions
- **Parameterized queries**: Prevents SQL injection
- **Result limiting**: Automatic LIMIT to prevent excessive output
- **Connection pooling**: Efficient resource management

## Development

### Testing

```bash
pip install -e ".[dev]"
pytest
```

### Running locally

```bash
python -m mcp_postgres.server
```

## License
THIMITECH

docker run -p 8081:8080 -e POSTGRES_HOST=host.docker.internal -e POSTGRES_DATABASE=ExploreNepalNew -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres mcp-postgres
