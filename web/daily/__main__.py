"""Writes the page's daily file: names, order limits, past prices and fill estimates.

python -m web.daily <last finished day> <fills.json> <daily.json or the page's /past address>
"""

import datetime
import gzip
import json
import sys
import urllib.request
from pathlib import Path

from web.daily.build import daily_file

ITEMS = "https://api.hypixel.net/v2/resources/skyblock/items"
LARGEST_QUERY = 2 * 1024**3


def read_noons(last_day):
    from google.cloud import bigquery

    settings = bigquery.QueryJobConfig(
        maximum_bytes_billed=LARGEST_QUERY,
        query_parameters=[bigquery.ScalarQueryParameter("last_day", "DATE", last_day)],
    )
    query = (Path(__file__).parent / "noons.sql").read_text()
    return [dict(row) for row in bigquery.Client().query_and_wait(query, job_config=settings)]


def read_items():
    request = urllib.request.Request(ITEMS, headers={"User-Agent": "flip-planner"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)["items"]


def identity_token(audience):
    import google.auth.transport.requests
    from google.oauth2 import id_token

    return id_token.fetch_id_token(google.auth.transport.requests.Request(), audience)


def upload(text, last_day, address):
    """Signed in as the job's own Google account, so there is no password to store."""
    headers = {"User-Agent": "flip-planner", "Authorization": f"Bearer {identity_token(address)}"}
    request = urllib.request.Request(f"{address}?day={last_day}", gzip.compress(text.encode()), headers, method="PUT")
    with urllib.request.urlopen(request, timeout=60) as answer:
        print(answer.read().decode())


def main(last_day, fills, target):
    last_day = datetime.date.fromisoformat(last_day)
    daily = daily_file(read_noons(last_day), read_items(), json.loads(Path(fills).read_text()), last_day)
    text = json.dumps(daily, separators=(",", ":"), ensure_ascii=False)
    if target.startswith("https://"):
        upload(text, last_day, target)
    else:
        Path(target).write_text(text)
    print(f"{len(daily['names'])} names, past prices for {len(daily['history'])} items, {daily['dates'][0]} to {daily['dates'][-1]}")


if __name__ == "__main__":
    main(*sys.argv[1:])
