import io
import json
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import autopost  # noqa: E402

FONT = os.environ.get("TEST_FONT", "C:/Windows/Fonts/arialbd.ttf")
if not os.path.exists(FONT):
    FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Site</title>
<item><title>Newest &amp; best</title><link>https://site.test/newest</link><guid>g3</guid></item>
<item><title>Middle</title><link>https://site.test/middle</link><guid>g2</guid></item>
<item><title>Oldest</title><link>https://site.test/oldest</link></item>
</channel></rss>"""


def png_bytes(size=(400, 300), color=(200, 30, 30, 255)):
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return buf.getvalue()


def make_cfg(tmp_path):
    template = tmp_path / "template.png"
    img = Image.new("RGBA", (1080, 1080), (0, 0, 0, 0))
    for x in range(1080):
        for y in range(800, 1080):
            img.putpixel((x, y), (10, 20, 60, 255))
    img.save(template)
    return {
        "feed_url": "https://site.test/feed",
        "template": str(template),
        "template_on_top": True,
        "canvas": [1080, 1080],
        "photo_box": [0, 0, 1080, 800],
        "title_box": [60, 830, 960, 220],
        "font": FONT,
        "font_size_max": 64,
        "font_size_min": 30,
        "line_spacing": 1.2,
        "title_color": "#FFFFFF",
        "title_align": "center",
        "caption": "{title}",
        "comment": "Read more: {link}",
        "max_posts_per_run": 3,
    }


# ---------- feed ----------

def test_parse_feed_returns_items_newest_first_with_guid_fallback():
    items = autopost.parse_feed(RSS)
    assert [i["title"] for i in items] == ["Newest & best", "Middle", "Oldest"]
    assert items[0]["id"] == "g3"
    assert items[2]["id"] == "https://site.test/oldest"
    assert items[1]["link"] == "https://site.test/middle"


def test_parse_feed_handles_atom():
    atom = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
    <entry><title>A</title><id>tag:a</id><link rel="alternate" href="https://site.test/a"/></entry>
    </feed>"""
    items = autopost.parse_feed(atom)
    assert items == [{"id": "tag:a", "title": "A", "link": "https://site.test/a", "tags": []}]


def test_parse_feed_reads_categories_as_tags():
    rss = """<rss><channel><item><title>T</title><link>https://site.test/t</link>
    <category><![CDATA[AI Prototyping]]></category><category><![CDATA[Desktop Apps]]></category>
    </item></channel></rss>"""
    assert autopost.parse_feed(rss)[0]["tags"] == ["AI Prototyping", "Desktop Apps"]


# ---------- hashtags ----------

def test_make_hashtags_first_n_tags_plus_fixed():
    tags = ["AI Prototyping", "Artificial Intelligence (AI)", "no-code", "MVP"]
    assert autopost.make_hashtags(tags, 3, ["#indesignmedia"]) == \
        "#AIPrototyping #ArtificialIntelligenceAI #NoCode #indesignmedia"


def test_make_hashtags_skips_duplicates_and_empty():
    tags = ["AI", "ai", "!!!", "Indesignmedia", "CSS"]
    assert autopost.make_hashtags(tags, 3, ["#indesignmedia"]) == "#AI #CSS #indesignmedia"


def test_make_hashtags_no_tags():
    assert autopost.make_hashtags([], 3, ["#indesignmedia"]) == "#indesignmedia"


# ---------- featured image ----------

def test_find_og_image_any_attribute_order():
    html1 = '<meta property="og:image" content="https://site.test/a.jpg">'
    html2 = "<meta content='https://site.test/b.jpg' property='og:image' />"
    assert autopost.find_og_image(html1) == "https://site.test/a.jpg"
    assert autopost.find_og_image(html2) == "https://site.test/b.jpg"


def test_find_og_image_unescapes_and_falls_back_to_twitter():
    html = '<meta name="twitter:image" content="https://site.test/c.jpg?a=1&amp;b=2">'
    assert autopost.find_og_image(html) == "https://site.test/c.jpg?a=1&b=2"


def test_find_og_image_none():
    assert autopost.find_og_image("<html></html>") is None


# ---------- title fitting ----------

def test_fit_title_short_uses_max_size_single_line():
    font, lines = autopost.fit_title("Short title", FONT, 960, 220, 64, 30, 1.2)
    assert font.size == 64
    assert lines == ["Short title"]


def test_fit_title_long_shrinks_and_stays_in_box():
    text = "This is a very long headline about something important happening in the city today " * 2
    font, lines = autopost.fit_title(text, FONT, 960, 220, 64, 30, 1.2)
    assert font.size < 64
    for line in lines:
        assert font.getlength(line) <= 960
    assert len(lines) * font.size * 1.2 <= 220 + 1


def test_fit_title_too_long_truncates_with_ellipsis_at_min_size():
    text = "word " * 400
    font, lines = autopost.fit_title(text, FONT, 960, 220, 64, 30, 1.2)
    assert font.size == 30
    assert lines[-1].endswith("...")
    assert len(lines) * font.size * 1.2 <= 220 + 1


# ---------- rendering ----------

def test_render_post_size_and_layers(tmp_path):
    cfg = make_cfg(tmp_path)
    out = autopost.render_post(cfg, "Hello world", png_bytes())
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG"
    assert img.size == (1080, 1080)
    r, g, b = img.convert("RGB").getpixel((540, 100))
    assert r > 150 and g < 80  # photo shows through the transparent area
    r, g, b = img.convert("RGB").getpixel((5, 1075))
    assert (r, g, b) == pytest.approx((10, 20, 60), abs=6)  # template on top


# ---------- facebook ----------

class FakeResp:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status
        self.text = json.dumps(data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


class FakeSession:
    def __init__(self):
        self.calls = []

    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append({"url": url, "data": data, "files": files})
        if url.endswith("/photos"):
            return FakeResp({"id": "photo1", "post_id": "page_post1"})
        if url.endswith("/media"):
            return FakeResp({"id": "container1"})
        if url.endswith("/media_publish"):
            return FakeResp({"id": "igmedia1"})
        return FakeResp({"id": "comment1"})

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params})
        if url.endswith("/photo1"):
            return FakeResp({"images": [{"width": 600, "source": "https://cdn.test/small.jpg"},
                                        {"width": 1200, "source": "https://cdn.test/big.jpg"}]})
        if url.endswith("/123"):
            return FakeResp({"instagram_business_account": {"id": "ig9"}, "id": "123"})
        if url.endswith("/container1"):
            self.polls = getattr(self, "polls", 0) + 1
            return FakeResp({"status_code": "IN_PROGRESS" if self.polls < 2 else "FINISHED"})
        return FakeResp({}, 404)


def test_facebook_post_photo_and_comment():
    s = FakeSession()
    fb = autopost.Facebook("123", "TOKEN", session=s, version="v23.0")
    post_id, photo_id = fb.post_photo(b"img", "Caption")
    fb.comment(post_id, "https://site.test/a")
    assert (post_id, photo_id) == ("page_post1", "photo1")
    assert s.calls[0]["url"] == "https://graph.facebook.com/v23.0/123/photos"
    assert s.calls[0]["data"] == {"caption": "Caption", "access_token": "TOKEN"}
    assert s.calls[0]["files"]["source"][1] == b"img"
    assert s.calls[1]["url"] == "https://graph.facebook.com/v23.0/page_post1/comments"
    assert s.calls[1]["data"] == {"message": "https://site.test/a", "access_token": "TOKEN"}


def test_facebook_error_raises():
    class Bad(FakeSession):
        def post(self, url, data=None, files=None, timeout=None):
            return FakeResp({"error": {"message": "bad token"}}, 400)

    fb = autopost.Facebook("123", "TOKEN", session=Bad())
    with pytest.raises(RuntimeError, match="bad token"):
        fb.post_photo(b"img", "c")


def test_instagram_publish_uses_largest_fb_image_and_waits_for_container():
    s = FakeSession()
    waits = []
    fb = autopost.Facebook("123", "TOKEN", session=s, version="v27.0")
    media_id = fb.post_instagram("photo1", "Caption #tag", wait=waits.append)
    assert media_id == "igmedia1"
    create = next(c for c in s.calls if c["url"].endswith("/ig9/media"))
    assert create["data"] == {"image_url": "https://cdn.test/big.jpg", "caption": "Caption #tag",
                              "access_token": "TOKEN"}
    publish = next(c for c in s.calls if c["url"].endswith("/ig9/media_publish"))
    assert publish["data"]["creation_id"] == "container1"
    assert len(waits) == 1


def test_instagram_without_linked_account_raises():
    class NoIG(FakeSession):
        def get(self, url, params=None, timeout=None):
            if url.endswith("/123"):
                return FakeResp({"id": "123"})
            return super().get(url, params, timeout)

    fb = autopost.Facebook("123", "TOKEN", session=NoIG())
    with pytest.raises(RuntimeError, match="Instagram"):
        fb.post_instagram("photo1", "c", wait=lambda s: None)


def test_instagram_container_error_raises():
    class Err(FakeSession):
        def get(self, url, params=None, timeout=None):
            if url.endswith("/container1"):
                return FakeResp({"status_code": "ERROR"})
            return super().get(url, params, timeout)

    fb = autopost.Facebook("123", "TOKEN", session=Err())
    with pytest.raises(RuntimeError, match="ERROR"):
        fb.post_instagram("photo1", "c", wait=lambda s: None)


# ---------- full run ----------

class FakeFB:
    def __init__(self, fail_on=None):
        self.posts, self.comments, self.ig = [], [], []
        self.fail_on = fail_on
        self.ig_fail = False

    def post_photo(self, image, caption):
        if caption == self.fail_on:
            raise RuntimeError("boom")
        self.posts.append(caption)
        return f"post-{len(self.posts)}", f"photo-{len(self.posts)}"

    def post_instagram(self, photo_id, caption):
        if self.ig_fail:
            raise RuntimeError("ig down")
        self.ig.append((photo_id, caption))

    def comment(self, post_id, message):
        self.comments.append((post_id, message))


def fake_get(feed_xml):
    def get(url):
        if url.endswith("/feed"):
            return feed_xml.encode()
        if url.endswith(".jpg"):
            return png_bytes()
        return b'<meta property="og:image" content="https://site.test/img.jpg">'
    return get


def test_first_run_only_seeds_state(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    fb = FakeFB()
    n = autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert n == 0 and fb.posts == []
    assert set(json.loads(state.read_text())) == {"g3", "g2", "https://site.test/oldest"}


def test_new_items_posted_oldest_first_with_comment(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB()
    n = autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert n == 2
    assert fb.posts == ["Middle", "Newest & best"]
    assert fb.comments == [("post-1", "Read more: https://site.test/middle"),
                           ("post-2", "Read more: https://site.test/newest")]
    assert set(json.loads(state.read_text())) == {"g3", "g2", "https://site.test/oldest"}
    assert autopost.run(cfg, fake_get(RSS), fb, str(state)) == 0


def test_failure_keeps_earlier_successes_and_retries_later(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB(fail_on="Newest & best")
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert set(json.loads(state.read_text())) == {"g2", "https://site.test/oldest"}


def test_run_all_sites_uses_each_sites_secrets_and_continues_after_error(tmp_path, monkeypatch):
    sites = tmp_path / "sites"
    for name in ("one", "two"):
        d = sites / name
        d.mkdir(parents=True)
        cfg = make_cfg(tmp_path)
        cfg["page_id_env"] = f"PAGE_{name.upper()}"
        cfg["token_env"] = f"TOKEN_{name.upper()}"
        (d / "config.json").write_text(json.dumps(cfg))
        (d / "posted.json").write_text(json.dumps(["x"]))
    monkeypatch.setenv("PAGE_ONE", "p1")
    monkeypatch.setenv("TOKEN_ONE", "t1")
    monkeypatch.setenv("PAGE_TWO", "p2")
    monkeypatch.setenv("TOKEN_TWO", "t2")
    made = []

    def make_fb(page_id, token):
        fb = FakeFB(fail_on="Oldest" if page_id == "p1" else None)
        made.append((page_id, token, fb))
        return fb

    failures = autopost.run_all(str(sites), fake_get(RSS), make_fb)
    assert failures == ["one"]
    assert [(p, t) for p, t, _ in made] == [("p1", "t1"), ("p2", "t2")]
    assert made[1][2].posts == ["Oldest", "Middle", "Newest & best"]


def test_relative_paths_resolve_from_site_folder(tmp_path):
    d = tmp_path / "site"
    d.mkdir()
    cfg = autopost.load_config(str(_write(d / "config.json", {"template": "template.png", "font": "../fonts/f.ttf"})))
    assert cfg["template"] == os.path.join(str(d), "template.png")
    assert cfg["font"] == os.path.normpath(os.path.join(str(d), "../fonts/f.ttf"))


def _write(path, data):
    path.write_text(json.dumps(data))
    return path


def test_caption_uses_title_and_hashtags(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["caption"] = "{title}\n\nFixed text\n\n{hashtags}"
    cfg["hashtag_count"] = 2
    cfg["fixed_hashtags"] = ["#indesignmedia"]
    rss = RSS.replace("<guid>g3</guid>", "<guid>g3</guid><category>Web Design</category><category>SEO</category>")
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(rss), fb, str(state))
    assert fb.posts == ["Newest & best\n\nFixed text\n\n#WebDesign #SEO #indesignmedia"]


def test_instagram_posted_when_enabled(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.ig == [("photo-1", "Newest & best")]


def test_instagram_not_posted_when_disabled(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.ig == []


def test_instagram_failure_keeps_facebook_post_done_and_reports(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB()
    fb.ig_fail = True
    with pytest.raises(RuntimeError, match="Instagram"):
        autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Middle", "Newest & best"]
    assert set(json.loads(state.read_text())) == {"g3", "g2", "https://site.test/oldest"}


def _read_log(path):
    import csv
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_log_rows_in_nepal_time_with_status(tmp_path, monkeypatch):
    import datetime as dt
    monkeypatch.setattr(autopost, "_utcnow", lambda: dt.datetime(2026, 12, 11, 9, 18, tzinfo=dt.timezone.utc))
    cfg = make_cfg(tmp_path)
    cfg["log_file"] = "log.csv"
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    log = tmp_path / "log.csv"
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state), log_path=str(log))
    rows = _read_log(log)
    assert rows[0] == ["Date", "Time (Nepal)", "Title", "Article URL", "Facebook Post", "Instagram"]
    assert rows[1] == ["2026-12-11", "15:03", "Middle", "https://site.test/middle",
                       "https://www.facebook.com/post-1", "Posted"]
    assert rows[2][2] == "Newest & best"
    assert len(rows) == 3


def test_log_appends_without_repeating_header_and_marks_ig_failure(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    log = tmp_path / "log.csv"
    log.write_text("Date,Time (Nepal),Title,Article URL,Facebook Post,Instagram\n2026-12-01,10:00,Old,u,f,Off\n",
                   encoding="utf-8")
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    fb.ig_fail = True
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), fb, str(state), log_path=str(log))
    rows = _read_log(log)
    assert [r[2] for r in rows] == ["Title", "Old", "Newest & best"]
    assert rows[2][5] == "Failed"


def test_log_instagram_off(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    log = tmp_path / "log.csv"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    autopost.run(cfg, fake_get(RSS), FakeFB(), str(state), log_path=str(log))
    assert _read_log(log)[1][5] == "Off"


def test_max_posts_per_run(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["max_posts_per_run"] = 1
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["x"]))
    fb = FakeFB()
    assert autopost.run(cfg, fake_get(RSS), fb, str(state)) == 1
    assert fb.posts == ["Oldest"]
