#!/usr/bin/env python3
"""Merge several RSS/Atom feeds, keep only ALDI posts, newest first.
Writes docs/index.html, docs/feed.xml, docs/items.json (history) and docs/img/ (saved images).
Standard library only."""
import hashlib, html, json, re, sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime, format_datetime
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

ROOT = Path(__file__).parent
OUT = ROOT / "docs"
IMG = OUT / "img"
UK = ZoneInfo("Europe/London")
# matches Aldi, ALDI, Aldi's, #aldiuk, #aldifinds ... but not Aldington/Aldine
KEYWORD = re.compile(r"\baldi(?!n)\w*", re.I)
MAX_ITEMS = 300
ATOM = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
UA = "Mozilla/5.0 (compatible; aldi-feed/1.1)"


def load_feeds():
    feeds = []
    for line in (ROOT / "feeds.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        name, url = [p.strip() for p in line.split("|", 1)]
        if "example.com" in url:
            continue
        feeds.append((name, url))
    return feeds


def parse_date(text):
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)
    except Exception:
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def strip_html(s):
    s = re.sub(r"<br\s*/?>|</p>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(s)).strip()


def text_of(el, tag):
    c = el.find(tag)
    return (c.text or "").strip() if c is not None and c.text else ""


def parse_feed(name, xml_bytes):
    root = ET.fromstring(xml_bytes)
    if name.lower() in ("", "auto") or re.fullmatch(r"source \d+", name, re.I):  # use the page's own name
        name = text_of(root, "channel/title") or text_of(root, f"{ATOM}title") or "Unknown source"
    items = []
    entries = root.findall(".//item") or root.findall(f".//{ATOM}entry")
    for e in entries:
        is_atom = e.tag == f"{ATOM}entry"
        if is_atom:
            raw = text_of(e, f"{ATOM}content") or text_of(e, f"{ATOM}summary")
            title = text_of(e, f"{ATOM}title")
            link_el = e.find(f"{ATOM}link")
            link = link_el.get("href", "") if link_el is not None else ""
            date = parse_date(text_of(e, f"{ATOM}published") or text_of(e, f"{ATOM}updated"))
            guid = text_of(e, f"{ATOM}id") or link
        else:
            raw = text_of(e, f"{CONTENT}encoded") or text_of(e, "description")
            title = text_of(e, "title")
            link = text_of(e, "link")
            date = parse_date(text_of(e, "pubDate") or text_of(e, "{http://purl.org/dc/elements/1.1/}date"))
            guid = text_of(e, "guid") or link
        body = strip_html(raw)
        title = strip_html(title) or (body[:90] + ("…" if len(body) > 90 else ""))
        image = ""
        m = e.find(f"{MEDIA}content")
        enc = e.find("enclosure")
        if m is not None:
            image = m.get("url", "")
        elif enc is not None and "image" in (enc.get("type") or ""):
            image = enc.get("url", "")
        else:
            img = re.search(r'<img[^>]+src=["\']([^"\']+)', html.unescape(raw))
            image = img.group(1) if img else ""
        if not (guid or link):
            continue
        items.append({
            "id": guid or link, "source": name, "title": title, "link": link,
            "text": body[:1500], "image": image,
            "date": (date or datetime.now(timezone.utc)).isoformat(),
        })
    return name, items


def fetch(url, with_type=False):
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=30) as r:
        data = r.read()
        return (data, r.headers.get("Content-Type", "")) if with_type else data


def localize_image(it):
    """Facebook image links expire after a few days, so save a copy in the repo."""
    if it.get("local") or not it.get("image"):
        return
    try:
        data, ctype = fetch(it["image"], with_type=True)
        if len(data) > 4_000_000 or len(data) < 100:
            return
        ext = ".png" if "png" in ctype else ".webp" if "webp" in ctype else ".jpg"
        name = hashlib.sha1(it["id"].encode()).hexdigest()[:16] + ext
        IMG.mkdir(parents=True, exist_ok=True)
        (IMG / name).write_bytes(data)
        it["local"] = "img/" + name
    except Exception as ex:
        print(f"WARNING: could not save image for {it['id'][:30]}: {ex}", file=sys.stderr)


def main():
    OUT.mkdir(exist_ok=True)
    history_file = OUT / "items.json"
    history = {}
    if history_file.exists():
        for it in json.loads(history_file.read_text(encoding="utf-8")):
            history[it["id"]] = it

    feeds = load_feeds()
    if not feeds:
        print("No feeds configured in feeds.txt yet.")
    failures = 0
    stats = []
    for idx, (name, url) in enumerate(feeds, 1):
        try:
            real, found = parse_feed(name, fetch(url))
            matched = [it for it in found if KEYWORD.search(it["title"] + " " + it["text"])]
            for it in matched:
                if it["id"] in history:
                    history[it["id"]]["source"] = real
                else:
                    history[it["id"]] = it
            for it in history.values():  # fix old "Source N" labels saved by earlier versions
                if it["source"] == f"Source {idx}":
                    it["source"] = real
            newest = max((i["date"] for i in found), default="")
            oldest = min((i["date"] for i in found), default="")
            stats.append({"name": real, "read": len(found), "aldi": len(matched), "newest": newest,
                          "oldest": oldest, "ok": True})
        except Exception as ex:  # one broken feed must not stop the rest
            failures += 1
            stats.append({"name": name, "read": 0, "aldi": 0, "newest": "", "ok": False, "error": str(ex)[:120]})
            print(f"WARNING: {name}: {ex}", file=sys.stderr)

    items = sorted(history.values(), key=lambda i: i["date"], reverse=True)[:MAX_ITEMS]
    for it in items:
        localize_image(it)
    # delete saved images that are no longer used
    if IMG.exists():
        keep = {Path(i["local"]).name for i in items if i.get("local")}
        for f in IMG.iterdir():
            if f.name not in keep:
                f.unlink()

    history_file.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    write_rss(items)
    write_html(items, failures, len(feeds), stats)
    print(f"{len(items)} ALDI items, {failures}/{len(feeds)} feeds failed")


def write_rss(items):
    esc = html.escape
    now = format_datetime(datetime.now(timezone.utc))
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<rss version="2.0"><channel><title>ALDI UK new items</title>',
             '<description>ALDI posts from followed Facebook sources, newest first</description>',
             f'<link>.</link><lastBuildDate>{now}</lastBuildDate>']
    for i in items:
        d = format_datetime(datetime.fromisoformat(i["date"]))
        parts.append(
            f'<item><title>{esc(i["title"])}</title><link>{esc(i["link"])}</link>'
            f'<guid isPermaLink="false">{esc(i["id"])}</guid><pubDate>{d}</pubDate>'
            f'<description>{esc(i["text"])}</description><source url="{esc(i["link"])}">{esc(i["source"])}</source></item>')
    parts.append("</channel></rss>")
    (OUT / "feed.xml").write_text("\n".join(parts), encoding="utf-8")


VIDEO_LINK = re.compile(r"/reels?/|/videos?/|/watch|video\.php|fb\.watch", re.I)


def write_html(items, failures, total, stats=()):
    esc = html.escape
    cards = []
    for i in items:
        d = datetime.fromisoformat(i["date"]).astimezone(UK).strftime("%a %d %b %Y, %H:%M")
        src = i.get("local") or i.get("image") or ""
        is_video = bool(VIDEO_LINK.search(i["link"] or ""))
        vchip = ' <span class="vid">▶ Video</span>' if is_video else ""
        if src and is_video:  # videos can't play here, so the thumbnail opens the post on Facebook
            img = (f'<a class="thumb" href="{esc(i["link"])}" target="_blank" rel="noopener" '
                   f'aria-label="Watch video on Facebook"><img loading="lazy" src="{esc(src)}" alt="">'
                   f'<span class="play">▶ Video</span></a>')
        elif src:
            img = (f'<button class="thumb" type="button" data-full="{esc(src)}" aria-label="View image larger">'
                   f'<img loading="lazy" src="{esc(src)}" alt=""></button>')
        else:
            img = ""
        body = ""
        if i["text"].strip() and i["text"].strip() != i["title"].strip():
            body = "<p>" + esc(i["text"][:400]).replace("\n", "<br>") + "</p>"
        link = (f'<a href="{esc(i["link"])}" target="_blank" rel="noopener">View original post</a>'
                if i["link"] else "")
        cards.append(
            f'<article>{img}<div class="body"><div class="meta"><span class="src">{esc(i["source"])}</span>{vchip}'
            f' · {esc(d)}</div><h2>{esc(i["title"])}</h2>{body}{link}</div></article>')
    rows = []
    for st in stats:
        if st["ok"]:
            fmt = lambda v: datetime.fromisoformat(v).astimezone(UK).strftime("%d %b %H:%M") if v else "n/a"
            rows.append(f'<li><b>{esc(st["name"])}</b>: the feed only holds {st["read"]} posts, from '
                        f'{fmt(st.get("oldest"))} to {fmt(st["newest"])}; {st["aldi"]} of them mention ALDI</li>')
        else:
            rows.append(f'<li><b>{esc(st["name"])}</b>: could not be read ({esc(st.get("error", ""))})</li>')
    status = ('<details><summary>Source status</summary><ul>' + "".join(rows) + '</ul></details>') if rows else ""
    updated = datetime.now(UK).strftime("%d %b %Y %H:%M")
    warn = f'<p class="warn">{failures} of {total} sources could not be read on the last run.</p>' if failures else ""
    page = f"""<!doctype html><html lang="en-GB"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ALDI UK new items</title>
<link rel="alternate" type="application/rss+xml" href="feed.xml">
<style>
:root{{--bg:#f5f6f8;--card:#fff;--text:#1a1d21;--muted:#666;--accent:#00005f;--chip:#e6e9f5}}
@media(prefers-color-scheme:dark){{:root{{--bg:#14161a;--card:#1e2126;--text:#eceef1;--muted:#9aa0a8;--accent:#8fb4ff;--chip:#2b3350}}}}
body{{margin:0;font:16px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--text)}}
main{{max-width:860px;margin:0 auto;padding:16px}}
header p,.meta{{color:var(--muted);font-size:.85rem}}
article{{display:flex;gap:16px;background:var(--card);border-radius:10px;padding:14px;margin:12px 0}}
.thumb{{flex:none;width:220px;height:220px;padding:0;border:0;border-radius:8px;overflow:hidden;cursor:zoom-in;background:#0002}}
.thumb{{position:relative;display:block}}.thumb img{{width:100%;height:100%;object-fit:cover;display:block}}
.play,.vid{{background:rgba(0,0,0,.75);color:#fff;font-size:.78rem;font-weight:600;padding:1px 9px;border-radius:99px}}
.play{{position:absolute;left:8px;bottom:8px}}.vid{{display:inline-block;margin-left:4px}}
.src{{display:inline-block;background:var(--chip);color:var(--accent);font-weight:600;padding:1px 8px;border-radius:99px}}
details{{margin:24px 0;color:var(--muted);font-size:.9rem}}summary{{cursor:pointer}}h2{{font-size:1.1rem;margin:6px 0}} a{{color:var(--accent)}} .warn{{color:#c0392b}}
#lb{{position:fixed;inset:0;background:rgba(0,0,0,.88);display:none;align-items:center;justify-content:center;z-index:50;cursor:zoom-out;padding:12px}}
#lb.open{{display:flex}} #lb img{{max-width:100%;max-height:100%;object-fit:contain;border-radius:6px}}
@media(max-width:560px){{article{{flex-direction:column}}.thumb{{width:100%;height:auto;max-height:340px}}.thumb img{{height:auto}}}}
</style></head><body><main>
<header><h1>ALDI UK new items</h1><p>Updated {updated} · <a href="feed.xml">RSS feed</a></p>{warn}</header>
{"".join(cards) or "<p>No ALDI posts yet.</p>"}
{status}
</main>
<div id="lb" role="dialog" aria-label="Image viewer"><img alt=""></div>
<script>
const lb=document.getElementById('lb'),big=lb.querySelector('img');
document.addEventListener('click',e=>{{const t=e.target.closest('button.thumb');
if(t){{big.src=t.dataset.full;lb.classList.add('open');}}else if(lb.classList.contains('open')){{lb.classList.remove('open');big.removeAttribute('src');}}}});
document.addEventListener('keydown',e=>{{if(e.key==='Escape'){{lb.classList.remove('open');big.removeAttribute('src');}}}});
</script></body></html>"""
    (OUT / "index.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
