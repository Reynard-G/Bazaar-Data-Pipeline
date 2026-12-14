import pytest

from silver.publication_rehearsal import Sandbox, exercise
from tests.test_silver_daily import Bucket, staged, MARK, EXT, DAY


def test_rehearsal_recovery_and_scope(staged):
    bucket = Bucket()
    area = Sandbox(bucket, "bazaar-publish-test-123")
    report = exercise(area, DAY, staged)
    assert report["resumed"] and report["unchanged"]
    assert all(name.startswith("silver/_rehearsals/bazaar-publish-test-123/silver/") for name in bucket.objects)
    assert bucket.writes[-2:] == [area.prefix+EXT, area.prefix+MARK]
    assert MARK not in bucket.objects
    with pytest.raises(ValueError):
        Sandbox(bucket, "../other")
    with pytest.raises(ValueError):
        exercise(area, DAY, staged)
