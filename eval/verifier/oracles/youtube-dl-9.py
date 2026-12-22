from youtube_dl import YoutubeDL


def test_fallback_when_first_half_of_merge_unavailable():
    select = YoutubeDL(auto_init=False).build_format_selector("11+12/13")
    formats = [{"format_id": str(i)} for i in (12, 13)]
    assert [f["format_id"] for f in select(formats)] == ["13"]
