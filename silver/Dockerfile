# Pinned to bookworm deliberately. python:3.11-slim now tracks Debian trixie, which
# dropped openjdk-17 for 21, and Spark 3.5 on any JDK above 17 dies at SparkContext
# construction with "getSubject is not supported".
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Spark 3.5 runs on Java 8, 11 or 17. Newer JDKs fail at SparkContext construction with
# "getSubject is not supported", because Subject.getSubject was disabled from JDK 18.
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless curl procps \
    && rm -rf /var/lib/apt/lists/*

# The JDK path is architecture-suffixed, so resolve it rather than assuming.
RUN JAVA_DIR="$(dirname "$(dirname "$(readlink -f "$(which java)")")")" \
    && ln -s "$JAVA_DIR" /opt/java

ENV JAVA_HOME=/opt/java

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Spark cannot read gs:// without the Hadoop GCS connector. Dropping the shaded jar beside
# PySpark's own jars puts it on the classpath with no submit-time configuration.
RUN curl -fsSL -o "$(python -c 'import pyspark, os; print(os.path.join(os.path.dirname(pyspark.__file__), "jars"))')/gcs-connector-hadoop3-shaded.jar" \
    https://repo1.maven.org/maven2/com/google/cloud/bigdataoss/gcs-connector/hadoop3-2.2.21/gcs-connector-hadoop3-2.2.21-shaded.jar

# Driver memory must be set before the JVM starts, so the SparkSession builder cannot do
# it. It is left to SPARK_DRIVER_MEMORY, which spark-submit reads, rather than pinned in
# spark-defaults.conf: a value baked into the image silently disagrees with whatever
# --memory the job is deployed with, and the JVM then grows into a ceiling the container
# cannot honour. spark-defaults.conf would take precedence over the variable, so the file
# carries only what does not depend on the task size.
ENV SPARK_DRIVER_MEMORY=9g

# zstd rather than the default lz4 for shuffle files, because on Cloud Run /tmp is memory:
# it shrank the depth step's 3.3 GiB of shuffle files to 0.6 GiB on 2026-09-19 (design doc
# ADR-029). It pays off only beside the smaller heap above: alone, the heap grew into the room.
RUN CONF_DIR="$(python -c 'import pyspark, os; print(os.path.join(os.path.dirname(pyspark.__file__), "conf"))')" \
    && mkdir -p "$CONF_DIR" \
    && printf 'spark.driver.maxResultSize 2g\nspark.io.compression.codec zstd\n' > "$CONF_DIR/spark-defaults.conf"

COPY . ./silver/

RUN groupadd -r appuser && useradd -r -g appuser appuser && chown -R appuser:appuser /app
USER appuser

ENTRYPOINT ["python", "-m", "silver"]
