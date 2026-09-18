FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Create a non-root system user and group
RUN groupadd -r appuser && useradd -r -g appuser appuser

# Install dependencies first for efficient layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy collector package files into /app/collector so "python -m collector" resolves properly
COPY . ./collector/

RUN chown -R appuser:appuser /app

USER appuser

ENTRYPOINT ["python", "-m", "collector"]
