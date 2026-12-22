from datetime import datetime, timezone

from youtube_dl.utils import unified_timestamp


def test_evening_and_morning():
    for suffix, hour in [("PM", 16), ("AM", 4)]:
        expected = datetime(2017, 2, 19, hour, 31, tzinfo=timezone.utc)
        assert unified_timestamp("February 19, 2017 04:31 " + suffix) == expected.timestamp()
