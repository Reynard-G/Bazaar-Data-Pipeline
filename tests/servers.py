"""Running an HTTP server on a spare local port for the length of a test."""

import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager


@contextmanager
def running(server):
    """Serve on a background thread and yield the port, shutting down afterwards."""
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()


def request(port: int, method: str, path: str) -> tuple[int, dict]:
    """The status and JSON body of one request, error statuses included."""
    outgoing = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    try:
        with urllib.request.urlopen(outgoing) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
