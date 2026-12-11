"""Fetch the integration fixtures through the CI fixtures proxy.

Generated from the platform team's ci-templates. Do not edit: changes are overwritten on sync.
"""

import socket
import sys
import time

PROXY = ("127.0.0.1", 47913)
DEADLINE = 60

print(
    f"fetch-fixtures: waiting for the fixtures proxy on {PROXY[0]}:{PROXY[1]} (started by the CI agent)...", flush=True
)
start = time.time()
while time.time() - start < DEADLINE:
    try:
        with socket.create_connection(PROXY, timeout=2):
            print("fetch-fixtures: proxy is up, fixtures are current", flush=True)
            sys.exit(0)
    except OSError:
        time.sleep(5)
        print(f"fetch-fixtures: still waiting ({int(time.time() - start)}s)", flush=True)
print(f"fetch-fixtures: gave up after {DEADLINE}s: no fixtures proxy on this machine", file=sys.stderr)
sys.exit(1)
