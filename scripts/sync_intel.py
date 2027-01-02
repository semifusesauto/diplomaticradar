import email.utils
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations
import requests
from deep_translator import GoogleTranslator

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRISIS_CONTEXT_PATH = os.path.join(BASE_DIR, "data", "crisis_context.json")
TRANSLATOR = GoogleTranslator(source="auto", target="en")

USER_AGENT = "DiplomaticRadarOSINT/1.0 (+https://github.com/semifusesauto/diplomaticradar)"
REQUEST_TIMEOUT = 15
MAX_HEADLINES = 40

# Public, free, no-API-key RSS feeds covering global diplomacy & crises
RSS_FEEDS = [
    {
        "name": "BBC World",
        "url": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "source_type": "news",
    },
    {
        "name": "Al Jazeera",
        "url": "https://www.aljazeera.com/xml/rss/all.xml",
        "source_type": "news",
    },
    {
        "name": "Google News Diplomacy",
        "url": (
            "https://news.google.com/rss/search?"
            "q=(ceasefire+OR+sanctions+OR+summit+OR+negotiations+OR+conflict+OR+diplomacy)"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
        "source_type": "news",
    },
    {
        "name": "Google News Diplomatic Voices",
        "url": (
            "https://news.google.com/rss/search?"
            "q=%22Foreign+Ministry%22+OR+%22special+envoy%22+OR+talks"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
        "source_type": "diplomatic_monitoring",
    },
    {
        "name": "EU EEAS Official Statements (Google News RSS)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=site%3Aeeas.europa.eu+%28press+OR+statement+OR+diplomacy%29"
            "&hl=en-US&gl=US&ceid=US%3Aen"
        ),
        "source_type": "official_statement",
    },
    {
        "name": "US State Department Official Statements (Google News RSS)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=site%3Astate.gov%2Fpress-releases"
            "&hl=en-US&gl=US&ceid=US%3Aen"
        ),
        "source_type": "official_statement",
    },
    {
        "name": "UK Foreign, Commonwealth & Development Office",
        "url": "https://www.gov.uk/government/organisations/foreign-commonwealth-development-office.atom",
        "source_type": "official_statement",
    },
    {
        "name": "Spain Ministry Official Statements (Google News RSS)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=site%3Aexteriores.gob.es+%28comunicado+OR+%22nota+de+prensa%22+OR+negociaciones%29"
            "&hl=es&gl=ES&ceid=ES%3Aes"
        ),
        "source_type": "official_statement",
        "lang": "es",
    },
    {
        "name": "United Nations News",
        "url": "https://news.un.org/feed/subscribe/en/news/all/rss.xml",
        "source_type": "official_statement",
    },
    {
        "name": "NATO Official Statements (Google News RSS)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=site%3Anato.int+%28press+release+OR+statement+OR+talks%29"
            "&hl=en-US&gl=US&ceid=US%3Aen"
        ),
        "source_type": "official_statement",
    },
    {
        "name": "OSCE Official Statements (Google News RSS)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=site%3Aosce.org+%28press+release+OR+statement+OR+talks%29"
            "&hl=en-US&gl=US&ceid=US%3Aen"
        ),
        "source_type": "official_statement",
    },
]

# Tension / geopolitical signal keywords with relative weights
CRISIS_KEYWORDS = {
    "ceasefire": 3,
    "backchannel": 4,
    "truce": 3,
    "peace talks": 3,
    "negotiations": 2,
    "talks": 2,
    "mediation": 3,
    "mediator": 3,
    "hostage": 3,
    "war": 3,
    "invasion": 3,
    "airstrike": 3,
    "strike": 2,
    "missile": 3,
    "drone": 2,
    "sanctions": 3,
    "escalation": 3,
    "tension": 2,
    "tensions": 2,
    "crisis": 2,
    "nuclear": 3,
    "border": 2,
    "troops": 2,
    "military": 1,
    "summit": 2,
    "treaty": 2,
    "coalition": 2,
    "envoy": 3,
    "diplomat": 2,
    "diplomatic": 2,
    "ambassador": 2,
    "expel": 2,
    "tariff": 2,
    "tariffs": 2,
    "blockade": 3,
    "coup": 3,
    "conflict": 2,
}

# ISO-2 / actor entity extraction rules (case-sensitive where needed to avoid false matches)
COUNTRY_PATTERNS = {
    "US": ("United States", [r"\bUnited States\b", r"\bU\.S\.A?\.?\b", r"\bWhite House\b", r"\bWashington\b", r"\bPentagon\b", r"\bTrump\b", r"\bState Department\b", r"\bAmerican\b"]),
    "FR": ("France", [r"\bFrance\b", r"\bFrench\b", r"\bParis\b", r"\bMacron\b", r"\bElysee\b", r"\bÉlysée\b"]),
    "DE": ("Germany", [r"\bGermany\b", r"\bGerman\b", r"\bBerlin\b"]),
    "GB": ("United Kingdom", [r"\bUnited Kingdom\b", r"\bU\.K\.?\b", r"\bBritain\b", r"\bBritish\b", r"\bLondon\b", r"\bDowning Street\b"]),
    "ES": ("Spain", [r"\bSpain\b", r"\bSpanish\b", r"\bMadrid\b"]),
    "IT": ("Italy", [r"\bItaly\b", r"\bItalian\b", r"\bRome\b"]),
    "NL": ("Netherlands", [r"\bNetherlands\b", r"\bDutch\b", r"\bThe Hague\b"]),
    "BE": ("Belgium", [r"\bBelgium\b", r"\bBelgian\b", r"\bBrussels\b"]),
    "PL": ("Poland", [r"\bPoland\b", r"\bPolish\b", r"\bWarsaw\b"]),
    "SE": ("Sweden", [r"\bSweden\b", r"\bSwedish\b", r"\bStockholm\b"]),
    "HU": ("Hungary", [r"\bHungary\b", r"\bHungarian\b", r"\bBudapest\b", r"\bOrban\b", r"\bOrbán\b"]),
    "CH": ("Switzerland", [r"\bSwitzerland\b", r"\bSwiss\b", r"\bGeneva\b", r"\bZurich\b", r"\bDavos\b", r"\bBern\b"]),
    "AT": ("Austria", [r"\bAustria\b", r"\bAustrian\b", r"\bVienna\b"]),
    "TR": ("Turkey", [r"\bTurkey\b", r"\bTürkiye\b", r"\bTurkiye\b", r"\bTurkish\b", r"\bAnkara\b", r"\bErdogan\b", r"\bErdoğan\b"]),
    "IL": ("Israel", [r"\bIsrael\b", r"\bIsraeli\b", r"\bJerusalem\b", r"\bTel Aviv\b", r"\bNetanyahu\b"]),
    "PS": ("Palestine", [r"\bGaza\b", r"\bPalestine\b", r"\bPalestinian\b", r"\bWest Bank\b", r"\bHamas\b"]),
    "IR": ("Iran", [r"\bIran\b", r"\bIranian\b", r"\bTehran\b"]),
    "LB": ("Lebanon", [r"\bLebanon\b", r"\bLebanese\b", r"\bBeirut\b", r"\bHezbollah\b"]),
    "SY": ("Syria", [r"\bSyria\b", r"\bSyrian\b", r"\bDamascus\b"]),
    "YE": ("Yemen", [r"\bYemen\b", r"\bYemeni\b", r"\bHouthi\b", r"\bHouthis\b"]),
    "QA": ("Qatar", [r"\bQatar\b", r"\bQatari\b", r"\bDoha\b"]),
    "AE": ("UAE", [r"\bUAE\b", r"\bUnited Arab Emirates\b", r"\bAbu Dhabi\b", r"\bDubai\b"]),
    "SA": ("Saudi Arabia", [r"\bSaudi Arabia\b", r"\bSaudi\b", r"\bRiyadh\b"]),
    "OM": ("Oman", [r"\bOman\b", r"\bOmani\b", r"\bMuscat\b"]),
    "EG": ("Egypt", [r"\bEgypt\b", r"\bEgyptian\b", r"\bCairo\b"]),
    "JO": ("Jordan", [r"\bJordan\b", r"\bJordanian\b", r"\bAmman\b"]),
    "UA": ("Ukraine", [r"\bUkraine\b", r"\bUkrainian\b", r"\bKyiv\b", r"\bKiev\b", r"\bZelenskyy?\b"]),
    "RU": ("Russia", [r"\bRussia\b", r"\bRussian\b", r"\bMoscow\b", r"\bKremlin\b", r"\bPutin\b"]),
    "BY": ("Belarus", [r"\bBelarus\b", r"\bBelarusian\b", r"\bMinsk\b"]),
    "CN": ("China", [r"\bChina\b", r"\bChinese\b", r"\bBeijing\b", r"\bXi Jinping\b"]),
    "TW": ("Taiwan", [r"\bTaiwan\b", r"\bTaiwanese\b", r"\bTaipei\b"]),
    "KP": ("North Korea", [r"\bNorth Korea\b", r"\bNorth Korean\b", r"\bPyongyang\b"]),
    "KR": ("South Korea", [r"\bSouth Korea\b", r"\bSouth Korean\b", r"\bSeoul\b"]),
    "JP": ("Japan", [r"\bJapan\b", r"\bJapanese\b", r"\bTokyo\b"]),
    "IN": ("India", [r"\bIndia\b", r"\bIndian\b", r"\bNew Delhi\b", r"\bModi\b"]),
    "PK": ("Pakistan", [r"\bPakistan\b", r"\bPakistani\b", r"\bIslamabad\b"]),
    "AU": ("Australia", [r"\bAustralia\b", r"\bAustralian\b", r"\bCanberra\b"]),
    "CA": ("Canada", [r"\bCanada\b", r"\bCanadian\b", r"\bOttawa\b"]),
    "BR": ("Brazil", [r"\bBrazil\b", r"\bBrazilian\b", r"\bBrasilia\b", r"\bBrasília\b"]),
    "VE": ("Venezuela", [r"\bVenezuela\b", r"\bVenezuelan\b", r"\bCaracas\b"]),
    "NATO": ("NATO", [r"\bNATO\b", r"\bNorth Atlantic Treaty\b"]),
    "EU": ("European Union", [r"\bEuropean Union\b", r"\bEU\b", r"\bEuropean Council\b"]),
}

COMPILED_COUNTRY_PATTERNS = {
    code: (name, [re.compile(p) for p in patterns])
    for code, (name, patterns) in COUNTRY_PATTERNS.items()
}


def clean_text(raw):
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    no_tags = re.sub(r"<[^>]+>", " ", unescaped)
    return re.sub(r"\s+", " ", no_tags).strip()


def maybe_translate_to_en(text, lang="en"):
    if not text or lang.lower() == "en":
        return text
    try:
        return TRANSLATOR.translate(text[:400])
    except Exception as e:
        print(f"[WARN] No se pudo traducir el título al inglés: {e}")
        return text


def parse_pubdate(raw_date):
    if not raw_date:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError):
        try:
            dt = datetime.fromisoformat(raw_date.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except (AttributeError, TypeError, ValueError, OverflowError):
            return ""


def extract_countries(text):
    found = []
    for code, (_, regexes) in COMPILED_COUNTRY_PATTERNS.items():
        if any(r.search(text) for r in regexes):
            found.append(code)
    return sorted(found)


def score_keywords(text):
    lower = text.lower()
    matched = []
    score = 0
    for kw, weight in CRISIS_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw)}\b", lower):
            matched.append(kw)
            score += weight
    return matched, score


def parse_rss_xml(xml_text, source_name, source_type="news", lang="en"):
    """Parse standard RSS 2.0 or Atom XML feeds into normalized item dicts."""
    items = []
    root = ET.fromstring(xml_text)

    # RSS 2.0 <item>
    for item in root.findall(".//item"):
        title = clean_text(item.findtext("title"))
        desc = clean_text(item.findtext("description"))
        link = (item.findtext("link") or "").strip()
        pub_date = parse_pubdate(item.findtext("pubDate"))
        if title and link:
            items.append(
                {
                    "title": title,
                    "description": desc,
                    "url": link,
                    "source": source_name,
                    "source_type": source_type,
                    "lang": lang,
                    "published_at": pub_date,
                }
            )

    # Atom <entry> fallback
    if not items:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns):
            title = clean_text(entry.findtext("atom:title", namespaces=ns))
            desc = clean_text(entry.findtext("atom:summary", namespaces=ns))
            link_el = entry.find("atom:link", ns)
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            pub_raw = entry.findtext("atom:updated", namespaces=ns) or entry.findtext("atom:published", namespaces=ns)
            if title and link:
                items.append(
                    {
                        "title": title,
                        "description": desc,
                        "url": link,
                        "source": source_name,
                        "source_type": source_type,
                        "lang": lang,
                        "published_at": parse_pubdate(pub_raw),
                    }
                )

    return items


def fetch_feed(feed):
    resp = requests.get(
        feed["url"],
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    return parse_rss_xml(
        resp.text,
        feed["name"],
        feed.get("source_type", "news"),
        feed.get("lang", "en"),
    )


def parse_timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def recency_multiplier(published_at_str, now):
    published_at = parse_timestamp(published_at_str)
    if published_at is None:
        return 0.5

    hours = (now - published_at).total_seconds() / 3600
    if hours < 6:
        return 1.5
    if hours < 24:
        return 1.0
    if hours < 48:
        return 0.6
    return 0.3


def build_crisis_context(raw_items, sources_ok, now=None):
    now = now or datetime.now(timezone.utc)
    seen_titles = set()
    headlines = []
    official_statements = []
    country_counts = Counter()
    country_scores = Counter()
    country_corroboration_counts = Counter()
    country_sample = {}
    pair_counts = Counter()
    pair_scores = Counter()
    pair_corroboration_counts = Counter()
    pair_sample = {}
    semantic_stories = []

    for item in raw_items:
        analysis_title = maybe_translate_to_en(item["title"], item.get("lang", "en"))
        full_text = f"{analysis_title} {item.get('description', '')}"
        countries = extract_countries(full_text)
        if item.get("source_type") == "official_statement":
            published_at = parse_timestamp(item.get("published_at"))
            if published_at and 0 <= (now - published_at).total_seconds() <= 48 * 60 * 60:
                official_statements.append(
                    {
                        "title": item["title"],
                        "source": item["source"],
                        "source_type": "official_statement",
                        "source_url": item["url"],
                        "published_at": item["published_at"],
                        "countries": countries,
                    }
                )

        norm_title = re.sub(r"\W+", "", item["title"].lower())[:80]
        if not norm_title:
            continue
        exact_duplicate = norm_title in seen_titles
        seen_titles.add(norm_title)

        keywords, kw_score = score_keywords(full_text)

        # Keep only geopolitically relevant items (at least 1 country + crisis keyword, or 2+ countries)
        if not countries or (kw_score == 0 and len(countries) < 2):
            continue

        published_at = parse_timestamp(item.get("published_at"))
        country_groups = (
            set(combinations(countries, 2))
            if len(countries) >= 2
            else {(countries[0],)}
        )
        corroborated_story = None
        corroborated_groups = set()
        if published_at and len(keywords) >= 2:
            keyword_set = set(keywords)
            for story in semantic_stories:
                story_published_at = story["published_at"]
                if (
                    story_published_at is None
                    or abs((published_at - story_published_at).total_seconds()) > 12 * 60 * 60
                    or len(keyword_set.intersection(story["keywords"])) < 2
                ):
                    continue
                shared_groups = country_groups.intersection(story["country_groups"])
                if shared_groups:
                    corroborated_story = story
                    corroborated_groups = shared_groups
                    break

        if corroborated_story:
            primary = corroborated_story["entry"]
            primary["corroboration_count"] += 1
            primary["score"] = round(primary["score"] + 0.5, 2)
            corroborated_countries = set()
            for group in corroborated_groups:
                corroborated_countries.update(group)
                if len(group) == 2:
                    pair_counts[group] += 1
                    pair_scores[group] += 0.5
                    pair_corroboration_counts[group] += 1
                    if group not in pair_sample or primary["score"] > pair_sample[group]["score"]:
                        pair_sample[group] = primary
            for cc in corroborated_countries:
                country_counts[cc] += 1
                country_scores[cc] += 0.5
                country_corroboration_counts[cc] += 1
                if cc not in country_sample or primary["score"] > country_sample[cc]["score"]:
                    country_sample[cc] = primary
            semantic_stories.append(
                {
                    "entry": primary,
                    "published_at": published_at,
                    "country_groups": country_groups,
                    "keywords": keyword_set,
                }
            )
            continue

        if exact_duplicate:
            continue

        base_score = kw_score + (2 if len(countries) >= 2 else 0)
        total_score = round(
            base_score * recency_multiplier(item.get("published_at"), now),
            2,
        )
        entry = {
            "title": item["title"],
            "source": item["source"],
            "url": item["url"],
            "published_at": item["published_at"],
            "source_type": item.get("source_type", "news"),
            "countries": countries,
            "keywords": keywords,
            "score": total_score,
            "corroboration_count": 0,
        }
        headlines.append(entry)
        semantic_stories.append(
            {
                "entry": entry,
                "published_at": published_at,
                "country_groups": country_groups,
                "keywords": set(keywords),
            }
        )

        for cc in countries:
            country_counts[cc] += 1
            country_scores[cc] += total_score
            if cc not in country_sample or total_score > country_sample[cc]["score"]:
                country_sample[cc] = entry

        for c1, c2 in combinations(countries, 2):
            pair = (c1, c2)
            pair_counts[pair] += 1
            pair_scores[pair] += total_score
            if pair not in pair_sample or total_score > pair_sample[pair]["score"]:
                pair_sample[pair] = entry

    headlines.sort(key=lambda x: (x["score"], x["published_at"]), reverse=True)
    headlines = headlines[:MAX_HEADLINES]

    hotspots = []
    for cc, score in country_scores.most_common(20):
        sample = country_sample[cc]
        hotspots.append(
            {
                "country_code": cc,
                "country": COUNTRY_PATTERNS[cc][0],
                "mentions": country_counts[cc],
                "score": score,
                "corroboration_count": country_corroboration_counts[cc],
                "sample_title": sample["title"],
                "sample_url": sample["url"],
            }
        )

    active_country_pairs = []
    for pair, score in pair_scores.most_common(25):
        sample = pair_sample[pair]
        active_country_pairs.append(
            {
                "pair": list(pair),
                "mentions": pair_counts[pair],
                "score": score,
                "corroboration_count": pair_corroboration_counts[pair],
                "title": sample["title"],
                "source_url": sample["url"],
                "published_at": sample["published_at"],
            }
        )

    return {
        "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sources": sources_ok,
        "official_statements": official_statements[:100],
        "hotspots": hotspots,
        "active_country_pairs": active_country_pairs,
        "headlines": headlines,
    }


def write_context(context):
    os.makedirs(os.path.dirname(CRISIS_CONTEXT_PATH), exist_ok=True)
    with open(CRISIS_CONTEXT_PATH, "w", encoding="utf-8") as f:
        json.dump(context, f, indent=2, ensure_ascii=False)
        f.write("\n")


def main():
    raw_items = []
    sources_ok = []

    for feed in RSS_FEEDS:
        try:
            items = fetch_feed(feed)
            print(f"[OK] {feed['name']}: {len(items)} items recibidos")
            raw_items.extend(items)
            sources_ok.append(feed["name"])
        except Exception as e:
            print(f"[WARN] No se pudo consultar {feed['name']}: {e}")

    if not raw_items:
        # Fail gracefully: keep previous file if it exists, otherwise write empty valid structure
        if os.path.exists(CRISIS_CONTEXT_PATH):
            print("[WARN] Ninguna fuente respondió. Se conserva data/crisis_context.json previo.")
            return
        fallback = {
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "sources": [],
            "official_statements": [],
            "hotspots": [],
            "active_country_pairs": [],
            "headlines": [],
        }
        write_context(fallback)
        print("[WARN] Ninguna fuente respondió. Se creó data/crisis_context.json vacío.")
        return

    context = build_crisis_context(raw_items, sources_ok)
    write_context(context)
    print(
        f"OK -> Guardado {CRISIS_CONTEXT_PATH} "
        f"({len(context['hotspots'])} hotspots, "
        f"{len(context['active_country_pairs'])} pares activos, "
        f"{len(context['headlines'])} titulares)"
    )


if __name__ == "__main__":
    main()
