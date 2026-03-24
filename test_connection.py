"""Test database connection."""
import asyncio
import sys
import psycopg

async def test():
    conninfo = "postgresql://postgres:postgres@localhost:5432/ExploreNepalNew"
    print(f"Connecting to: {conninfo}")
    try:
        async with await psycopg.AsyncConnection.connect(conninfo) as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT 1 as test")
                result = await cur.fetchone()
                print(f"Connection successful! Result: {result}")

                # List tables
                await cur.execute("""
                    SELECT table_name FROM information_schema.tables
                    WHERE table_schema = 'public' LIMIT 5
                """)
                tables = await cur.fetchall()
                print(f"First 5 tables: {tables}")
    except Exception as e:
        print(f"Connection failed: {type(e).__name__}: {e}")

if __name__ == "__main__":
    # Windows requires SelectorEventLoop for psycopg async
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    asyncio.run(test())
