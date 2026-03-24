"""Check all databases on PostgreSQL server."""
import asyncio
import sys
import psycopg

async def check_databases():
    # Connect to postgres default database to list all databases
    conninfo = "postgresql://postgres:postgres@localhost:5432/postgres"
    print("Connecting to PostgreSQL server...")
    async with await psycopg.AsyncConnection.connect(conninfo) as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                SELECT datname FROM pg_database
                WHERE datistemplate = false
                ORDER BY datname
            """)
            databases = await cur.fetchall()
            print(f"\nDatabases on server:")
            for db in databases:
                print(f"  - {db[0]}")

    # Check each database for tables
    for db in databases:
        db_name = db[0]
        try:
            conninfo = f"postgresql://postgres:postgres@localhost:5432/{db_name}"
            async with await psycopg.AsyncConnection.connect(conninfo) as conn:
                async with conn.cursor() as cur:
                    await cur.execute("""
                        SELECT count(*) FROM information_schema.tables
                        WHERE table_schema = 'public'
                    """)
                    count = (await cur.fetchone())[0]

                    # Check for n8n table specifically
                    await cur.execute("""
                        SELECT table_name FROM information_schema.tables
                        WHERE table_schema = 'public' AND table_name LIKE '%n8n%'
                    """)
                    n8n_tables = await cur.fetchall()

                    print(f"\n{db_name}: {count} tables")
                    if n8n_tables:
                        print(f"  ** Has n8n tables: {[t[0] for t in n8n_tables]}")
        except Exception as e:
            print(f"\n{db_name}: Error - {e}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_databases())
