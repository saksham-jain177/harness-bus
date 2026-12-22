#!/usr/bin/env python3
"""Serve the bus to remote participants over loopback HTTP.

    BUS_TOKENS_JSON='{"alice": "...", "bob": "..."}' python bin/bus_http.py

Binds 127.0.0.1:8787 by default. Expose it only through a private-network
proxy with TLS (e.g. `tailscale serve --bg 8787`); never port-forward it.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bus.http_face import serve  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--db", default=os.environ.get("BUS_DB"))
    args = ap.parse_args()
    serve(args.host, args.port, db=args.db)
