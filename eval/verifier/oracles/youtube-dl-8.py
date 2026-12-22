from youtube_dl import YoutubeDL


def test_choice_then_another_id():
    select = YoutubeDL(auto_init=False).build_format_selector("12/13,14")
    formats = [{"format_id": str(i)} for i in (12, 13, 14)]
    assert [f["format_id"] for f in select(formats)] == ["12", "14"]
