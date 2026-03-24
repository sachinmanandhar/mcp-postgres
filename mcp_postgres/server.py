"""MCP PostgreSQL Server - FastMCP implementation with database tools."""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, List, Dict, Literal, Optional

import psycopg
from dotenv import load_dotenv
from fastmcp import FastMCP, Context
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from .database import DatabaseConfig, DatabaseManager, configure_geometry_async
from .geometry import serialize_geometry
from .errors import format_error_response
from .images import save_image, VALID_UPLOAD_PATHS

# Load .env from mcp-postgres directory so config is consistent regardless of cwd
_mcp_postgres_root = Path(__file__).resolve().parent.parent
load_dotenv(_mcp_postgres_root / ".env")


def configure_logging():
    """Configure logging to stderr only - CRITICAL for MCP stdio transport.

    MCP servers MUST NOT write anything to stdout that is not a valid JSON-RPC
    message. Any print statements or logging to stdout will corrupt the protocol.
    """
    # Remove any existing handlers that might write to stdout
    root = logging.getLogger()
    for handler in root.handlers[:]:
        root.removeHandler(handler)

    # Add stderr-only handler
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    ))
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    # Also configure psycopg logger to stderr
    psycopg_logger = logging.getLogger("psycopg")
    psycopg_logger.setLevel(logging.WARNING)

# Global database manager (lazy initialized)
db: Optional[DatabaseManager] = None
db_error: Optional[str] = None


async def get_db() -> DatabaseManager:
    """Get or initialize the database connection (lazy initialization)."""
    global db, db_error

    if db_error:
        raise RuntimeError(db_error)

    if db is None:
        config = DatabaseConfig.from_env()
        try:
            db_manager = DatabaseManager(config)
            await db_manager.initialize()
            db = db_manager
        except Exception as e:
            db_error = f"Failed to connect to database: {e}\nConfig: {config.debug_info()}"
            raise RuntimeError(db_error)

    return db


def format_error(error: Exception) -> dict:
    """Format an error message with actionable guidance.

    Uses structured error handling from errors.py to provide consistent
    JSON-formatted error responses with codes, recovery hints, and suggestions.
    """
    error_json = format_error_response(error)
    return json.loads(error_json)


def serialize_value(value: Any) -> Any:
    """Serialize values for JSON output.

    Handles special types including Shapely geometries which are converted
    to GeoJSON format for proper JSON serialization.
    """
    # Import here to avoid circular imports and allow graceful degradation
    try:
        from shapely.geometry.base import BaseGeometry
        has_shapely = True
    except ImportError:
        has_shapely = False
        BaseGeometry = type(None)  # type: ignore

    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if has_shapely and isinstance(value, BaseGeometry):
        return serialize_geometry(value)
    if isinstance(value, (list, tuple)):
        return [serialize_value(v) for v in value]
    if isinstance(value, dict):
        return {k: serialize_value(v) for k, v in value.items()}
    return str(value)


# FastMCP server initialization
mcp = FastMCP("mcp-postgres")


# =============================================================================
# Tool 1: pg_list_schemas - List all schemas in the database
# =============================================================================
@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def pg_list_schemas() -> dict:
    """List all schemas in the database.

    Returns user-defined schemas, excluding internal PostgreSQL schemas
    (pg_catalog, information_schema, pg_toast*, pg_temp*).

    Use this to discover available schemas before listing tables.
    """
    try:
        database = await get_db()
        schemas = await database.get_schema_names()
        return {
            "schemas": schemas,
            "count": len(schemas),
        }
    except Exception as e:
        return {"error": format_error(e)}


# =============================================================================
# Tool 2: pg_list_tables - List all tables in a schema
# =============================================================================
@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def pg_list_tables(schema_name: str = "public") -> dict:
    """List all tables in the database.

    Returns table names in the specified schema. Use this to discover
    available tables before querying or modifying data.

    Args:
        schema_name: Database schema name (default: public)
    """
    try:
        database = await get_db()
        tables = await database.get_table_names(schema_name)
        return {
            "schema": schema_name,
            "table_count": len(tables),
            "tables": tables,
        }
    except Exception as e:
        return format_error(e)


# =============================================================================
# Tool 3: pg_describe_table - Get detailed table structure
# =============================================================================
@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def pg_describe_table(
    table_name: str,
    schema_name: str = "public"
) -> dict:
    """Get detailed schema information for a table.

    Returns columns, types, constraints, primary keys, foreign keys,
    and indexes. Use this to understand table structure before inserting
    or updating data.

    Args:
        table_name: Name of the table to describe
        schema_name: Database schema name (default: public)
    """
    try:
        database = await get_db()
        columns = await database.get_table_schema(table_name, schema_name)
        primary_keys = await database.get_primary_key(table_name, schema_name)
        foreign_keys = await database.get_foreign_keys(table_name, schema_name)
        indexes = await database.get_indexes(table_name, schema_name)
        return {
            "table": table_name,
            "schema": schema_name,
            "columns": [serialize_value(c) for c in columns],
            "primary_keys": primary_keys,
            "foreign_keys": [serialize_value(fk) for fk in foreign_keys],
            "indexes": [serialize_value(idx) for idx in indexes],
        }
    except Exception as e:
        return format_error(e)


# =============================================================================
# Tool 4: pg_query - Execute read-only SELECT queries
# =============================================================================
class QueryInput(BaseModel):
    """Input for executing a SELECT query."""
    query: str = Field(
        description="SQL SELECT query to execute. Use %s placeholders for parameters."
    )
    params: List[Any] = Field(
        default_factory=list,
        description="Query parameters for %s placeholders. Values are bound server-side to prevent SQL injection."
    )
    limit: int = Field(
        default=100,
        ge=1,
        le=1000,
        description="Maximum rows to return (1-1000, default: 100)"
    )


@mcp.tool(annotations={"readOnlyHint": True})
async def pg_query(input: QueryInput) -> dict:
    """Execute a read-only SELECT query with parameterized values.

    Use %s placeholders for parameters to prevent SQL injection.
    Results are automatically limited; use LIMIT/OFFSET in query for pagination.

    Examples:
        Simple query:
            query: "SELECT name, location FROM place_destination LIMIT 10"
            params: []

        With single parameter:
            query: "SELECT * FROM place_destination WHERE is_published = %s"
            params: [true]

        With multiple parameters:
            query: "SELECT * FROM place_destination WHERE category_id = %s AND rating >= %s"
            params: [5, 4.0]

        With LIKE pattern:
            query: "SELECT * FROM place_destination WHERE name ILIKE %s"
            params: ["%kathmandu%"]

        With pagination:
            query: "SELECT * FROM place_destination ORDER BY created_at DESC LIMIT %s OFFSET %s"
            params: [20, 40]

        Join query:
            query: "SELECT d.name, c.name as category FROM place_destination d JOIN place_category c ON d.category_id = c.id WHERE d.is_published = %s"
            params: [true]
    """
    try:
        query_upper = input.query.strip().upper()
        if not query_upper.startswith("SELECT"):
            return {
                "error": "Only SELECT queries allowed. Use pg_execute for INSERT/UPDATE/DELETE operations.",
                "code": "INVALID_QUERY_TYPE",
                "recoverable": True,
                "suggestion": "Change your query to start with SELECT, or use pg_execute for write operations",
            }

        database = await get_db()
        query = input.query.strip().rstrip(";")

        # Add LIMIT if not present to prevent excessive output
        if "LIMIT" not in query_upper:
            query = f"{query} LIMIT {input.limit}"

        # Convert params list to tuple for psycopg (server-side binding)
        params = tuple(input.params) if input.params else None
        results = await database.execute_query(query, params)

        # Serialize results (handles geometry columns via Shapely -> GeoJSON)
        serialized = [
            {k: serialize_value(v) for k, v in row.items()}
            for row in results
        ]

        output = {
            "row_count": len(serialized),
            "rows": serialized,
            "limited": len(results) == input.limit,
        }
        if output["limited"]:
            output["note"] = f"Results limited to {input.limit} rows. Use LIMIT/OFFSET in your query for pagination."

        return output
    except Exception as e:
        return format_error(e)


# =============================================================================
# Tool 5: pg_execute - Execute INSERT/UPDATE/DELETE with transaction control
# =============================================================================
class ExecuteInput(BaseModel):
    """Input for executing INSERT/UPDATE/DELETE operations."""
    table_name: str = Field(description="Name of the table to modify")
    operation: Literal["INSERT", "UPDATE", "DELETE"] = Field(
        description="Operation type: INSERT, UPDATE, or DELETE"
    )
    data: Dict[str, Any] = Field(
        default_factory=dict,
        description="Column-value pairs for INSERT or SET clause for UPDATE"
    )
    where: Dict[str, Any] = Field(
        default_factory=dict,
        description="WHERE conditions as column-value pairs (required for UPDATE/DELETE)"
    )
    schema_name: str = Field(
        default="public",
        description="Database schema name (default: public)"
    )
    auto_commit: bool = Field(
        default=True,
        description="Auto-commit after execution (default: True). Set False for manual transaction control."
    )


@mcp.tool(annotations={"readOnlyHint": False})
async def pg_execute(input: ExecuteInput, ctx: Context) -> dict:
    """Execute INSERT/UPDATE/DELETE with optional auto-commit.

    By default (auto_commit=True), changes are committed immediately.
    Set auto_commit=False for manual transaction control with pg_commit/pg_rollback.

    NOTE: Manual transactions (auto_commit=False) only work within the same
    tool call session. Claude Desktop creates new sessions per tool call,
    so pg_commit/pg_rollback won't find pending transactions from previous calls.
    Use auto_commit=True (default) for reliable single-operation commits.

    For UPDATE and DELETE, 'where' conditions are required to prevent
    accidental mass modifications.

    Examples:
        INSERT (auto-commit, recommended):
            operation: "INSERT"
            table_name: "place_category"
            data: {"name": "Adventure", "slug": "adventure"}

        INSERT (no auto-commit, advanced):
            operation: "INSERT"
            table_name: "place_category"
            data: {"name": "Adventure", "slug": "adventure"}
            auto_commit: false

        UPDATE:
            operation: "UPDATE"
            table_name: "place_category"
            data: {"name": "Updated Name"}
            where: {"id": 5}

        DELETE:
            operation: "DELETE"
            table_name: "place_category"
            where: {"id": 5}
    """
    try:
        # Validate inputs
        if input.operation in ("UPDATE", "DELETE") and not input.where:
            return {
                "error": f"WHERE conditions required for {input.operation}",
                "recoverable": True,
                "suggestion": "Add 'where' parameter with column-value conditions"
            }
        if input.operation in ("INSERT", "UPDATE") and not input.data:
            return {
                "error": f"Data required for {input.operation}",
                "recoverable": True,
                "suggestion": "Add 'data' parameter with column-value pairs"
            }

        # Create connection with appropriate commit mode
        config = DatabaseConfig.from_env()

        if input.auto_commit:
            # Auto-commit mode: use autocommit connection, no session state needed
            conn = await psycopg.AsyncConnection.connect(
                config.connection_string,
                autocommit=True
            )
            await configure_geometry_async(conn)
        else:
            # Manual transaction mode: store connection in context for pg_commit/pg_rollback
            conn = ctx.get_state("pending_conn")
            if conn is None:
                conn = await psycopg.AsyncConnection.connect(
                    config.connection_string,
                    autocommit=False
                )
                await configure_geometry_async(conn)
                ctx.set_state("pending_conn", conn)

        # Build and execute query
        table = f'"{input.schema_name}"."{input.table_name}"'

        try:
            if input.operation == "INSERT":
                columns = ", ".join(f'"{k}"' for k in input.data.keys())
                placeholders = ", ".join(["%s"] * len(input.data))
                values = tuple(input.data.values())
                query = f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) RETURNING *"

                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(query, values)
                    row = await cur.fetchone()

                if input.auto_commit:
                    return {
                        "success": True,
                        "committed": True,
                        "operation": "INSERT",
                        "inserted_row": serialize_value(row),
                        "message": "Row inserted and committed successfully."
                    }
                else:
                    return {
                        "success": True,
                        "pending": True,
                        "operation": "INSERT",
                        "inserted_row": serialize_value(row),
                        "message": "Row inserted (pending). Call pg_commit to persist or pg_rollback to discard."
                    }

            elif input.operation == "UPDATE":
                set_clause = ", ".join(f'"{k}" = %s' for k in input.data.keys())
                where_clause = " AND ".join(f'"{k}" = %s' for k in input.where.keys())
                values = tuple(list(input.data.values()) + list(input.where.values()))
                query = f"UPDATE {table} SET {set_clause} WHERE {where_clause}"

                async with conn.cursor() as cur:
                    await cur.execute(query, values)
                    affected = cur.rowcount

                if input.auto_commit:
                    return {
                        "success": True,
                        "committed": True,
                        "operation": "UPDATE",
                        "affected_rows": affected,
                        "message": f"{affected} row(s) updated and committed successfully."
                    }
                else:
                    return {
                        "success": True,
                        "pending": True,
                        "operation": "UPDATE",
                        "affected_rows": affected,
                        "message": f"{affected} row(s) updated (pending). Call pg_commit to persist or pg_rollback to discard."
                    }

            else:  # DELETE
                where_clause = " AND ".join(f'"{k}" = %s' for k in input.where.keys())
                values = tuple(input.where.values())
                query = f"DELETE FROM {table} WHERE {where_clause}"

                async with conn.cursor() as cur:
                    await cur.execute(query, values)
                    affected = cur.rowcount

                if input.auto_commit:
                    return {
                        "success": True,
                        "committed": True,
                        "operation": "DELETE",
                        "deleted_rows": affected,
                        "message": f"{affected} row(s) deleted and committed successfully."
                    }
                else:
                    return {
                        "success": True,
                        "pending": True,
                        "operation": "DELETE",
                        "deleted_rows": affected,
                        "message": f"{affected} row(s) deleted (pending). Call pg_commit to persist or pg_rollback to discard."
                    }
        finally:
            # Close auto-commit connections immediately
            if input.auto_commit:
                await conn.close()

    except Exception as e:
        # On error, try to cleanup the connection
        if not input.auto_commit:
            conn = ctx.get_state("pending_conn")
            if conn:
                try:
                    await conn.rollback()
                    await conn.close()
                except:
                    pass
                ctx.set_state("pending_conn", None)
        return {"error": format_error(e)}


# =============================================================================
# Tool 6: pg_commit - Commit pending transaction
# =============================================================================
@mcp.tool
async def pg_commit(ctx: Context) -> dict:
    """Commit pending transaction to persist all changes.

    Finalizes all INSERT/UPDATE/DELETE operations executed since
    the transaction began. After commit, changes are permanent
    and visible to other database connections.

    Returns error if no pending transaction exists.
    """
    conn = ctx.get_state("pending_conn")
    if conn is None:
        return {
            "error": "No pending transaction",
            "recoverable": False,
            "suggestion": "Execute pg_execute first to create a pending transaction"
        }

    try:
        await conn.commit()
        return {
            "success": True,
            "message": "Transaction committed. All changes are now permanent."
        }
    except Exception as e:
        return {"error": format_error(e)}
    finally:
        try:
            await conn.close()
        except:
            pass
        ctx.set_state("pending_conn", None)


# =============================================================================
# Tool 7: pg_rollback - Rollback pending transaction
# =============================================================================
@mcp.tool
async def pg_rollback(ctx: Context) -> dict:
    """Rollback pending transaction to discard all changes.

    Discards all INSERT/UPDATE/DELETE operations executed since
    the transaction began. Database returns to its previous state.

    This is useful for:
    - Undoing accidental changes before they're committed
    - Testing modifications without making them permanent
    - Recovering from errors during a multi-step operation

    Returns error if no pending transaction exists.
    """
    conn = ctx.get_state("pending_conn")
    if conn is None:
        return {
            "error": "No pending transaction",
            "recoverable": False,
            "suggestion": "Execute pg_execute first to create a pending transaction"
        }

    try:
        await conn.rollback()
        return {
            "success": True,
            "message": "Transaction rolled back. All pending changes have been discarded."
        }
    except Exception as e:
        return {"error": format_error(e)}
    finally:
        try:
            await conn.close()
        except:
            pass
        ctx.set_state("pending_conn", None)


# =============================================================================
# Tool 8: pg_table_relations - Get foreign key relationships
# =============================================================================
@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def pg_table_relations(
    table_name: str,
    schema_name: str = "public"
) -> dict:
    """Get foreign key relationships for a table.

    Shows how this table connects to other tables, both outgoing references
    (foreign keys in this table) and incoming references (other tables
    that reference this table).

    Args:
        table_name: Name of the table
        schema_name: Database schema name (default: public)
    """
    try:
        database = await get_db()

        # Get foreign keys this table has (outgoing references)
        foreign_keys = await database.get_foreign_keys(table_name, schema_name)

        # Get tables that reference this table (incoming references)
        query = """
            SELECT
                tc.table_name AS referencing_table,
                kcu.column_name AS referencing_column,
                ccu.column_name AS referenced_column
            FROM information_schema.table_constraints AS tc
            JOIN information_schema.key_column_usage AS kcu
                ON tc.constraint_name = kcu.constraint_name
            JOIN information_schema.constraint_column_usage AS ccu
                ON ccu.constraint_name = tc.constraint_name
            WHERE tc.constraint_type = 'FOREIGN KEY'
            AND ccu.table_schema = %s
            AND ccu.table_name = %s
        """
        referenced_by = await database.execute_query(
            query, (schema_name, table_name)
        )

        return {
            "table": table_name,
            "schema": schema_name,
            "references": [serialize_value(fk) for fk in foreign_keys],
            "referenced_by": [serialize_value(ref) for ref in referenced_by],
        }
    except Exception as e:
        return format_error(e)


# =============================================================================
# Tool 9: pg_upload_image - Upload image from URL or base64
# =============================================================================
class UploadImageInput(BaseModel):
    """Input for uploading an image."""
    source: str = Field(
        description="Image source: URL (http/https) or base64-encoded data (data:image/... or raw base64)"
    )
    upload_to: str = Field(
        description=f"Upload path within media folder. Valid options: {', '.join(sorted(VALID_UPLOAD_PATHS))}"
    )
    filename: Optional[str] = Field(
        default=None,
        description="Optional filename (without extension). If not provided, generates UUID-based name."
    )
    warm: bool = Field(
        default=True,
        description="Generate responsive image variants (thumbnails). Set False to skip warming."
    )


@mcp.tool(annotations={"readOnlyHint": False})
async def pg_upload_image(input: UploadImageInput) -> dict:
    """Upload an image from URL or base64 for use in INSERT operations.

    Downloads from URL or decodes base64, validates image type, saves to
    Django media folder, and generates responsive variants.

    Returns the relative file path to use in pg_execute INSERT.

    Workflow:
        1. Call pg_upload_image to upload your image
        2. Use the returned 'path' in pg_execute INSERT for the image column

    Examples:
        From URL:
            source: "https://example.com/photo.jpg"
            upload_to: "destinations/"

        From base64:
            source: "data:image/png;base64,iVBORw0KGgo..."
            upload_to: "events/"

        With custom filename:
            source: "https://example.com/photo.jpg"
            upload_to: "blogs/"
            filename: "my-blog-header"

        Then use in INSERT:
            pg_execute(
                operation="INSERT",
                table_name="place_destinationimages",
                data={"destination_id": 5, "image": "<path from pg_upload_image>"}
            )

    Supported image types: JPEG, PNG, GIF, WebP
    Maximum file size: 10MB
    """
    try:
        result = await save_image(
            source=input.source,
            upload_to=input.upload_to,
            filename=input.filename,
            warm=input.warm
        )

        return {
            "success": True,
            "path": result['path'],
            "warming": result.get('warming', {}),
            "message": f"Image saved to {result['path']}. Use this path in pg_execute INSERT."
        }

    except ValueError as e:
        return {
            "error": str(e),
            "code": "IMAGE_UPLOAD_ERROR",
            "recoverable": True,
            "suggestion": "Check that the source is a valid URL or base64 image, and upload_to is a valid path"
        }
    except Exception as e:
        return format_error(e)


# =============================================================================
# Entry points
# =============================================================================
def main():
    """Entry point for the MCP server."""
    # Configure logging first - before anything that might log
    configure_logging()

    # Resolve and log database config at startup so it's clear which DB is used
    try:
        cfg = DatabaseConfig.from_env()
        log = logging.getLogger(__name__)
        log.info(
            "MCP Postgres config: database=%s host=%s port=%s user=%s (from env / %s)",
            cfg.database or "(empty)",
            cfg.host,
            cfg.port,
            cfg.user or "(empty)",
            _mcp_postgres_root,
        )
    except Exception as e:
        logging.getLogger(__name__).warning("Could not resolve DB config at startup: %s", e)

    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="MCP PostgreSQL Server")
    parser.add_argument(
        "--mode",
        choices=["stdio", "http"],
        default="stdio",
        help="Transport mode: stdio (local) or http (remote)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind HTTP server (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port for HTTP server (default: 8080)",
    )
    parser.add_argument(
        "--json-response",
        action="store_true",
        help="Return JSON instead of SSE for HTTP responses (simpler clients)",
    )
    args = parser.parse_args()

    # Windows requires SelectorEventLoop for psycopg async
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    if args.mode == "http":
        mcp.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            json_response=args.json_response,
        )
    else:
        mcp.run()  # stdio is default


if __name__ == "__main__":
    main()
