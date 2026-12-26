# The page's nightly upload as a Cloud Run job. Built by Cloud Build from a git archive of web/daily
# and web/src/fills.json at a commit, with this file copied to the top.
FROM python:3.11-slim
WORKDIR /app
COPY web/daily/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY web web
ENTRYPOINT ["python", "-m", "web.daily"]
