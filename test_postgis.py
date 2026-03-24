"""PostGIS geometry support verification test.

This script verifies that:
1. Database connection works with Django's env vars
2. PostGIS extension is available
3. Geometry columns are properly serialized to GeoJSON
"""

import asyncio
import json
import os
import sys
from pathlib import Path

# Add parent directory for imports
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv

# Load .env from the mcp-postgres directory
load_dotenv(Path(__file__).parent / ".env")


async def test_postgis():
    """Run PostGIS verification tests."""
    print("=" * 60)
    print("PostGIS Geometry Support Verification")
    print("=" * 60)

    # Import after loading env
    from mcp_postgres.database import DatabaseConfig, DatabaseManager
    from mcp_postgres.geometry import serialize_geometry

    # Test 1: Configuration loading
    print("\n[Test 1] Configuration from environment...")
    config = DatabaseConfig.from_env()
    print(f"  Host: {config.host}")
    print(f"  Port: {config.port}")
    print(f"  Database: {config.database}")
    print(f"  User: {config.user}")
    print(f"  Password: {'*' * len(config.password) if config.password else '(not set)'}")

    if not config.database or not config.user:
        print("  ERROR: POSTGRES_DB and POSTGRES_USER must be set in .env")
        return False

    print("  OK")

    # Test 2: Database connection
    print("\n[Test 2] Database connection...")
    try:
        db = DatabaseManager(config)
        await db.initialize()
        print("  OK - Connected successfully")
    except Exception as e:
        print(f"  ERROR: {e}")
        return False

    # Test 3: PostGIS availability
    print("\n[Test 3] PostGIS extension...")
    try:
        result = await db.execute_query("SELECT PostGIS_Version()")
        version = result[0]["postgis_version"] if result else "Unknown"
        print(f"  OK - PostGIS version: {version}")
    except Exception as e:
        print(f"  WARNING: PostGIS may not be installed: {e}")
        # Continue - some tables may not use geometry

    # Test 4: Geometry column query
    print("\n[Test 4] Geometry column query (place_destination.geom)...")
    try:
        query = """
            SELECT id, title, geom
            FROM place_destination
            WHERE geom IS NOT NULL
            LIMIT 1
        """
        results = await db.execute_query(query)

        if not results:
            print("  WARNING: No destinations with geometry found")
        else:
            row = results[0]
            print(f"  Destination ID: {row['id']}")
            print(f"  Title: {row['title']}")
            print(f"  Geometry type: {type(row['geom']).__name__}")

            # Test serialization
            geojson = serialize_geometry(row['geom'])
            print(f"  GeoJSON: {json.dumps(geojson)}")

            if geojson and geojson.get('type') == 'Point':
                coords = geojson.get('coordinates', [])
                print(f"  Coordinates: lon={coords[0]}, lat={coords[1]}")
                print("  OK - Geometry serialized to GeoJSON")
            else:
                print("  WARNING: Unexpected geometry format")
    except Exception as e:
        print(f"  ERROR: {e}")
        return False

    # Test 5: Verify all geometry tables
    print("\n[Test 5] Check all tables with geometry columns...")
    geometry_tables = [
        ("place_destination", "geom"),
        ("event_eventday", "location_point"),
        ("activity_app_activity", "geom"),
        ("image_app_streetimage", "location"),
        ("game_app_guess", "guessed_geom"),
    ]

    for table, column in geometry_tables:
        try:
            query = f"SELECT COUNT(*) as count FROM {table} WHERE {column} IS NOT NULL"
            result = await db.execute_query(query)
            count = result[0]["count"] if result else 0
            print(f"  {table}.{column}: {count} rows with geometry")
        except Exception as e:
            print(f"  {table}.{column}: ERROR - {e}")

    print("\n" + "=" * 60)
    print("Verification complete!")
    print("=" * 60)
    return True


if __name__ == "__main__":
    # Windows requires SelectorEventLoop for psycopg async
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    success = asyncio.run(test_postgis())
    sys.exit(0 if success else 1)
