import difflib
import email.utils
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse

import requests

# Direct publisher feeds: ranking uses the publication timestamp supplied by each outlet.
SOURCES = {
    "Crypto Briefing": "https://cryptobriefing.com/feed/",
    "Cointelegraph": "https://cointelegraph.com/rss",
    "U.Today": "https://u.today/rss",
    "The Block": "https://www.theblock.co/rss.xml",
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "Decrypt": "https://decrypt.co/feed",
    "CryptoSlate": "https://cryptoslate.com/feed/",
    "CryptoPotato": "https://cryptopotato.com/feed/",
    "Bitcoin Magazine": "https://bitcoinmagazine.com/feed",
}
TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
WINDOW_HOURS = 48
PER_SOURCE_LIMIT = 30
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_QUERIES = {
    "ژئوپلیتیک و انرژی": '(war OR invasion OR airstrike OR missile OR "military attack" OR "strait of hormuz" OR sanctions OR "oil supply disruption")',
    "اقتصاد کلان": '("Federal Reserve" OR "interest rate" OR inflation OR recession OR "central bank" OR "oil prices")',
    "کریپتو و مقررات": '("Bitcoin ETF" OR "crypto regulation" OR "SEC crypto" OR stablecoin OR "bitcoin reserve" OR exchange hack OR crypto exchange)',
}

CRITICAL = (
    "invasion", "declares war", "war begins", "airstrike", "missile strike",
    "military attack", "nuclear", "strait of hormuz", "oil facility",
    "oil supply disruption", "exchange collapse", "bank failure",
    "major exploit", "protocol hack", "insolvency",
)
IMPORTANT = (
    "sanctions", "ceasefire", "peace talks", "federal reserve", "interest rate",
    "rate cut", "rate hike", "inflation", "bitcoin etf", "crypto regulation",
    "bitcoin reserve", "stablecoin", "exchange hack", "sec ", "liquidation",
    "etf outflow", "etf inflow", "blackrock", "microstrategy", "treasury",
)


class ArticleTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_paragraph = False
        self.current = []
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1
        if self.skip_depth:
            return
        if tag == "p":
            self.in_paragraph = True
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag == "p" and self.in_paragraph:
            value = clean_text(" ".join(self.current))
            if len(value) >= 70:
                self.paragraphs.append(value)
            self.in_paragraph = False
            self.current = []

    def handle_data(self, data):
        if self.skip_depth or not self.in_paragraph:
            return
        value = data.strip()
        if value:
            self.current.append(value)


def clean_text(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def parse_date(value):
    if not value:
        return None
    value = str(value).strip()
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed:
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _local_name(tag):
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(xml_text, source):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    entries = [node for node in root.iter() if _local_name(node.tag) in ("item", "entry")]
    output = []
    for entry in entries[:PER_SOURCE_LIMIT]:
        fields = {}
        links = []
        for child in list(entry):
            key = _local_name(child.tag)
            value = "".join(child.itertext()).strip()
            if key == "link":
                href = child.attrib.get("href")
                if href:
                    links.append(href)
                elif value:
                    links.append(value)
            elif key in ("encoded", "content") and not value:
                continue
            elif value:
                fields[key] = value
        title = clean_text(fields.get("title", ""))
        link = links[0] if links else fields.get("guid", "")
        if link and not link.startswith(("http://", "https://")):
            link = ""
        published_raw = (
            fields.get("published") or fields.get("pubdate") or
            fields.get("date") or fields.get("updated") or fields.get("created")
        )
        published = parse_date(published_raw)
        summary = clean_text(
            fields.get("description") or fields.get("summary") or
            fields.get("content") or fields.get("encoded") or ""
        )
        if title and link and published:
            output.append({
                "title": title,
                "url": link,
                "source": source,
                "published_dt": published,
                "published": published.isoformat(),
                "feed_summary": summary[:2500],
            })
    return output


def _normal_title(value):
    value = clean_text(value).casefold()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    value = re.sub(r"\b(the|a|an|and|or|to|of|for|in|on|with|as|at|by|after|before)\b", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"\bbtc\b", "bitcoin", value)
    value = re.sub(r"\bfunds\b", "etf", value)
    return value


def _same_story(first, second):
    a = _normal_title(first)
    b = _normal_title(second)
    if not a or not b:
        return False
    if a == b:
        return True
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    words_a = set(a.split())
    words_b = set(b.split())
    overlap = len(words_a & words_b) / max(1, min(len(words_a), len(words_b)))
    return ratio >= 0.76 or (len(words_a & words_b) >= 5 and overlap >= 0.68)


def group_duplicate_stories(articles):
    groups = []
    for article in sorted(articles, key=lambda x: x["published_dt"]):
        matched = None
        for group in groups:
            if any(_same_story(article["title"], item["title"]) for item in group["articles"]):
                matched = group
                break
        if matched is None:
            groups.append({"articles": [article]})
        else:
            matched["articles"].append(article)

    result = []
    for group in groups:
        items = sorted(group["articles"], key=lambda x: x["published_dt"])
        # One item per outlet: use that outlet's earliest timestamp for this story.
        by_source = {}
        for item in items:
            current = by_source.get(item["source"])
            if current is None or item["published_dt"] < current["published_dt"]:
                by_source[item["source"]] = item
        timeline = sorted(by_source.values(), key=lambda x: x["published_dt"])
        first = timeline[0]
        second = timeline[1] if len(timeline) > 1 else None
        lead_minutes = (
            round((second["published_dt"] - first["published_dt"]).total_seconds() / 60, 1)
            if second else None
        )
        tied_first = bool(second and lead_minutes is not None and lead_minutes <= 1.0)
        earliest_sources = [
            item["source"] for item in timeline
            if (item["published_dt"] - first["published_dt"]).total_seconds() <= 60
        ]
        result.append({
            "title": first["title"],
            "story_key": _normal_title(first["title"]),
            "first_source": "انتشار تقریباً هم‌زمان" if tied_first else first["source"],
            "first_sources": earliest_sources,
            "first_published": first["published"],
            "first_published_dt": first["published_dt"],
            "coverage_count": len(timeline),
            "coverage_sources": [item["source"] for item in timeline],
            "source_timeline": [
                {"source": item["source"], "published": item["published"]}
                for item in timeline
            ],
            "lead_minutes": lead_minutes,
            "articles": items,
        })
    return result


def rank_sources(story_groups):
    wins = {}
    lead_totals = {}
    lead_counts = {}
    comparable = [
        group for group in story_groups
        if group["coverage_count"] >= 2
        and group.get("lead_minutes") is not None
        and group["lead_minutes"] > 1.0
    ]
    for group in comparable:
        winner = group["first_source"]
        wins[winner] = wins.get(winner, 0) + 1
        if group["lead_minutes"] is not None:
            lead_totals[winner] = lead_totals.get(winner, 0.0) + group["lead_minutes"]
            lead_counts[winner] = lead_counts.get(winner, 0) + 1
    ranking = []
    for source, count in wins.items():
        ranking.append({
            "source": source,
            "first_count": count,
            "stories_compared": len(comparable),
            "first_pct": round(100 * count / max(1, len(comparable)), 1),
            "avg_lead_minutes": round(lead_totals[source] / lead_counts[source], 1)
            if lead_counts.get(source) else None,
        })
    return sorted(ranking, key=lambda x: (-x["first_count"], -(x["avg_lead_minutes"] or 0), x["source"]))


def classify(title, body=""):
    text = (title + " " + body).casefold()
    critical_hits = sum(1 for term in CRITICAL if term in text)
    important_hits = sum(1 for term in IMPORTANT if term in text)
    if critical_hits:
        return 95, "بحرانی", "رویداد می‌تواند ریسک سیستماتیک، امنیت شبکه یا عرضه انرژی را تحت تأثیر قرار دهد."
    if important_hits >= 2:
        return 85, "مهم", "جزئیات متن، اثر بالقوه بر نقدینگی، مقررات یا قیمت بازار را تأیید می‌کند."
    if important_hits == 1:
        return 72, "مهم", "موضوع خبر مستقیماً به سیاست پولی، جریان ETF یا مقررات و زیرساخت کریپتو مربوط است."
    return 35, "پیگیری", "ارتباط مستقیم و پرقدرتی با حرکت کلی بازار از متن خبر تأیید نشد."


def fetch_article_text(session, url):
    try:
        response = session.get(
            url, timeout=18,
            headers={"User-Agent": "Mozilla/5.0 (compatible; CryptoScope-AI/3.1)", "Accept": "text/html"},
        )
        response.raise_for_status()
        parser = ArticleTextParser()
        parser.feed(response.text[:1500000])
        return " ".join(parser.paragraphs[:8])[:9000]
    except Exception:
        return ""


def translate_to_persian(session, text):
    if not text:
        return ""
    try:
        response = session.get(
            TRANSLATE_URL,
            params={"client": "gtx", "sl": "auto", "tl": "fa", "dt": "t", "q": text[:4500]},
            timeout=18,
        )
        response.raise_for_status()
        payload = response.json()
        return clean_text("".join(part[0] for part in payload[0] if part and part[0]))
    except Exception:
        return ""


def summarize_article(session, body):
    if not body:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", body)
    useful, seen = [], set()
    for sentence in sentences:
        sentence = clean_text(sentence)
        if len(sentence) < 55 or sentence.casefold() in seen:
            continue
        seen.add(sentence.casefold())
        useful.append(sentence)
        if len(useful) == 3:
            break
    if not useful:
        return ""
    translated = translate_to_persian(session, " ".join(useful))
    return translated[:850] if translated else ""


def _source_groups(articles):
    groups = group_duplicate_stories(articles)
    return groups, rank_sources(groups)


def fetch_gdelt_discovery(session, direct_articles, cutoff, now):
    """Keep the old macro/geopolitical discovery coverage; never use GDELT indexing time for speed ranking."""
    found = []
    direct_titles = [item["title"] for item in direct_articles]
    seen_urls = set()
    for category, query in GDELT_QUERIES.items():
        try:
            response = session.get(GDELT_URL, params={
                "query": query, "mode": "ArtList", "format": "json",
                "sort": "DateDesc", "maxrecords": 12, "timespan": "48h",
            }, timeout=20)
            response.raise_for_status()
            for article in response.json().get("articles", []):
                title = clean_text(article.get("title") or "")
                url = (article.get("url") or "").strip()
                raw_date = article.get("seendate") or ""
                try:
                    published_dt = datetime.strptime(raw_date, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                except (TypeError, ValueError):
                    published_dt = None
                if not title or not url.startswith(("https://", "http://")) or url in seen_urls:
                    continue
                if not published_dt or published_dt < cutoff or published_dt > now + timedelta(minutes=10):
                    continue
                if any(_same_story(title, existing) for existing in direct_titles):
                    continue
                if any(_same_story(title, item["title"]) for item in found):
                    continue
                seen_urls.add(url)
                found.append({
                    "title": title, "url": url,
                    "source": article.get("domain") or urlparse(url).netloc,
                    "published_dt": published_dt, "published": published_dt.isoformat(),
                    "feed_summary": "", "category": category,
                    "ranking_eligible": False,
                })
        except Exception:
            continue
    return found


def fetch_news(max_records=PER_SOURCE_LIMIT):
    result = {
        "items": [], "available": False, "feeds_ok": 0, "feeds_total": len(SOURCES),
        "errors": [], "checked_at": datetime.now(timezone.utc).isoformat(),
        "source_ranking": [], "duplicate_stories": 0, "compared_stories": 0, "rankable_stories": 0,
    }
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; CryptoScope-AI/3.1)"})
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=WINDOW_HOURS)
    articles, seen_urls = [], set()

    for source, feed_url in SOURCES.items():
        try:
            response = session.get(feed_url, timeout=18, headers={"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"})
            response.raise_for_status()
            feed_items = parse_feed(response.text, source)
            result["feeds_ok"] += 1
            for item in feed_items[:max_records]:
                if item["published_dt"] < cutoff or item["published_dt"] > now + timedelta(minutes=10):
                    continue
                if item["url"] in seen_urls:
                    continue
                seen_urls.add(item["url"])
                articles.append(item)
        except Exception as exc:
            result["errors"].append(source + ": " + str(exc)[:180])

    result["available"] = result["feeds_ok"] > 0
    groups, ranking = _source_groups(articles)
    discovery_articles = fetch_gdelt_discovery(session, articles, cutoff, now)
    result["source_ranking"] = ranking
    result["duplicate_stories"] = sum(1 for group in groups if group["coverage_count"] >= 2)
    result["compared_stories"] = sum(1 for group in groups if group["coverage_count"] >= 2)
    result["rankable_stories"] = sum(
        1 for group in groups
        if group["coverage_count"] >= 2 and group.get("lead_minutes") is not None and group["lead_minutes"] > 1.0
    )

    # For every multi-source story, mark the earliest publisher on each article.
    article_to_group = {}
    for group in groups:
        for article in group["articles"]:
            article_to_group[article["url"]] = group

    candidates = sorted(articles + discovery_articles, key=lambda item: item["published_dt"], reverse=True)
    for item in candidates[:12]:
        body = fetch_article_text(session, item["url"])
        if not body:
            continue
        score, level, impact = classify(item["title"], body)
        if score < 70:
            continue
        summary = summarize_article(session, body)
        if not summary:
            continue
        group = article_to_group.get(item["url"], {})
        direct_ranked = item.get("ranking_eligible", True)
        item.update({
            "ranking_eligible": direct_ranked,
            "category": item.get("category") or "کریپتو",
            "score": score,
            "level": level,
            "importance_label": "🚨 بسیار مهم" if score >= 90 else "🔴 مهم",
            "summary_fa": summary,
            "impact_fa": impact,
            "story_key": group.get("story_key") or _normal_title(item["title"]),
            "first_source": group.get("first_source", item["source"]) if direct_ranked else None,
            "first_sources": group.get("first_sources", [item["source"]]) if direct_ranked else [],
            "first_published": group.get("first_published", item["published"]) if direct_ranked else None,
            "coverage_count": group.get("coverage_count", 1),
            "coverage_sources": group.get("coverage_sources", [item["source"]]),
            "lead_minutes": group.get("lead_minutes"),
            "source_timeline": group.get("source_timeline", []),
            "is_first_report": direct_ranked and item["source"] == group.get("first_source", item["source"]),
        })
        result["items"].append(item)

    # A story appears only once in the Telegram report, represented by its earliest source.
    unique_important = {}
    for item in result["items"]:
        group_key = item.get("story_key") or _normal_title(item["title"])
        current = unique_important.get(group_key)
        if current is None or item["score"] > current["score"]:
            unique_important[group_key] = item
    result["items"] = sorted(
        unique_important.values(),
        key=lambda item: (item["score"], item["published_dt"]),
        reverse=True,
    )
    return result
