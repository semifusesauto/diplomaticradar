from datetime import datetime, timedelta, timezone
import sync_intel


def run_tests():
    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    recent = (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    stale = (now - timedelta(hours=49)).isoformat().replace("+00:00", "Z")

    assert sync_intel.recency_multiplier(None, now) == 0.5
    assert sync_intel.recency_multiplier("not-a-date", now) == 0.5
    assert sync_intel.recency_multiplier(
        (now - timedelta(hours=5, minutes=59)).isoformat(), now
    ) == 1.5
    assert sync_intel.recency_multiplier(
        (now - timedelta(hours=6)).isoformat(), now
    ) == 1.0
    assert sync_intel.recency_multiplier(
        (now - timedelta(hours=24)).isoformat(), now
    ) == 0.6
    assert sync_intel.recency_multiplier(
        (now - timedelta(hours=48)).isoformat(), now
    ) == 0.3

    rss = """<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <title>Official ceasefire talks</title><link>https://example.com/statement</link>
      <pubDate>2027-01-02T10:00:00Z</pubDate>
    </item></channel></rss>"""
    parsed = sync_intel.parse_rss_xml(rss, "Test Ministry", "official_statement")
    assert parsed[0]["source_type"] == "official_statement"
    assert parsed[0]["published_at"] == recent
    parsed_es = sync_intel.parse_rss_xml(rss, "Ministerio", "official_statement", "es")
    assert parsed_es[0]["lang"] == "es"
    assert next(f for f in sync_intel.RSS_FEEDS if f["name"].startswith("Spain Ministry"))["lang"] == "es"
    assert sync_intel.parse_pubdate("") == ""
    history_feeds = sync_intel.build_meeting_history_feeds()
    assert len(history_feeds) == 3
    assert all(feed["source_type"] == "historical_search" for feed in history_feeds)
    assert any(feed["search_since"] == "1979-01-01" for feed in history_feeds)

    items = [
        {
            "title": "United States and Turkey announce ceasefire talks",
            "description": "",
            "url": "https://example.com/recent",
            "source": "Test Ministry",
            "source_type": "official_statement",
            "published_at": recent,
        },
        {
            "title": "United States and Turkey hold old peace talks",
            "description": "",
            "url": "https://example.com/stale",
            "source": "Test Ministry",
            "source_type": "official_statement",
            "published_at": stale,
        },
        {
            "title": "United States and Turkey announce border conflict",
            "description": "",
            "url": "https://example.com/news",
            "source": "Test News",
            "source_type": "news",
            "published_at": recent,
        },
    ]
    context = sync_intel.build_crisis_context(items, ["Test Ministry", "Test News"], now=now)
    assert len(context["official_statements"]) == 1
    assert context["official_statements"][0]["source_type"] == "official_statement"
    assert context["official_statements"][0]["source_url"] == "https://example.com/recent"
    assert any(h["source_type"] == "news" for h in context["headlines"])
    assert any(h["source_type"] == "official_statement" for h in context["headlines"])
    recent_score = next(
        h["score"] for h in context["headlines"] if h["title"].endswith("announce ceasefire talks")
    )
    old_score = next(
        h["score"] for h in context["headlines"] if h["title"].endswith("old peace talks")
    )
    assert recent_score == 10.5 and old_score == 2.1
    assert context["headlines"][0]["score"] == recent_score
    assert context["active_country_pairs"][0]["score"] == 21.6

    candidate_context = sync_intel.build_crisis_context(
        [
            {
                "title": "United States and Iran resume mediation talks in Doha",
                "description": "",
                "url": "https://example.com/iran-doha-talks",
                "source": "Test News",
                "source_type": "news",
                "published_at": recent,
            },
            {
                "title": "US and Cuba discuss diplomatic talks in Havana",
                "description": "",
                "url": "https://example.com/us-cuba-talks",
                "source": "Test News",
                "source_type": "news",
                "published_at": recent,
            },
        ],
        ["Test News"],
        now=now,
    )
    iran_candidates = [
        candidate
        for candidate in candidate_context["meeting_candidates"]
        if candidate["pair"] == ["IR", "US"]
    ]
    assert any(candidate["hub"] == "Doha" for candidate in iran_candidates)
    assert any(
        candidate["hub"] == "Doha"
        and candidate["confidence"] == "medium"
        and "venue_mentioned" in candidate["signals"]
        for candidate in iran_candidates
    )
    cuba_candidates = [
        candidate
        for candidate in candidate_context["meeting_candidates"]
        if candidate["pair"] == ["CU", "US"]
    ]
    assert any(candidate["hub"] == "Havana" for candidate in cuba_candidates)
    assert "CU" in sync_intel.extract_countries("Cuba and Cuban officials meet in Havana")
    assert any(feed["name"] == "Google News Cuba-US Diplomacy" for feed in sync_intel.RSS_FEEDS)

    history_context = sync_intel.build_crisis_context(
        [
            {
                "title": "Iran and United States resume mediation talks",
                "description": "",
                "url": "https://example.com/current-iran-talks",
                "source": "Current News",
                "source_type": "news",
                "published_at": recent,
            },
            {
                "title": "Iran and United States held negotiations in Doha",
                "description": "",
                "url": "https://example.com/archive-doha",
                "source": "Archive Search",
                "source_type": "historical_search",
                "history_pair": ["IR", "US"],
                "history_since": "1979-01-01",
                "published_at": recent,
            },
            {
                "title": "Iran and United States deny talks in Doha",
                "description": "",
                "url": "https://example.com/denied-doha",
                "source": "Archive Search",
                "source_type": "historical_search",
                "history_pair": ["IR", "US"],
                "history_since": "1979-01-01",
                "published_at": recent,
            },
            {
                "title": "Ukraine and Russia talks in Ankara",
                "description": "",
                "url": "https://example.com/archive-ankara",
                "source": "Archive Search",
                "source_type": "historical_search",
                "history_pair": ["RU", "UA"],
                "history_since": "2014-01-01",
                "published_at": recent,
            },
        ],
        ["Current News", "Archive Search"],
        now=now,
    )
    doha = next(
        candidate
        for candidate in history_context["meeting_candidates"]
        if candidate["pair"] == ["IR", "US"] and candidate["hub"] == "Doha"
    )
    assert len(history_context["historical_search_results"]) == 3
    assert {
        tuple(result["pair"])
        for result in history_context["historical_search_results"]
    } == {("IR", "US"), ("RU", "UA")}
    assert doha["archive_hit_count"] == 1
    assert doha["archive_score"] == 1
    assert any(
        item["relation"] == "archive_search" and item["verified"] is False
        for item in doha["historical_evidence"]
    )
    assert doha["history_since"] == "1979-01-01"

    curated_precedents = [
        {
            "id": "direct-doha",
            "pair": ["IR", "US"],
            "venue": "Doha",
            "venue_country": "QA",
            "date": "2015-07-14",
            "status": "held",
            "source_title": "Verified Iran-US talks in Doha",
            "source": "Example Archive",
            "source_url": "https://example.com/verified-doha",
            "analogy_tags": ["nuclear_negotiation"],
        },
        {
            "id": "same-country",
            "pair": ["IR", "US"],
            "venue": "Tehran",
            "venue_country": "QA",
            "date": "2016-01-01",
            "status": "held",
            "source_title": "Verified talks in Qatar",
            "source": "Example Archive",
            "source_url": "https://example.com/verified-qatar",
            "analogy_tags": ["nuclear_negotiation"],
        },
        {
            "id": "analogy-doha",
            "pair": ["EG", "IL"],
            "venue": "Doha",
            "venue_country": "QA",
            "date": "2012-01-01",
            "status": "held",
            "source_title": "Comparable bilateral talks in Doha",
            "source": "Example Archive",
            "source_url": "https://example.com/analogy-doha",
            "analogy_tags": ["bilateral_backchannel"],
        },
        {
            "id": "proposed-only",
            "pair": ["IR", "US"],
            "venue": "Doha",
            "venue_country": "QA",
            "date": "2020-01-01",
            "status": "proposed",
            "source_title": "Proposed talks, not held",
            "source": "Example Archive",
            "source_url": "https://example.com/proposed-doha",
            "analogy_tags": ["nuclear_negotiation"],
        },
    ]
    history_candidates = sync_intel.build_meeting_candidates(
        history_context["active_country_pairs"],
        history_context["headlines"],
        history_context["official_statements"],
        now,
        historical_search_results=history_context["historical_search_results"],
        precedents=curated_precedents,
    )
    doha_with_precedents = next(
        candidate
        for candidate in history_candidates
        if candidate["pair"] == ["IR", "US"] and candidate["hub"] == "Doha"
    )
    doha_without_precedents = next(
        candidate
        for candidate in history_context["meeting_candidates"]
        if candidate["pair"] == ["IR", "US"] and candidate["hub"] == "Doha"
    )
    assert doha_with_precedents["direct_precedent_count"] == 1
    assert doha_with_precedents["same_country_precedent_count"] == 1
    assert doha_with_precedents["analogous_precedent_count"] == 1
    assert doha_with_precedents["signal_score"] == doha_without_precedents["signal_score"]
    assert doha_with_precedents["confidence"] == doha_without_precedents["confidence"]
    assert doha_with_precedents["precedent_score"] > 0
    assert doha_with_precedents["archive_score"] == 1
    assert doha_with_precedents["score"] > doha_with_precedents["signal_score"]

    many_archive_results = [
        {
            "pair": ["IR", "US"],
            "venue_matches": ["Doha"],
            "meeting_language": True,
            "denial_language": False,
            "title": f"Distinct Iran-US talks in Doha report {index}",
            "url": f"https://example.com/archive-doha-{index}",
            "reported_at": recent,
        }
        for index in range(12)
    ]
    many_archive_candidates = sync_intel.build_meeting_candidates(
        history_context["active_country_pairs"],
        history_context["headlines"],
        history_context["official_statements"],
        now,
        historical_search_results=many_archive_results,
        precedents=[],
    )
    doha_many_archive_hits = next(
        candidate
        for candidate in many_archive_candidates
        if candidate["pair"] == ["IR", "US"] and candidate["hub"] == "Doha"
    )
    assert doha_many_archive_hits["archive_hit_count"] == 12
    assert doha_many_archive_hits["archive_score"] == 5
    assert doha_many_archive_hits["precedent_score"] == 0

    non_diplomatic_hub_context = sync_intel.build_crisis_context(
        [
            {
                "title": "Iran and United States escalate conflict near Doha",
                "description": "",
                "url": "https://example.com/doha-conflict",
                "source": "Test News",
                "source_type": "news",
                "published_at": recent,
            }
        ],
        ["Test News"],
        now=now,
    )
    non_diplomatic_doha = next(
        candidate
        for candidate in non_diplomatic_hub_context["meeting_candidates"]
        if candidate["pair"] == ["IR", "US"] and candidate["hub"] == "Doha"
    )
    assert "mediator_country_mentioned" not in non_diplomatic_doha["signals"]
    assert "venue_mentioned" not in non_diplomatic_doha["signals"]
    assert non_diplomatic_doha["confidence"] == "low"

    conflict_only_context = sync_intel.build_crisis_context(
        [
            {
                "title": "Russia and Ukraine accuse each other of ceasefire violations",
                "description": "",
                "url": "https://example.com/ceasefire-violations",
                "source": "Test News",
                "source_type": "news",
                "published_at": recent,
            }
        ],
        ["Test News"],
        now=now,
    )
    conflict_candidates = [
        candidate
        for candidate in conflict_only_context["meeting_candidates"]
        if candidate["pair"] == ["RU", "UA"]
    ]
    assert conflict_candidates
    assert all(
        candidate["confidence"] == "low"
        and "diplomatic_language" not in candidate["signals"]
        for candidate in conflict_candidates
    )

    stale_candidate_context = sync_intel.build_crisis_context(
        [
            {
                "title": "Russia and Ukraine conduct mediation talks",
                "description": "",
                "url": "https://example.com/stale-talks",
                "source": "Test News",
                "source_type": "news",
                "published_at": (now - timedelta(hours=80)).isoformat(),
            }
        ],
        ["Test News"],
        now=now,
    )
    assert stale_candidate_context["meeting_candidates"] == []

    corroboration_context = sync_intel.build_crisis_context(
        [
            {
                "title": "United States and Turkey conduct ceasefire talks",
                "description": "",
                "url": "https://example.com/primary",
                "source": "Source A",
                "published_at": (now - timedelta(hours=2)).isoformat(),
            },
            {
                "title": "United States and Turkey resume ceasefire talks",
                "description": "",
                "url": "https://example.com/corroboration",
                "source": "Source B",
                "published_at": (now - timedelta(hours=1)).isoformat(),
            },
            {
                "title": "United States and Turkey discuss ceasefire talks",
                "description": "",
                "url": "https://example.com/old-story",
                "source": "Source C",
                "published_at": (now - timedelta(hours=15)).isoformat(),
            },
        ],
        ["Source A", "Source B", "Source C"],
        now=now,
    )
    primary = next(
        headline for headline in corroboration_context["headlines"]
        if headline["title"].endswith("conduct ceasefire talks")
    )
    assert len(corroboration_context["headlines"]) == 2
    assert primary["corroboration_count"] == 1 and primary["score"] == 11.0
    assert corroboration_context["active_country_pairs"][0]["score"] == 18.0
    assert corroboration_context["active_country_pairs"][0]["corroboration_count"] == 1
    chained_corroboration = sync_intel.build_crisis_context(
        [
            {
                "title": title,
                "description": "",
                "url": f"https://example.com/{index}",
                "source": f"Source {index}",
                "published_at": (now - timedelta(hours=age)).isoformat(),
            }
            for index, (title, age) in enumerate(
                (
                    ("United States and Turkey conduct ceasefire talks", 24),
                    ("United States and Turkey resume ceasefire talks", 13),
                    ("United States and Turkey restart ceasefire talks", 2),
                )
            )
        ],
        ["Source A", "Source B", "Source C"],
        now=now,
    )
    assert len(chained_corroboration["headlines"]) == 1
    assert chained_corroboration["headlines"][0]["corroboration_count"] == 2
    assert chained_corroboration["active_country_pairs"][0]["score"] == 5.2

    class TranslatorStub:
        def __init__(self, result=None, error=None):
            self.result = result
            self.error = error
            self.calls = []

        def translate(self, text):
            self.calls.append(text)
            if self.error:
                raise self.error
            return self.result

    original_translator = sync_intel.TRANSLATOR
    try:
        stub = TranslatorStub(result="translated")
        sync_intel.TRANSLATOR = stub
        assert sync_intel.maybe_translate_to_en("English") == "English"
        assert sync_intel.maybe_translate_to_en("") == ""
        assert stub.calls == []
        assert sync_intel.maybe_translate_to_en("x" * 401, "es") == "translated"
        assert stub.calls == ["x" * 400]

        spanish_title = "Estados Unidos y Turquía acuerdan un alto el fuego"
        stub.result = "United States and Turkey agree ceasefire talks"
        translated_context = sync_intel.build_crisis_context(
            [
                {
                    "title": spanish_title,
                    "description": "descripción que no se traduce",
                    "url": "https://example.com/spanish",
                    "source": "Test News",
                    "source_type": "news",
                    "lang": "es",
                    "published_at": recent,
                }
            ],
            ["Test News"],
            now=now,
        )
        translated_headline = translated_context["headlines"][0]
        assert translated_headline["title"] == spanish_title
        assert translated_headline["countries"] == ["TR", "US"]
        assert "ceasefire" in translated_headline["keywords"]
        assert stub.calls[-1] == spanish_title

        stub.error = RuntimeError("rate limit")
        original_text = "texto original"
        assert sync_intel.maybe_translate_to_en(original_text, "es") == original_text
    finally:
        sync_intel.TRANSLATOR = original_translator

    print("[PASS] test_sync_intel.py: feeds, traducción, fallback y frescura oficial OK")


if __name__ == "__main__":
    run_tests()
