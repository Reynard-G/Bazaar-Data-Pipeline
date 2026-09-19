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
# it. Sized against a 16 GiB task, leaving headroom for Python workers and off-heap buffers.
RUN printf 'spark.driver.memory 11g\nspark.driver.maxResultSize 2g\n' \
    > "$(python -c 'import pyspark, os; print(os.path.join(os.path.dirname(pyspark.__file__), "conf"))')/spark-defaults.conf" \
    || (mkdir -p "$(python -c 'import pyspark, os; print(os.path.join(os.path.dirname(pyspark.__file__), "conf"))')" \
    && printf 'spark.driver.memory 11g\nspark.driver.maxResultSize 2g\n' \
    > "$(python -c 'import pyspark, os; print(os.path.join(os.path.dirname(pyspark.__file__), "conf"))')/spark-defaults.conf")

COPY . ./silver/

RUN groupadd -r appuser && useradd -r -g appuser appuser && chown -R appuser:appuser /app
USER appuser

ENTRYPOINT ["python", "-m", "silver"]
