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
