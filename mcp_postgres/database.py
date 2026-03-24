"""Database connection management for PostgreSQL MCP server."""

from __future__ import annotations

import os
import sys
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row
from psycopg.types import TypeInfo
from psycopg_pool import NullConnectionPool
from pydantic import BaseModel, Field

# Import Shapely registration - requires shapely package
try:
    from psycopg.types.shapely import register_shapely
    SHAPELY_AVAILABLE = True
except ImportError:
    SHAPELY_AVAILABLE = False
    register_shapely = None  # type: ignore


class DatabaseConfig(BaseModel):
    """PostgreSQL connection configuration."""

    host: str = Field(default="localhost", description="Database host")
    port: int = Field(default=5432, description="Database port")
    database: str = Field(description="Database name")
    user: str = Field(description="Database user")
    password: str = Field(description="Database password")
    options: str = Field(default="public", description="PostgreSQL search_path schema")

    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        """Load configuration from environment variables matching Django's .env structure.

        Database name is read from POSTGRES_DB first, then POSTGRES_DATABASE (docs
        and some configs use POSTGRES_DATABASE).
        """
        database = os.getenv("POSTGRES_DB") or os.getenv("POSTGRES_DATABASE", "")
        return cls(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=database,
            user=os.getenv("POSTGRES_USER", ""),
            password=os.getenv("POSTGRES_PASSWORD", ""),
            options=os.getenv("POSTGRES_DEFAULT_OPTIONS", "public"),
        )

    @property
    def connection_string(self) -> str:
        """Generate PostgreSQL connection string."""
        return (
            f"postgresql://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.database}"
        )

    def to_kwargs(self) -> dict:
        """Convert to psycopg connection kwargs."""
        return {
            "host": self.host,
            "port": self.port,
            "dbname": self.database,
            "user": self.user,
            "password": self.password,
            "options": f"-c search_path={self.options}",
        }

    def debug_info(self) -> str:
        """Return debug info (without password)."""
        return f"host={self.host}, port={self.port}, database={self.database}, user={self.user}"


def configure_geometry(conn: psycopg.Connection) -> None:
    """Register PostGIS geometry adapter on connection.

    This callback is called by the connection pool when creating new connections.
    It registers the Shapely adapter so geometry columns return Shapely objects
    instead of raw WKB bytes.
    """
    if not SHAPELY_AVAILABLE:
        print("Warning: Shapely not available, geometry columns will return raw bytes", file=sys.stderr)
        return

    info = TypeInfo.fetch(conn, "geometry")
    if info is None:
        # PostGIS not installed or geometry type not found
        # Log warning but don't crash - some tables may not use geometry
        print("Warning: PostGIS geometry type not found in database", file=sys.stderr)
        return
    register_shapely(info, conn)


async def configure_geometry_async(conn: psycopg.AsyncConnection) -> None:
    """Register PostGIS geometry adapter on async connection.

    Async version of configure_geometry for use with AsyncConnection.
    """
    if not SHAPELY_AVAILABLE:
        print("Warning: Shapely not available, geometry columns will return raw bytes", file=sys.stderr)
        return

    info = await TypeInfo.fetch(conn, "geometry")
    if info is None:
        print("Warning: PostGIS geometry type not found in database", file=sys.stderr)
        return
    register_shapely(info, conn)


def create_pool(config: DatabaseConfig) -> NullConnectionPool:
    """Create a connection pool with PostGIS support.

    Uses NullConnectionPool which creates fresh connections on demand without
    maintaining idle connections - ideal for MCP's request-response pattern.
    """
    return NullConnectionPool(
        conninfo="",
        configure=configure_geometry,
        min_size=0,
        max_size=5,
        kwargs=config.to_kwargs(),
    )


class DatabaseManager:
    """Manages PostgreSQL database connections."""

    def __init__(self, config: DatabaseConfig):
        self.config = config
        self.pool: Optional[NullConnectionPool] = None

    async def initialize(self) -> None:
        """Test the database connection and initialize sync pool."""
        # Test async connection works
        async with await psycopg.AsyncConnection.connect(
            self.config.connection_string
        ) as conn:
            await conn.execute("SELECT 1")
            # Register geometry types on test connection
            await configure_geometry_async(conn)

        # Create sync pool for potential future use
        self.pool = create_pool(self.config)

    async def _get_connection(self) -> psycopg.AsyncConnection:
        """Create a new async connection with PostGIS support."""
        conn = await psycopg.AsyncConnection.connect(
            self.config.connection_string
        )
        # Register Shapely adapter for geometry columns
        await configure_geometry_async(conn)
        return conn

    async def execute_query(
        self, query: str, params: Optional[tuple] = None
    ) -> list[dict[str, Any]]:
        """Execute a SELECT query and return results as dictionaries."""
        async with await self._get_connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(query, params)
                return await cur.fetchall()

    async def execute_write(
        self, query: str, params: Optional[tuple] = None
    ) -> int:
        """Execute an INSERT/UPDATE/DELETE query and return affected rows."""
        async with await self._get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                await conn.commit()
                return cur.rowcount

    async def execute_insert_returning(
        self, query: str, params: Optional[tuple] = None
    ) -> Optional[dict[str, Any]]:
        """Execute an INSERT with RETURNING clause and return the inserted row."""
        async with await self._get_connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(query, params)
                await conn.commit()
                return await cur.fetchone()

    async def get_table_names(self, schema: str = "public") -> list[str]:
        """Get all table names in a schema."""
        query = """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = %s
            AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """
        results = await self.execute_query(query, (schema,))
        return [row["table_name"] for row in results]

    async def get_schema_names(self) -> list[str]:
        """Get all user-defined schemas in the database.

        Excludes internal PostgreSQL schemas (pg_catalog, information_schema,
        pg_toast*, pg_temp*) to return only user-relevant schemas.
        """
        query = """
            SELECT schema_name
            FROM information_schema.schemata
            WHERE schema_name NOT IN ('pg_catalog', 'information_schema')
            AND schema_name NOT LIKE 'pg_toast%%'
            AND schema_name NOT LIKE 'pg_temp%%'
            ORDER BY schema_name
        """
        results = await self.execute_query(query)
        return [row["schema_name"] for row in results]

    async def get_table_schema(
        self, table_name: str, schema: str = "public"
    ) -> list[dict[str, Any]]:
        """Get column information for a table.

        Returns column metadata including the underlying type (udt_name)
        which is useful for arrays, domains, and PostGIS geometry types.
        """
        query = """
            SELECT
                column_name,
                data_type,
                udt_name,
                is_nullable,
                column_default,
                character_maximum_length,
                numeric_precision,
                numeric_scale
            FROM information_schema.columns
            WHERE table_schema = %s
            AND table_name = %s
            ORDER BY ordinal_position
        """
        return await self.execute_query(query, (schema, table_name))

    async def get_primary_key(
        self, table_name: str, schema: str = "public"
    ) -> list[str]:
        """Get primary key columns for a table."""
        query = """
            SELECT a.attname as column_name
            FROM pg_index i
            JOIN pg_attribute a ON a.attrelid = i.indrelid
                AND a.attnum = ANY(i.indkey)
            JOIN pg_class c ON c.oid = i.indrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE i.indisprimary
            AND c.relname = %s
            AND n.nspname = %s
            ORDER BY a.attnum
        """
        results = await self.execute_query(query, (table_name, schema))
        return [row["column_name"] for row in results]

    async def get_foreign_keys(
        self, table_name: str, schema: str = "public"
    ) -> list[dict[str, Any]]:
        """Get foreign key relationships for a table."""
        query = """
            SELECT
                tc.constraint_name,
                kcu.column_name,
                ccu.table_schema AS foreign_table_schema,
                ccu.table_name AS foreign_table_name,
                ccu.column_name AS foreign_column_name
            FROM information_schema.table_constraints AS tc
            JOIN information_schema.key_column_usage AS kcu
                ON tc.constraint_name = kcu.constraint_name
                AND tc.table_schema = kcu.table_schema
            JOIN information_schema.constraint_column_usage AS ccu
                ON ccu.constraint_name = tc.constraint_name
            WHERE tc.constraint_type = 'FOREIGN KEY'
            AND tc.table_schema = %s
            AND tc.table_name = %s
        """
        return await self.execute_query(query, (schema, table_name))

    async def get_indexes(
        self, table_name: str, schema: str = "public"
    ) -> list[dict[str, Any]]:
        """Get indexes for a table."""
        query = """
            SELECT
                i.relname as index_name,
                a.attname as column_name,
                ix.indisunique as is_unique,
                ix.indisprimary as is_primary
            FROM pg_class t
            JOIN pg_index ix ON t.oid = ix.indrelid
            JOIN pg_class i ON i.oid = ix.indexrelid
            JOIN pg_attribute a ON a.attrelid = t.oid
                AND a.attnum = ANY(ix.indkey)
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE t.relname = %s
            AND n.nspname = %s
            ORDER BY i.relname, a.attnum
        """
        return await self.execute_query(query, (table_name, schema))
