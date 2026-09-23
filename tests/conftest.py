import glob
import os
import time


def _spark_java_home() -> str:
    """Spark 3.5 runs on Java 8, 11 or 17.

    Newer JDKs fail at SparkContext construction with "getSubject is not supported",
    because Subject.getSubject was disabled by default from JDK 18. The system default
    here is JDK 25, so an explicit JDK 17 is selected unless JAVA_HOME already names a
    supported one.
    """
    current = os.environ.get("JAVA_HOME", "")
    if current and os.path.isdir(current) and any(
        f"-{version}-" in current or current.endswith(f"-{version}") for version in ("8", "11", "17")
    ):
        return current
    for candidate in sorted(glob.glob("/usr/lib/jvm/java-17-openjdk*")):
        if os.path.isdir(candidate):
            return candidate
    raise RuntimeError("Spark 3.5 needs a Java 8, 11 or 17 JDK; none found under /usr/lib/jvm")


# Both must precede any pyspark import, which resolves the JVM at module load.
os.environ["JAVA_HOME"] = _spark_java_home()
os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")

# Prevent HTTP proxies from intercepting localhost test server sockets
current_no_proxy = os.environ.get("NO_PROXY", os.environ.get("no_proxy", ""))
if "127.0.0.1" not in current_no_proxy:
    new_no_proxy = f"{current_no_proxy},127.0.0.1,localhost".strip(",")
    os.environ["NO_PROXY"] = new_no_proxy
    os.environ["no_proxy"] = new_no_proxy

# The pipeline is UTC end to end. Without this the JVM and Python both default to the
# machine's local zone, and Spark hands timestamps back as naive datetimes shifted by the
# local offset, so a UTC input does not compare equal to itself after a round trip.
os.environ["TZ"] = "UTC"
time.tzset()

import pytest


@pytest.fixture(scope="session")
def spark():
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]")
        .appName("silver-tests")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


@pytest.fixture
def host_off_utc(monkeypatch):
    """The Python process on a zone other than UTC for one test, as on a developer machine.

    The UTC pin above hides any literal that depends on the host rather than on its value,
    so tests that prove host independence have to lift it. The JVM keeps its zone: only
    Python-side conversions read this.
    """
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()
