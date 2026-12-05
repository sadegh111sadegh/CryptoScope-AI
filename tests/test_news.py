import unittest
from datetime import datetime, timezone

from news import parse_date, parse_feed, group_duplicate_stories, rank_sources, _same_story


class NewsSourceTests(unittest.TestCase):
    def test_parse_rss_and_atom_timestamps(self):
        rss = """<rss><channel><item><title>Bitcoin ETF sees large outflows</title><link>https://one.test/a</link><pubDate>Sat, 05 Dec 2026 10:00:00 GMT</pubDate><description>Summary</description></item></channel></rss>"""
        atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Bitcoin ETF sees large outflows</title><link href="https://two.test/a"/><published>2026-12-05T10:05:00Z</published><summary>Summary</summary></entry></feed>"""
        a = parse_feed(rss, "Outlet A")
        b = parse_feed(atom, "Outlet B")
        self.assertEqual(len(a), 1)
        self.assertEqual(len(b), 1)
        self.assertEqual(a[0]["published_dt"], datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc))
        self.assertEqual(b[0]["source"], "Outlet B")

    def test_duplicate_story_detected_across_different_headlines(self):
        self.assertTrue(_same_story(
            "Bitcoin ETF records $700 million outflows as BTC drops",
            "BTC falls as spot Bitcoin funds see $700 million in outflows",
        ))

    def test_earliest_source_wins_and_ranking_counts_only_duplicate_stories(self):
        base = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
        articles = [
            {"title": "Bitcoin ETF sees large outflows", "source": "Outlet A", "published_dt": base, "published": base.isoformat()},
            {"title": "Bitcoin ETF records large outflows", "source": "Outlet B", "published_dt": base.replace(minute=8), "published": base.replace(minute=8).isoformat()},
            {"title": "Ethereum upgrade goes live", "source": "Outlet C", "published_dt": base, "published": base.isoformat()},
        ]
        groups = group_duplicate_stories(articles)
        duplicated = [g for g in groups if g["coverage_count"] >= 2]
        self.assertEqual(len(duplicated), 1)
        self.assertEqual(duplicated[0]["first_source"], "Outlet A")
        self.assertEqual(duplicated[0]["lead_minutes"], 8)
        ranking = rank_sources(groups)
        self.assertEqual(ranking[0]["source"], "Outlet A")
        self.assertEqual(ranking[0]["first_count"], 1)

    def test_simultaneous_timestamps_are_not_ranked_as_a_clear_winner(self):
        base = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
        articles = [
            {"title": "Bitcoin ETF sees large outflows", "source": "Outlet A", "published_dt": base, "published": base.isoformat()},
            {"title": "Bitcoin ETF records large outflows", "source": "Outlet B", "published_dt": base.replace(second=30), "published": base.replace(second=30).isoformat()},
        ]
        groups = group_duplicate_stories(articles)
        self.assertEqual(groups[0]["first_source"], "انتشار تقریباً هم‌زمان")
        self.assertEqual(set(groups[0]["first_sources"]), {"Outlet A", "Outlet B"})
        self.assertEqual(rank_sources(groups), [])

    def test_date_parser_rejects_missing_timestamp(self):
        self.assertIsNone(parse_date(""))


if __name__ == "__main__":
    unittest.main()
