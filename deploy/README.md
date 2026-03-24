# MCP PostgreSQL Server - Deployment Guide

This guide covers deploying the MCP PostgreSQL server to production at `nepal.thimitech.com`, enabling remote Claude Desktop connections via HTTPS.

## Architecture Overview

```
┌─────────────────────┐     HTTPS      ┌──────────────────┐
│   Claude Desktop    │ ──────────────>│   nginx (443)    │
│   (+ mcp-remote)    │                │   SSL termination│
└─────────────────────┘                └────────┬─────────┘
                                                │
                                                │ proxy_pass
                                                v
                                       ┌──────────────────┐
                                       │ MCP Server (8080)│
                                       │ mcp-postgres     │
                                       └────────┬─────────┘
                                                │
                                                v
                                       ┌──────────────────┐
                                       │   PostgreSQL     │
                                       │   ExploreNepal   │
                                       └──────────────────┘
```

## Prerequisites

### Server Requirements

- Ubuntu 20.04+ or Debian 11+ (other Linux distributions work with adjustments)
- nginx 1.18+ (installed and running)
- PostgreSQL 12+ with target database (ExploreNepal)
- Python 3.10+ (`python3.10` or newer)
- SSL certificates (Let's Encrypt recommended)

### Client Requirements (for Claude Desktop users)

- Node.js 18+ (for mcp-remote)
- Claude Desktop application
- Network access to `nepal.thimitech.com:443`

## Server Setup

### Step 1: Install MCP PostgreSQL Server

```bash
# Create installation directory
sudo mkdir -p /opt/mcp-postgres
sudo chown $USER:$USER /opt/mcp-postgres

# Copy server files (from your development machine or git)
# Option A: Git clone
cd /opt
sudo git clone https://github.com/your-org/mcp-postgres.git
cd mcp-postgres

# Option B: Copy from development
# scp -r ./mcp-postgres user@server:/opt/

# Create virtual environment
cd /opt/mcp-postgres
python3.10 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -e .
# Or if using pyproject.toml:
pip install .

# Verify installation
python -m mcp_postgres --help
```

### Step 2: Create Database User

Create a dedicated PostgreSQL user with minimal required permissions:

```bash
sudo -u postgres psql
```

```sql
-- Create dedicated MCP user
CREATE USER mcp_user WITH PASSWORD 'your_secure_password_here';

-- Grant read access to schema and tables
GRANT USAGE ON SCHEMA public TO mcp_user;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mcp_user;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO mcp_user;

-- Grant write access (if INSERT/UPDATE/DELETE needed)
GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mcp_user;

-- For future tables
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mcp_user;

\q
```

### Step 3: Create Environment File

```bash
# Create configuration directory
sudo mkdir -p /etc/mcp-postgres

# Create environment file
sudo nano /etc/mcp-postgres/env
```

Add the following content:

```bash
# PostgreSQL connection
POSTGRES_HOST=localhost
POSTGRES_DATABASE=ExploreNepal
POSTGRES_USER=mcp_user
POSTGRES_PASSWORD=your_secure_password_here
POSTGRES_PORT=5432

# Optional: Authentication token for bearer auth
# Generate with: openssl rand -hex 32
MCP_AUTH_TOKEN=your_generated_token_here
```

Secure the file:

```bash
sudo chmod 600 /etc/mcp-postgres/env
sudo chown www-data:www-data /etc/mcp-postgres/env
```

### Step 4: Install systemd Service

```bash
# Copy service file
sudo cp /opt/mcp-postgres/deploy/mcp-postgres.service /etc/systemd/system/

# Reload systemd
sudo systemctl daemon-reload

# Enable service (start on boot)
sudo systemctl enable mcp-postgres

# Start service
sudo systemctl start mcp-postgres

# Check status
sudo systemctl status mcp-postgres
```

Expected output:
```
● mcp-postgres.service - MCP PostgreSQL Server
     Loaded: loaded (/etc/systemd/system/mcp-postgres.service; enabled)
     Active: active (running) since ...
```

### Step 5: Configure nginx

```bash
# Copy nginx configuration
sudo cp /opt/mcp-postgres/deploy/nginx-mcp.conf /etc/nginx/snippets/mcp.conf

# Edit your site configuration
sudo nano /etc/nginx/sites-available/nepal.thimitech.com
```

Add inside your `server` block (after SSL configuration):

```nginx
server {
    listen 443 ssl http2;
    server_name nepal.thimitech.com;

    # ... your existing SSL and other configuration ...

    # Include MCP proxy configuration
    include snippets/mcp.conf;

    # ... your other location blocks ...
}
```

Test and reload nginx:

```bash
# Test configuration
sudo nginx -t

# If test passes, reload
sudo systemctl reload nginx
```

### Step 6: Verify Deployment

Test the MCP endpoint:

```bash
# Initialize request
curl -X POST https://nepal.thimitech.com/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1.0.0"}}}'
```

Expected response (SSE format):
```
event: message
data: {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","capabilities":{"tools":{}},"serverInfo":{"name":"mcp-postgres","version":"1.0.0"}}}
```

List available tools:

```bash
curl -X POST https://nepal.thimitech.com/mcp \
  -H "Content-Type: application/json" \
  -H "Mcp-Session-Id: test-session" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'
```

## Claude Desktop Connection

### Option 1: Using mcp-remote (Recommended)

Install the mcp-remote bridge:

```bash
npm install -g mcp-remote
# Or use npx (no installation needed)
```

Configure Claude Desktop by editing `claude_desktop_config.json`:

**Location:**
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`

Add the MCP server configuration:

```json
{
  "mcpServers": {
    "postgres-remote": {
      "command": "npx",
      "args": ["mcp-remote", "https://nepal.thimitech.com/mcp"],
      "env": {}
    }
  }
}
```

**With authentication (if MCP_AUTH_TOKEN is set on server):**

```json
{
  "mcpServers": {
    "postgres-remote": {
      "command": "npx",
      "args": [
        "mcp-remote",
        "https://nepal.thimitech.com/mcp",
        "--header",
        "Authorization: Bearer YOUR_AUTH_TOKEN"
      ],
      "env": {}
    }
  }
}
```

### Step 2: Restart Claude Desktop

After saving the configuration:

1. Quit Claude Desktop completely
2. Restart Claude Desktop
3. Look for the hammer icon in the chat input area
4. Click to see available tools (pg_list_schemas, pg_query, etc.)

### Step 3: Test the Connection

In Claude Desktop, try:

> "List all database schemas"

Claude should use the `pg_list_schemas` tool and return available schemas.

## Troubleshooting

### Check Service Status

```bash
# Service status
sudo systemctl status mcp-postgres

# View logs (live)
sudo journalctl -u mcp-postgres -f

# View recent logs
sudo journalctl -u mcp-postgres --since "10 minutes ago"
```

### Common Issues

#### 1. Service fails to start

**Symptoms:** `Active: failed` in status

**Check:**
```bash
# View startup logs
sudo journalctl -u mcp-postgres -n 50

# Common causes:
# - Python not found: Check ExecStart path
# - Database connection: Verify /etc/mcp-postgres/env credentials
# - Permission denied: Check file ownership
```

**Fix:**
```bash
# Verify Python path
ls -la /opt/mcp-postgres/.venv/bin/python

# Test connection manually
source /opt/mcp-postgres/.venv/bin/activate
python -c "import psycopg; print('OK')"
```

#### 2. nginx returns 502 Bad Gateway

**Symptoms:** Curl returns 502 error

**Check:**
```bash
# Is MCP server running?
sudo systemctl status mcp-postgres

# Is it listening on port 8080?
ss -tlnp | grep 8080

# nginx error logs
sudo tail -f /var/log/nginx/error.log
```

**Fix:**
- Restart MCP service: `sudo systemctl restart mcp-postgres`
- Check port in systemd matches nginx config (default: 8080)

#### 3. SSE connection hangs or times out

**Symptoms:** Requests work but take very long or timeout

**Check:**
```bash
# Verify nginx streaming configuration
grep -r "proxy_buffering" /etc/nginx/

# Should show: proxy_buffering off;
```

**Fix:**
- Ensure `include snippets/mcp.conf;` is in server block
- Check no parent context enables buffering

#### 4. Database connection refused

**Symptoms:** Logs show "connection refused" or "could not connect"

**Check:**
```bash
# PostgreSQL running?
sudo systemctl status postgresql

# Can connect locally?
psql -h localhost -U mcp_user -d ExploreNepal

# Check pg_hba.conf allows local connections
sudo cat /etc/postgresql/*/main/pg_hba.conf | grep mcp_user
```

**Fix:**
```bash
# Add to pg_hba.conf if needed:
# local   ExploreNepal    mcp_user                    md5
# host    ExploreNepal    mcp_user    127.0.0.1/32    md5

sudo systemctl reload postgresql
```

#### 5. Claude Desktop doesn't show tools

**Symptoms:** Hammer icon missing or no tools listed

**Check:**
1. Claude Desktop fully restarted (not just window closed)
2. `claude_desktop_config.json` is valid JSON
3. mcp-remote is installed: `npx mcp-remote --version`

**Fix:**
```bash
# Validate JSON
cat ~/.config/Claude/claude_desktop_config.json | python3 -m json.tool

# Test mcp-remote manually
npx mcp-remote https://nepal.thimitech.com/mcp --json
```

### SSL Certificate Issues

If Let's Encrypt certificates expire:

```bash
# Renew certificates
sudo certbot renew

# Reload nginx
sudo systemctl reload nginx
```

### Port Conflicts

If port 8080 is in use:

1. Edit systemd service to use different port:
   ```bash
   sudo nano /etc/systemd/system/mcp-postgres.service
   # Change --port 8080 to --port 8081
   ```

2. Update nginx config:
   ```bash
   sudo nano /etc/nginx/snippets/mcp.conf
   # Change proxy_pass to http://127.0.0.1:8081
   ```

3. Reload both:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl restart mcp-postgres
   sudo systemctl reload nginx
   ```

## Security Considerations

### Network Security

- **Firewall:** Only allow inbound ports 80 (HTTP redirect) and 443 (HTTPS)
- **No direct database access:** PostgreSQL should not be exposed publicly
- **Rate limiting:** Consider adding nginx rate limiting for `/mcp`

```nginx
# Add to nginx config (before server block)
limit_req_zone $binary_remote_addr zone=mcp_limit:10m rate=10r/s;

# Add inside location /mcp block
limit_req zone=mcp_limit burst=20 nodelay;
```

### Database Security

- Create dedicated user with minimal permissions
- Never use superuser credentials
- Consider read-only user for query-only access

### Authentication

If exposing to public internet, implement token authentication:

1. Generate token: `openssl rand -hex 32`
2. Add to `/etc/mcp-postgres/env`: `MCP_AUTH_TOKEN=your_token`
3. Configure Claude Desktop with `--header "Authorization: Bearer your_token"`

### Monitoring

Set up basic monitoring:

```bash
# Create simple health check script
cat > /opt/mcp-postgres/health-check.sh << 'EOF'
#!/bin/bash
curl -s -o /dev/null -w "%{http_code}" \
  -X POST https://nepal.thimitech.com/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"ping"}' \
  --max-time 5
EOF
chmod +x /opt/mcp-postgres/health-check.sh
```

## Maintenance

### Updating the Server

```bash
cd /opt/mcp-postgres

# Pull updates (if using git)
git pull

# Reinstall in virtual environment
source .venv/bin/activate
pip install -e .

# Restart service
sudo systemctl restart mcp-postgres
```

### Log Rotation

Logs are managed by journald. To limit disk usage:

```bash
# Edit journald configuration
sudo nano /etc/systemd/journald.conf

# Add:
# SystemMaxUse=500M

sudo systemctl restart systemd-journald
```

### Backup

Regular database backups are essential:

```bash
# Add to crontab
0 3 * * * pg_dump -U postgres ExploreNepal | gzip > /backup/explorenepal_$(date +\%Y\%m\%d).sql.gz
```

## Available MCP Tools

Once connected, these tools are available:

| Tool | Description | Read-Only |
|------|-------------|-----------|
| `pg_list_schemas` | List database schemas | Yes |
| `pg_list_tables` | List tables in a schema | Yes |
| `pg_describe_table` | Get table structure (columns, keys, indexes) | Yes |
| `pg_table_relations` | Show foreign key relationships | Yes |
| `pg_query` | Execute SELECT queries with parameters | Yes |
| `pg_execute` | Execute INSERT/UPDATE/DELETE | No |
| `pg_commit` | Commit pending transaction | No |
| `pg_rollback` | Rollback pending transaction | No |

## Support

For issues:
1. Check logs: `sudo journalctl -u mcp-postgres`
2. Check nginx logs: `sudo tail /var/log/nginx/error.log`
3. Test manually with curl commands above
4. Open issue on GitHub repository
