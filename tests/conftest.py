import os
import time

import duckdb
import pytest

# Prevent HTTP proxies from intercepting localhost test server sockets
current_no_proxy = os.environ.get("NO_PROXY", os.environ.get("no_proxy", ""))
if "127.0.0.1" not in current_no_proxy:
    new_no_proxy = f"{current_no_proxy},127.0.0.1,localhost".strip(",")
    os.environ["NO_PROXY"] = new_no_proxy
    os.environ["no_proxy"] = new_no_proxy

# The pipeline is UTC end to end. Pinning the process keeps every Python-side conversion on
# UTC unless a test lifts the pin to prove it does not depend on the host (host_off_utc).
os.environ["TZ"] = "UTC"
time.tzset()


@pytest.fixture
def con():
    """A DuckDB session on a zone other than UTC, as on a developer machine.

    Nothing in silver may read the session's zone, so every test runs five hours behind UTC
    and a day or instant taken from the session shows up as a wrong value.
    """
    connection = duckdb.connect(config={"TimeZone": "America/Chicago"})
    yield connection
    connection.close()


@pytest.fixture
def host_off_utc(monkeypatch):
    """The Python process on a zone other than UTC for one test, as on a developer machine.

    The UTC pin above hides any Python-side conversion that depends on the host rather than
    on its value, so tests that prove host independence have to lift it.
    """
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()
