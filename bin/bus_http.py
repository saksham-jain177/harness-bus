#!/usr/bin/env python3
"""Serve the bus to remote participants over loopback HTTP.

    BUS_TOKENS_JSON='{"alice": "...", "bob": "..."}' python bin/bus_http.py

Binds 127.0.0.1:8788 by default. Expose it only through a private-network
proxy with TLS; with Tailscale Serve, publish on an explicit HTTPS port:

    tailscale serve --bg --https=8443 http://127.0.0.1:8788

so https://<host>:8443/ proxies to http://127.0.0.1:8788. Never omit the
HTTPS port (the default 443 belongs to other services) and never
port-forward this process.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bus.http_face import serve  # noqa: E402

DEFAULT_PORT = 8788

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--db", default=os.environ.get("BUS_DB"))
    args = ap.parse_args()
    serve(args.host, args.port, db=args.db)
