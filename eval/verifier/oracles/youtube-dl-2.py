from xml.etree.ElementTree import fromstring

from youtube_dl import YoutubeDL
from youtube_dl.extractor.common import InfoExtractor


def test_same_id_on_two_adaptation_sets():
    doc = fromstring("""<MPD mediaPresentationDuration="PT4S"><Period>
        <AdaptationSet mimeType="video/mp4">
          <Representation id="42" bandwidth="120000"><BaseURL>https://a/v.mp4</BaseURL></Representation>
        </AdaptationSet>
        <AdaptationSet mimeType="audio/mp4">
          <Representation id="42" bandwidth="32000"><BaseURL>https://a/a.mp4</BaseURL></Representation>
        </AdaptationSet>
        </Period></MPD>""")
    formats = InfoExtractor(YoutubeDL(auto_init=False))._parse_mpd_formats(doc)
    assert {f["url"] for f in formats} == {"https://a/a.mp4", "https://a/v.mp4"}
