import html
import re
import requests
from html.parser import HTMLParser
from datetime import datetime, timezone

URL = "https://api.gdeltproject.org/api/v2/doc/doc"
TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
QUERIES = {
    "ژئوپلیتیک و انرژی": '(war OR invasion OR airstrike OR missile OR "military attack" OR "strait of hormuz" OR sanctions OR "oil supply disruption")',
    "اقتصاد کلان": '("Federal Reserve" OR "interest rate" OR inflation OR recession OR "central bank" OR "oil prices")',
    "کریپتو و مقررات": '("Bitcoin ETF" OR "crypto regulation" OR "SEC crypto" OR stablecoin OR "bitcoin reserve" OR exchange hack OR crypto exchange)',
}
CRITICAL = ("invasion", "declares war", "war begins", "airstrike", "missile strike", "military attack", "nuclear", "strait of hormuz", "oil facility", "oil supply disruption", "exchange collapse", "bank failure", "major exploit", "protocol hack")
IMPORTANT = ("sanctions", "ceasefire", "peace talks", "federal reserve", "interest rate", "rate cut", "rate hike", "inflation", "bitcoin etf", "crypto regulation", "bitcoin reserve", "stablecoin", "exchange hack", "sec ", "liquidation", "etf outflow", "etf inflow")

class ArticleTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_paragraph = False
        self.in_title = False
        self.skip_depth = 0
        self.paragraphs = []
        self.title_parts = []
        self.current = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = True
        if tag == "p":
            self.in_paragraph = True
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = False
        if tag == "p" and self.in_paragraph:
            value = clean_text(" ".join(self.current))
            if len(value) >= 70:
                self.paragraphs.append(value)
            self.in_paragraph = False
            self.current = []

    def handle_data(self, data):
        if self.skip_depth:
            return
        value = data.strip()
        if not value:
            return
        if self.in_title:
            self.title_parts.append(value)
        if self.in_paragraph:
            self.current.append(value)


def clean_text(value):
    return re.sub(r"\\s+", " ", html.unescape(value or "")).strip()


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
        response = session.get(url, timeout=18, headers={"Accept": "text/html,application/xhtml+xml"})
        response.raise_for_status()
        parser = ArticleTextParser()
        parser.feed(response.text[:1500000])
        if not parser.paragraphs:
            return ""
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
    sentences = re.split(r"(?<=[.!?])\\s+", body)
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


def fetch_news(max_records=25):
    result = {
        "items": [], "available": False, "feeds_ok": 0, "feeds_total": len(QUERIES),
        "errors": [], "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; CryptoScope-AI/3.0)"})
    seen, candidates = set(), []
    for category, query in QUERIES.items():
        try:
            response = session.get(URL, params={
                "query": query, "mode": "ArtList", "format": "json",
                "sort": "DateDesc", "maxrecords": max_records, "timespan": "48h",
            }, timeout=25)
            response.raise_for_status()
            payload = response.json()
            result["feeds_ok"] += 1
            for article in payload.get("articles", []):
                title = clean_text(article.get("title") or "")
                link = (article.get("url") or "").strip()
                if not title or not link or link in seen or not link.startswith(("https://", "http://")):
                    continue
                seen.add(link)
                candidates.append({
                    "title": title, "url": link,
                    "source": article.get("domain") or "منبع نامشخص",
                    "published": article.get("seendate") or "", "category": category,
                })
        except Exception as exc:
            result["errors"].append(category + ": " + str(exc))
    result["available"] = result["feeds_ok"] > 0

    # Read a bounded set of recent articles; only verified full-text summaries are reported.
    candidates.sort(key=lambda item: item["published"], reverse=True)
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
        item.update({
            "score": score, "level": level,
            "importance_label": "🚨 بسیار مهم" if score >= 90 else "🔴 مهم",
            "summary_fa": summary, "impact_fa": impact,
        })
        result["items"].append(item)
    result["items"].sort(key=lambda item: (item["score"], item["published"]), reverse=True)
    return result
