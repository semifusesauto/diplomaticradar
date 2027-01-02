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

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRISIS_CONTEXT_PATH = os.path.join(BASE_DIR, "data", "crisis_context.json")

USER_AGENT = "DiplomaticRadarOSINT/1.0 (+https://github.com/semifusesauto/diplomaticradar)"
REQUEST_TIMEOUT = 15
MAX_HEADLINES = 40

# Public, free, no-API-key RSS feeds covering global diplomacy & crises
RSS_FEEDS = [
    {
        "name": "BBC World",
        "url": "https://feeds.bbci.co.uk/news/world/rss.xml",
    },
    {
        "name": "Al Jazeera",
        "url": "https://www.aljazeera.com/xml/rss/all.xml",
    },
    {
        "name": "Google News Diplomacy",
        "url": (
            "https://news.google.com/rss/search?"
            "q=(ceasefire+OR+sanctions+OR+summit+OR+negotiations+OR+conflict+OR+diplomacy)"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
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


def parse_pubdate(raw_date):
    if not raw_date:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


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


def parse_rss_xml(xml_text, source_name):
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
    return parse_rss_xml(resp.text, feed["name"])


def build_crisis_context(raw_items, sources_ok):
    seen_titles = set()
    headlines = []
    country_counts = Counter()
    country_scores = Counter()
    country_sample = {}
    pair_counts = Counter()
    pair_scores = Counter()
    pair_sample = {}

    for item in raw_items:
        norm_title = re.sub(r"\W+", "", item["title"].lower())[:80]
        if not norm_title or norm_title in seen_titles:
            continue
        seen_titles.add(norm_title)

        full_text = f"{item['title']} {item.get('description', '')}"
        countries = extract_countries(full_text)
        keywords, kw_score = score_keywords(full_text)

        # Keep only geopolitically relevant items (at least 1 country + crisis keyword, or 2+ countries)
        if not countries or (kw_score == 0 and len(countries) < 2):
            continue

        total_score = kw_score + (2 if len(countries) >= 2 else 0)
        entry = {
            "title": item["title"],
            "source": item["source"],
            "url": item["url"],
            "published_at": item["published_at"],
            "countries": countries,
            "keywords": keywords,
            "score": total_score,
        }
        headlines.append(entry)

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
                "title": sample["title"],
                "source_url": sample["url"],
                "published_at": sample["published_at"],
            }
        )

    return {
        "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sources": sources_ok,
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
