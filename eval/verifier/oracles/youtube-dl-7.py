import json

from youtube_dl.utils import js_to_json


def test_escape_in_object():
    assert json.loads(js_to_json(r"""{author:"O\'Neil"}""")) == {"author": "O'Neil"}
