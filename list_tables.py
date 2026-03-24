"""List all tables in database."""
import asyncio
import sys
import psycopg

async def list_all_tables():
    conninfo = "postgresql://postgres:postgres@localhost:5432/ExploreNepalNew"
    async with await psycopg.AsyncConnection.connect(conninfo) as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public' ORDER BY table_name
            """)
            tables = await cur.fetchall()
            print(f"Total tables in 'public' schema: {len(tables)}")
            for t in tables:
                print(f"  - {t[0]}")

            # Also check all schemas
            print("\n--- All schemas ---")
            await cur.execute("""
                SELECT schema_name FROM information_schema.schemata
                ORDER BY schema_name
            """)
            schemas = await cur.fetchall()
            for s in schemas:
                print(f"  - {s[0]}")

            # List tables in all schemas
            print("\n--- Tables by schema ---")
            await cur.execute("""
                SELECT table_schema, table_name FROM information_schema.tables
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                ORDER BY table_schema, table_name
            """)
            all_tables = await cur.fetchall()
            for schema, table in all_tables:
                print(f"  {schema}.{table}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(list_all_tables())
