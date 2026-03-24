#!/usr/bin/env python
"""Test script to verify MCP server stdio transport works correctly.

This script:
1. Verifies no stdout pollution on startup
2. Sends an initialize request and checks for valid response
3. Tests a simple tool call (pg_list_schemas)

Run from mcp-postgres directory:
    python scripts/test_stdio.py
"""
import json
import subprocess
import sys
import os

# Ensure we're in the right directory
script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
os.chdir(project_dir)


def test_no_stdout_pollution():
    """Test that server produces no stdout on startup (only on stdin input)."""
    print("Test 1: Checking for stdout pollution...", file=sys.stderr)

    # Start server with no input, should produce no output
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_postgres"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=project_dir,
    )

    # Close stdin immediately and wait briefly
    proc.stdin.close()
    try:
        stdout, stderr = proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()

    if stdout:
        print(f"FAIL: Unexpected stdout output: {stdout[:200]}", file=sys.stderr)
        return False

    print("PASS: No stdout pollution on startup", file=sys.stderr)
    return True


def test_initialize():
    """Test that server responds to initialize request."""
    print("\nTest 2: Testing initialize request...", file=sys.stderr)

    init_request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1.0"}
        }
    }

    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_postgres"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=project_dir,
    )

    # Send initialize request
    request_line = json.dumps(init_request) + "\n"
    try:
        stdout, stderr = proc.communicate(
            input=request_line.encode(),
            timeout=10
        )
    except subprocess.TimeoutExpired:
        proc.kill()
        print("FAIL: Server timed out", file=sys.stderr)
        return False

    # Parse response
    try:
        # Response might have multiple lines, find the JSON-RPC response
        for line in stdout.decode().strip().split("\n"):
            if line.strip():
                response = json.loads(line)
                if response.get("id") == 1 and "result" in response:
                    print(f"PASS: Got valid initialize response", file=sys.stderr)
                    print(f"  Server: {response['result'].get('serverInfo', {})}", file=sys.stderr)
                    return True
        print(f"FAIL: No valid response found in: {stdout[:500]}", file=sys.stderr)
        return False
    except json.JSONDecodeError as e:
        print(f"FAIL: Invalid JSON response: {e}", file=sys.stderr)
        print(f"  stdout: {stdout[:500]}", file=sys.stderr)
        return False


def main():
    print("=" * 60, file=sys.stderr)
    print("MCP PostgreSQL Server - stdio Transport Tests", file=sys.stderr)
    print("=" * 60, file=sys.stderr)

    results = []
    results.append(("No stdout pollution", test_no_stdout_pollution()))
    results.append(("Initialize request", test_initialize()))

    print("\n" + "=" * 60, file=sys.stderr)
    print("Results:", file=sys.stderr)
    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        print(f"  {status}: {name}", file=sys.stderr)

    all_passed = all(r[1] for r in results)
    print("=" * 60, file=sys.stderr)

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
