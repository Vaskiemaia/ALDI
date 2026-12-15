#!/usr/bin/env python3
"""Merge several RSS/Atom feeds, keep only ALDI posts, newest first.
Writes docs/index.html, docs/feed.xml and docs/items.json (history). Standard library only."""
import html, json, re, sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime, format_datetime
from pathlib import Path
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT = Path(__file__).parent
OUT = ROOT / "docs"
KEYWORD = re.compile(r"\baldi\b", re.I)
MAX_ITEMS = 300
ATOM = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
UA = "Mozilla/5.0 (compatible; aldi-feed/1.0)"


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
    return items


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=30) as r:
        return r.read()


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
    for name, url in feeds:
        try:
            for it in parse_feed(name, fetch(url)):
                if KEYWORD.search(it["title"] + " " + it["text"]) and it["id"] not in history:
                    history[it["id"]] = it
        except Exception as ex:  # one broken feed must not stop the rest
            failures += 1
            print(f"WARNING: {name}: {ex}", file=sys.stderr)

    items = sorted(history.values(), key=lambda i: i["date"], reverse=True)[:MAX_ITEMS]
    history_file.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    write_rss(items)
    write_html(items, failures, len(feeds))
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


def write_html(items, failures, total):
    esc = html.escape
    cards = []
    for i in items:
        d = datetime.fromisoformat(i["date"]).strftime("%a %d %b %Y, %H:%M")
        img = f'<img loading="lazy" src="{esc(i["image"])}" alt="">' if i["image"] else ""
        text = esc(i["text"][:400]).replace("\n", "<br>")
        link = f'<a href="{esc(i["link"])}" target="_blank" rel="noopener">View original post</a>' if i["link"] else ""
        cards.append(f'<article>{img}<div><div class="meta">{esc(d)} · {esc(i["source"])}</div>'
                     f'<h2>{esc(i["title"])}</h2><p>{text}</p>{link}</div></article>')
    updated = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    warn = f'<p class="warn">{failures} of {total} sources could not be read on the last run.</p>' if failures else ""
    page = f"""<!doctype html><html lang="en-GB"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ALDI UK new items</title>
<link rel="alternate" type="application/rss+xml" href="feed.xml">
<style>
:root{{--bg:#f5f6f8;--card:#fff;--text:#1a1d21;--muted:#666;--accent:#00005f}}
@media(prefers-color-scheme:dark){{:root{{--bg:#14161a;--card:#1e2126;--text:#eceef1;--muted:#9aa0a8;--accent:#8fb4ff}}}}
body{{margin:0;font:16px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--text)}}
main{{max-width:760px;margin:0 auto;padding:16px}}
header p,.meta{{color:var(--muted);font-size:.85rem}}
article{{display:flex;gap:14px;background:var(--card);border-radius:10px;padding:14px;margin:12px 0}}
article img{{width:120px;height:120px;object-fit:cover;border-radius:8px;flex:none}}
h2{{font-size:1.05rem;margin:4px 0}} a{{color:var(--accent)}} .warn{{color:#c0392b}}
@media(max-width:520px){{article{{flex-direction:column}}article img{{width:100%;height:auto;max-height:240px}}}}
</style></head><body><main>
<header><h1>ALDI UK new items</h1><p>Updated {updated} · <a href="feed.xml">RSS feed</a></p>{warn}</header>
{"".join(cards) or "<p>No ALDI posts yet.</p>"}
</main></body></html>"""
    (OUT / "index.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
