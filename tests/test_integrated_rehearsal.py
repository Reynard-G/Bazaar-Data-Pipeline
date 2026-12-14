import json
from hashlib import sha256

import pytest

from silver.integrated_rehearsal import compare
from silver.job import TABLES
from tests.test_extension_benchmark import DAY


def test_compare_requires_matching_published_bytes(tmp_path):
    lake, trial = tmp_path/"lake", tmp_path/"trial"
    silver = lake/"silver"
    marker = silver/f"publications/{DAY}.json"
    marker.parent.mkdir(parents=True)
    counts = dict.fromkeys(TABLES, 1)
    marker.write_text(json.dumps(dict(dt=str(DAY), status="complete", **counts)))
    ref = silver/f"extensions/v1/days/{DAY}"
    part = f"depth/dt={DAY}/hr=01/part-0.parquet"
    inputs = b'[{"key":"bronze/bazaar/example","sha256":"sample"}]'
    for folder in (ref, trial/"extensions"):
        (folder/part).parent.mkdir(parents=True)
        (folder/part).write_bytes(b"depth")
        (folder/"input.json").write_bytes(inputs)
    record = dict(path=part, sha256=sha256(b"depth").hexdigest(), rows=2)
    manifest = dict(version=1, day=str(DAY), status="complete", inputs={"bazaar":1},
                    inventory_sha256=sha256(inputs).hexdigest(), files=[record])
    (ref/"manifest.json").write_text(json.dumps(manifest))
    for table in TABLES:
        for base in (silver, trial/"core"):
            path = base/table/f"dt={DAY}/part-0.parquet"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"core")
    result = dict(core=counts, extensions=manifest)
    assert compare(lake, DAY, trial, result) == {"depth": 2}
    (ref/part).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="depth"):
        compare(lake, DAY, trial, result)
    path.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="election"):
        compare(lake, DAY, trial, result)
