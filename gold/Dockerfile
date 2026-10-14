# The dbt project as a Cloud Run job (design spec 2026-10-13). Built by Cloud Build from a git
# archive of gold/ at a commit, so .venv, target/ and logs/ never reach the image.
FROM python:3.11-slim
WORKDIR /gold
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# The job runs as bazaar-dbt itself, so dbt must not impersonate it (profiles.yml).
ENV DBT_PROJECT_DIR=/gold DBT_PROFILES_DIR=/gold DBT_IMPERSONATE_SERVICE_ACCOUNT=""
ENTRYPOINT ["dbt"]
