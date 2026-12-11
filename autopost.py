"""Watch each site's RSS feed, render new posts onto a template, post to Facebook, comment the link."""
import csv
import datetime
import html
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

ATOM = "{http://www.w3.org/2005/Atom}"
USER_AGENT = "Mozilla/5.0 (compatible; fb-autoposter/1.0)"


# ---------- feed ----------

def _text(el, tag):
    found = el.find(tag)
    return (found.text or "").strip() if found is not None else ""


def parse_feed(xml_text):
    root = ET.fromstring(xml_text)
    items = []
    for item in root.iter("item"):
        link = _text(item, "link")
        items.append({
            "id": _text(item, "guid") or link,
            "title": html.unescape(_text(item, "title")),
            "link": link,
            "tags": [html.unescape(c.text.strip()) for c in item.findall("category") if c.text and c.text.strip()],
        })
    for entry in root.iter(f"{ATOM}entry"):
        link = ""
        for l in entry.findall(f"{ATOM}link"):
            if l.get("rel", "alternate") == "alternate":
                link = l.get("href", "")
                break
        items.append({
            "id": _text(entry, f"{ATOM}id") or link,
            "title": html.unescape(_text(entry, f"{ATOM}title")),
            "link": link,
            "tags": [c.get("term") for c in entry.findall(f"{ATOM}category") if c.get("term")],
        })
    return items


def make_hashtags(tags, count, fixed):
    used = {f.lstrip("#").lower() for f in fixed}
    out = []
    for tag in tags:
        if len(out) >= count:
            break
        words = [w for w in re.split(r"[\W_]+", tag) if w]
        word = "".join(w[0].upper() + w[1:] for w in words)
        if word and word.lower() not in used:
            used.add(word.lower())
            out.append("#" + word)
    return " ".join(out + list(fixed))


# ---------- featured image ----------

_META = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR = re.compile(r"""([a-zA-Z:-]+)\s*=\s*(["'])(.*?)\2""", re.S)


def find_og_image(page_html):
    found = {}
    for tag in _META.findall(page_html):
        attrs = {k.lower(): v for k, _, v in _ATTR.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key in ("og:image", "twitter:image") and attrs.get("content"):
            found.setdefault(key, html.unescape(attrs["content"]))
    return found.get("og:image") or found.get("twitter:image")


# ---------- image ----------

def _wrap(text, font, width):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if font.getlength(trial) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def fit_title(text, font_path, box_w, box_h, size_max, size_min, spacing):
    for size in range(size_max, size_min - 1, -2):
        font = ImageFont.truetype(font_path, size)
        lines = _wrap(text, font, box_w)
        if len(lines) * size * spacing <= box_h:
            return font, lines

    font = ImageFont.truetype(font_path, size_min)
    max_lines = max(1, int(box_h // (size_min * spacing)))
    lines = _wrap(text, font, box_w)[:max_lines]
    last = lines[-1]
    while last and font.getlength(last + "...") > box_w:
        last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
    lines[-1] = last.rstrip(" ,.;:-") + "..."
    return font, lines


def render_post(cfg, title, photo_bytes):
    w, h = cfg["canvas"]
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    template = Image.open(cfg["template"]).convert("RGBA").resize((w, h))

    px, py, pw, ph = cfg["photo_box"]
    photo = ImageOps.fit(Image.open(io.BytesIO(photo_bytes)).convert("RGBA"), (pw, ph), Image.LANCZOS)

    if cfg.get("template_on_top", True):
        canvas.paste(photo, (px, py))
        canvas.alpha_composite(template)
    else:
        canvas.alpha_composite(template)
        canvas.paste(photo, (px, py))

    tx, ty, tw, th = cfg["title_box"]
    spacing = cfg.get("line_spacing", 1.2)
    font, lines = fit_title(title, cfg["font"], tw, th,
                            cfg["font_size_max"], cfg["font_size_min"], spacing)
    draw = ImageDraw.Draw(canvas)
    line_h = font.size * spacing
    y = ty + (th - line_h * len(lines)) / 2
    align = cfg.get("title_align", "center")
    for line in lines:
        lw = font.getlength(line)
        x = tx if align == "left" else tx + tw - lw if align == "right" else tx + (tw - lw) / 2
        draw.text((x, y), line, font=font, fill=cfg.get("title_color", "#FFFFFF"))
        y += line_h

    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


# ---------- facebook ----------

class Facebook:
    def __init__(self, page_id, token, session=None, version="v27.0"):
        self.page_id = page_id
        self.token = token
        self.session = session or requests.Session()
        self.base = f"https://graph.facebook.com/{version}"

    def _post(self, path, data, files=None):
        resp = self.session.post(f"{self.base}/{path}", data={**data, "access_token": self.token},
                                 files=files, timeout=60)
        if resp.status_code >= 400:
            raise RuntimeError(f"Facebook error on {path}: {resp.text}")
        return resp.json()

    def _get(self, path, params):
        resp = self.session.get(f"{self.base}/{path}", params={**params, "access_token": self.token},
                                timeout=60)
        if resp.status_code >= 400:
            raise RuntimeError(f"Facebook error on {path}: {resp.text}")
        return resp.json()

    def post_photo(self, image_bytes, caption):
        res = self._post(f"{self.page_id}/photos", {"caption": caption},
                         files={"source": ("post.jpg", image_bytes, "image/jpeg")})
        return res.get("post_id") or res["id"], res["id"]

    def comment(self, post_id, message):
        return self._post(f"{post_id}/comments", {"message": message})

    def post_instagram(self, photo_id, caption, wait=time.sleep):
        ig = self._get(self.page_id, {"fields": "instagram_business_account"}).get("instagram_business_account")
        if not ig:
            raise RuntimeError("No Instagram business account is linked to this Facebook Page")
        images = self._get(photo_id, {"fields": "images"})["images"]
        image_url = max(images, key=lambda i: i.get("width", 0))["source"]

        container = self._post(f"{ig['id']}/media", {"image_url": image_url, "caption": caption})["id"]
        for _ in range(20):
            status = self._get(container, {"fields": "status_code"}).get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram media container {status}")
            wait(3)
        else:
            raise RuntimeError("Instagram media container not ready after 60s")
        return self._post(f"{ig['id']}/media_publish", {"creation_id": container})["id"]


# ---------- state / run ----------

def _load_state(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return set(json.load(f))


def _save_state(path, ids):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f, indent=1)


LOG_HEADER = ["Date", "Time (Nepal)", "Title", "Article URL", "Facebook Post", "Instagram"]
NEPAL = datetime.timezone(datetime.timedelta(hours=5, minutes=45))


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def _log_post(path, item, post_id, ig_status):
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    now = _utcnow().astimezone(NEPAL)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(LOG_HEADER)
        w.writerow([now.strftime("%Y-%m-%d"), now.strftime("%H:%M"), item["title"], item["link"],
                    f"https://www.facebook.com/{post_id}", ig_status])


def run(cfg, http_get, fb, state_path, log_path=None):
    items = parse_feed(http_get(cfg["feed_url"]).decode("utf-8", "replace"))
    seen = _load_state(state_path)
    if seen is None:
        _save_state(state_path, {i["id"] for i in items})
        print(f"First run: marked {len(items)} existing posts as done, nothing posted.")
        return 0

    new = [i for i in reversed(items) if i["id"] not in seen][: cfg.get("max_posts_per_run", 3)]
    ig_errors = []
    for item in new:
        page = http_get(item["link"]).decode("utf-8", "replace")
        img_url = find_og_image(page)
        if not img_url:
            raise RuntimeError(f"No featured image (og:image) found on {item['link']}")
        image = render_post(cfg, item["title"], http_get(img_url))
        fields = {**item, "hashtags": make_hashtags(item.get("tags", []), cfg.get("hashtag_count", 3),
                                                    cfg.get("fixed_hashtags", []))}
        caption = cfg.get("caption", "{title}").format(**fields)
        post_id, photo_id = fb.post_photo(image, caption)
        fb.comment(post_id, cfg.get("comment", "{link}").format(**fields))
        seen.add(item["id"])
        _save_state(state_path, seen)
        print(f"Posted: {item['title']} -> {post_id}")
        ig_status = "Off"
        if cfg.get("instagram"):
            try:
                fb.post_instagram(photo_id, caption)
                ig_status = "Posted"
                print("  Instagram: posted")
            except Exception as e:
                ig_status = "Failed"
                ig_errors.append(f"{item['title']}: {e}")
        if log_path:
            _log_post(log_path, item, post_id, ig_status)
    if ig_errors:
        raise RuntimeError("Instagram failed for: " + "; ".join(ig_errors))
    return len(new)


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    for key in ("template", "font"):
        if key in cfg and not os.path.isabs(cfg[key]):
            cfg[key] = os.path.normpath(os.path.join(base, cfg[key]))
    return cfg


def run_all(sites_dir, http_get, make_fb):
    failures = []
    for name in sorted(os.listdir(sites_dir)):
        cfg_path = os.path.join(sites_dir, name, "config.json")
        if not os.path.exists(cfg_path):
            continue
        print(f"== {name}")
        try:
            cfg = load_config(cfg_path)
            fb = make_fb(os.environ[cfg["page_id_env"]], os.environ[cfg["token_env"]])
            log = os.path.join(sites_dir, name, cfg["log_file"]) if cfg.get("log_file") else None
            run(cfg, http_get, fb, os.path.join(sites_dir, name, "posted.json"), log_path=log)
        except Exception as e:
            print(f"FAILED {name}: {e}", file=sys.stderr)
            failures.append(name)
    return failures


def http_get(url):
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
    resp.raise_for_status()
    return resp.content


def preview(site_dir, title, image_url, out_path):
    cfg = load_config(os.path.join(site_dir, "config.json"))
    with open(out_path, "wb") as f:
        f.write(render_post(cfg, title, http_get(image_url)))
    print(f"Saved {out_path}")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "preview":
        preview(*sys.argv[2:6])
        sys.exit(0)
    sites = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sites")
    failed = run_all(sites, http_get, lambda pid, tok: Facebook(pid, tok))
    sys.exit(1 if failed else 0)
