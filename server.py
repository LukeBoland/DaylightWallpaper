#!/usr/bin/env python3
import hashlib
import json
import math
import os
import re
import socket
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.error import URLError
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit


ROOT = Path(__file__).resolve().parent
SETTINGS_FILE = ROOT / "daylight-settings.json"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "daylight-wallpaper"
SERVER_CONFIG_FILE = CONFIG_DIR / "server.json"
NEWS_FEED_CACHE_FILE = CONFIG_DIR / "news-feeds.json"
HOST = "127.0.0.1"


def validate_port(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1024 <= value <= 65535:
        raise ValueError("Port must be a whole number between 1024 and 65535.")


def read_server_port():
    if not SERVER_CONFIG_FILE.exists():
        return 8080
    try:
        config = json.loads(SERVER_CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not read server configuration: {error}") from error
    if not isinstance(config, dict):
        raise RuntimeError("Server configuration must be a JSON object.")
    try:
        validate_port(config.get("port"))
    except ValueError as error:
        raise RuntimeError(f"Invalid server configuration: {error}") from error
    return config["port"]


PORT = read_server_port()
IMAGE_SOURCES = ("wikimedia", "nasa", "bing", "flickr", "xkcd", "picsum")
NSFW_METADATA_PATTERN = re.compile(
    r"\b(?:nsfw|not safe for work|porn(?:ography)?|xxx|hentai|erotic|erotica|"
    r"sexually explicit|sexual content|adult content|nude|nudity|naked|topless|"
    r"lingerie|fetish|genitals?|nipples?|onlyfans|playboy)\b",
    re.IGNORECASE,
)
NEWS_LANGUAGES = {
    "English", "Spanish", "French", "German", "Italian", "Portuguese",
    "Japanese", "Chinese", "Arabic", "Russian", "Hindi", "Dutch",
}
NEWS_TOPICS = {
    "world", "technology", "australia", "business", "science", "sports",
    "entertainment", "health", "gaming", "humble_bundle", "free_games",
}
SETTINGS_VERSION = 1
NEWS_TOPIC_LABELS = {
    "world": "World News",
    "technology": "Technology News",
    "australia": "Australian News",
    "business": "Business News",
    "science": "Science News",
    "sports": "Sports News",
    "entertainment": "Entertainment News",
    "health": "Health News",
    "gaming": "Gaming News",
    "humble_bundle": "New Humble Bundles",
    "free_games": "Free PC Games",
}
NEWS_TOPIC_QUERIES = {
    "world": "world news",
    "technology": "technology news",
    "australia": "Australian news",
    "business": "business news",
    "science": "science news",
    "sports": "sports news",
    "entertainment": "entertainment news",
    "health": "health news",
    "gaming": "video game news",
    "humble_bundle": '"Humble Bundle" new bundle',
    "free_games": "free PC games giveaways",
}
NEWS_LOCALES = {
    "English": ("en-US", "US", "US:en"),
    "Spanish": ("es-ES", "ES", "ES:es"),
    "French": ("fr-FR", "FR", "FR:fr"),
    "German": ("de-DE", "DE", "DE:de"),
    "Italian": ("it-IT", "IT", "IT:it"),
    "Portuguese": ("pt-BR", "BR", "BR:pt-419"),
    "Japanese": ("ja-JP", "JP", "JP:ja"),
    "Chinese": ("zh-CN", "CN", "CN:zh-Hans"),
    "Arabic": ("ar", "AE", "AE:ar"),
    "Russian": ("ru-RU", "RU", "RU:ru"),
    "Hindi": ("hi-IN", "IN", "IN:hi"),
    "Dutch": ("nl-NL", "NL", "NL:nl"),
}
IMAGE_FEEDS = {
    "nasa": "https://api.nasa.gov/planetary/apod?api_key=DEMO_KEY",
    "flickr": "https://www.flickr.com/services/feeds/photos_public.gne?format=json&nojsoncallback=1&tags=landscape%2Cnature&tagmode=any&safe_search=1",
    "xkcd": "https://xkcd.com/info.0.json",
}
DEFAULT_SETTINGS = {
    "settingsVersion": SETTINGS_VERSION,
    "imageSources": ["wikimedia"],
    "newsLanguages": ["English"],
    "newsTopics": ["world"],
    "weather": {
        "enabled": False,
        "latitude": None,
        "longitude": None,
        "label": "",
    },
    "refreshId": 0,
}
settings_lock = Lock()
news_feed_cache_lock = Lock()
news_feed_refresh_lock = Lock()
news_feed_refresh_event = Event()
news_feed_cache = {"updated": None, "sources": {}}
news_feed_cache_loaded = False
NEWS_FEED_REFRESH_INTERVAL_SECONDS = 900
EXCLUDED_HEADLINE_PREFIXES = ("who gets to tell the world's news",)
HUMBLE_BUNDLES_URL = "https://www.humblebundle.com/bundles"
GAMERPOWER_GIVEAWAYS_URL = "https://www.gamerpower.com/api/giveaways?platform=pc"
REDDIT_FREE_GAMES_FEED_URL = "https://www.reddit.com/r/FreeGameFindings/new/.rss?limit=50"
REDDIT_PC_GAME_PATTERN = re.compile(
    r"\b(?:pc|steam|epic games(?: store)?|gog|itch\.io|windows|linux|prime gaming|"
    r"amazon games|ubisoft connect|ea app)\b",
    re.IGNORECASE,
)
REDDIT_EXCLUDED_GAME_PATTERN = re.compile(
    r"\b(?:nsfw|adult|dlc|soundtrack|in[- ]game item|cosmetic|skin only)\b",
    re.IGNORECASE,
)


class HumbleBundlesParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active_href = None
        self.active_text = []
        self.ignored_element_depth = 0
        self.entries = []

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script"}:
            self.ignored_element_depth += 1
        if tag == "a" and self.ignored_element_depth == 0:
            href = dict(attrs).get("href")
            path = urlsplit(urljoin(HUMBLE_BUNDLES_URL, href or "")).path
            if re.fullmatch(r"/games/[a-z0-9-]+/?", path):
                self.active_href = path
                self.active_text = []

    def handle_data(self, data):
        if self.active_href and self.ignored_element_depth == 0:
            self.active_text.append(data)

    def handle_endtag(self, tag):
        if tag in {"style", "script"} and self.ignored_element_depth:
            self.ignored_element_depth -= 1
        if tag == "a" and self.active_href:
            title = " ".join(" ".join(self.active_text).split())
            if title and not re.match(r"^(?:pay what you want|get\b|\d{2}:\d{2}:)", title, re.IGNORECASE):
                self.entries.append((self.active_href, title))
            self.active_href = None


def fetch_humble_bundles():
    request = Request(HUMBLE_BUNDLES_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; DaylightWallpaper/1.0)"})
    with urlopen(request, timeout=12) as response:
        parser = HumbleBundlesParser()
        parser.feed(response.read().decode("utf-8", errors="replace"))
    articles = []
    seen = set()
    for path, title in parser.entries:
        if path in seen:
            continue
        seen.add(path)
        if len(title) > 180 or " items • " in title.casefold():
            continue
        articles.append({
            "title": f"New Humble Bundle: {title}",
            "url": urljoin(HUMBLE_BUNDLES_URL, path),
            "language": "English",
            "topic": "humble_bundle",
        })
        if len(articles) == 8:
            break
    return articles


def fetch_gamerpower_free_games():
    request = Request(GAMERPOWER_GIVEAWAYS_URL, headers={"User-Agent": "DaylightWallpaper/1.0"})
    with urlopen(request, timeout=12) as response:
        giveaways = json.load(response)
    if not isinstance(giveaways, list):
        raise ValueError("The free-games feed returned an invalid response.")
    articles = []
    for giveaway in giveaways:
        if not isinstance(giveaway, dict):
            continue
        title = giveaway.get("title")
        platforms = giveaway.get("platforms", "")
        status = giveaway.get("status")
        giveaway_type = giveaway.get("type", "")
        link = giveaway.get("gamerpower_url")
        if (
            not isinstance(status, str)
            or status.casefold() != "active"
            or not isinstance(platforms, str)
            or "pc" not in platforms.casefold()
            or not isinstance(giveaway_type, str)
            or giveaway_type.casefold() == "dlc"
            or not isinstance(title, str)
            or not isinstance(link, str)
            or urlsplit(link).scheme != "https"
            or urlsplit(link).hostname not in {"gamerpower.com", "www.gamerpower.com"}
        ):
            continue
        end_date = giveaway.get("end_date")
        ending = f" — ends {end_date}" if isinstance(end_date, str) and end_date != "N/A" else ""
        articles.append({
            "title": f"Free PC game: {title}{ending}",
            "url": link,
            "language": "English",
            "topic": "free_games",
        })
        if len(articles) == 8:
            break
    return articles


def fetch_reddit_free_games():
    request = Request(
        REDDIT_FREE_GAMES_FEED_URL,
        headers={"User-Agent": "DaylightWallpaper/1.0 (free PC game feed)"},
    )
    with urlopen(request, timeout=12) as response:
        root = ET.fromstring(response.read())

    articles = []
    seen = set()
    entries = root.findall("./{*}entry") or root.findall("./channel/item")
    for entry in entries:
        title = entry.findtext("{*}title") or entry.findtext("title")
        link_element = entry.find("{*}link")
        link = (
            (link_element.get("href") or link_element.text) if link_element is not None
            else entry.findtext("link")
        )
        if (
            not isinstance(title, str)
            or not isinstance(link, str)
            or not _is_http_url(link)
        ):
            continue
        hostname = (urlsplit(link).hostname or "").casefold()
        if hostname not in {"reddit.com", "www.reddit.com", "old.reddit.com", "redd.it"}:
            continue
        if (
            link in seen
            or not REDDIT_PC_GAME_PATTERN.search(title)
            or REDDIT_EXCLUDED_GAME_PATTERN.search(title)
        ):
            continue
        seen.add(link)
        published = entry.findtext("{*}published") or entry.findtext("{*}updated") or ""
        articles.append({
            "title": f"Free PC game (Reddit): {title}",
            "url": link,
            "language": "English",
            "topic": "free_games",
            "published": published,
        })
        if len(articles) == 8:
            break
    return articles


def fetch_free_games():
    articles = []
    failures = []
    for source_name, source in (
        ("GamerPower", fetch_gamerpower_free_games),
        ("Reddit", fetch_reddit_free_games),
    ):
        try:
            articles.extend(source())
        except (OSError, URLError, ET.ParseError, ValueError, TypeError) as error:
            failures.append(f"{source_name}: {error}")
            print(f"Could not fetch free PC games from {failures[-1]}", flush=True)
    if not articles and failures:
        raise URLError("; ".join(failures))
    unique_articles = []
    seen = set()
    for article in articles:
        key = article.get("url")
        if key and key not in seen:
            seen.add(key)
            unique_articles.append(article)
    return unique_articles


def fetch_news(language, topic):
    if language == "English" and topic == "humble_bundle":
        return fetch_humble_bundles()
    if language == "English" and topic == "free_games":
        return fetch_free_games()
    language_tag, region, edition = NEWS_LOCALES[language]
    if topic == "australia":
        region = "AU"
        edition = f"AU:{edition.split(':', 1)[1]}"
    query = urlencode({"hl": language_tag, "gl": region, "ceid": edition, "q": NEWS_TOPIC_QUERIES[topic]})
    request = Request(
        f"https://news.google.com/rss/search?{query}",
        headers={"User-Agent": "Mozilla/5.0 (compatible; DaylightWallpaper/1.0)"},
    )
    with urlopen(request, timeout=12) as response:
        root = ET.fromstring(response.read())
    articles = []
    for item in root.findall("./channel/item"):
        title = item.findtext("title")
        link = item.findtext("link")
        normalized_title = title.casefold().replace("’", "'") if title else ""
        if (
            title
            and link
            and not any(normalized_title.startswith(prefix) for prefix in EXCLUDED_HEADLINE_PREFIXES)
            and len(articles) < 8
        ):
            articles.append({
                "title": title,
                "url": link,
                "language": language,
                "topic": topic,
                "published": item.findtext("pubDate", ""),
            })
    return articles


def _xml_safe_text(value):
    text = str(value or "")
    return "".join(
        character for character in text
        if character in "\t\n\r"
        or 0x20 <= ord(character) <= 0xD7FF
        or 0xE000 <= ord(character) <= 0xFFFD
        or 0x10000 <= ord(character) <= 0x10FFFF
    )


def _parse_news_date(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_http_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _load_news_feed_cache():
    global news_feed_cache, news_feed_cache_loaded
    with news_feed_cache_lock:
        if news_feed_cache_loaded:
            return
        news_feed_cache_loaded = True
        try:
            cache = json.loads(NEWS_FEED_CACHE_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as error:
            print(f"Could not read cached news feeds: {error}", flush=True)
            return
        if not isinstance(cache, dict) or not isinstance(cache.get("sources"), dict):
            print("Ignoring invalid cached news feeds.", flush=True)
            return
        sources = {}
        for topic, language_feeds in cache["sources"].items():
            if topic not in NEWS_TOPICS or not isinstance(language_feeds, dict):
                continue
            for language, articles in language_feeds.items():
                if language not in NEWS_LANGUAGES or not isinstance(articles, list):
                    continue
                valid_articles = []
                for article in articles[:50]:
                    if (
                        isinstance(article, dict)
                        and isinstance(article.get("title"), str)
                        and isinstance(article.get("url"), str)
                    ):
                        valid_articles.append({
                            "title": article["title"],
                            "url": article["url"],
                            "language": language,
                            "topic": topic,
                            "published": article.get("published", ""),
                        })
                sources.setdefault(topic, {})[language] = valid_articles
        updated = cache.get("updated") if isinstance(cache.get("updated"), str) else None
        news_feed_cache = {"updated": updated, "sources": sources}


def _save_news_feed_cache(cache):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=CONFIG_DIR, delete=False) as temporary:
            json.dump(cache, temporary, ensure_ascii=False)
            temporary.write("\n")
            temporary_path = temporary.name
        os.replace(temporary_path, NEWS_FEED_CACHE_FILE)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def refresh_news_feed_cache():
    if not news_feed_refresh_lock.acquire(blocking=False):
        return
    try:
        with settings_lock:
            settings = read_settings()
        languages = settings["newsLanguages"]
        topics = settings["newsTopics"]
        requests = [(language, topic) for topic in topics for language in languages]
        results = {}
        with ThreadPoolExecutor(max_workers=min(16, len(requests))) as executor:
            futures = {
                (language, topic): executor.submit(fetch_news, language, topic)
                for language, topic in requests
            }
            for language, topic in requests:
                try:
                    articles = futures[(language, topic)].result()
                except (OSError, URLError, ET.ParseError, ValueError, TypeError, KeyError) as error:
                    print(f"Could not refresh {NEWS_TOPIC_LABELS[topic]} ({language}): {error}", flush=True)
                    continue
                results.setdefault(topic, {})[language] = articles

        if not results:
            return
        _load_news_feed_cache()
        with news_feed_cache_lock:
            sources = news_feed_cache["sources"]
            for topic, language_feeds in results.items():
                topic_sources = sources.setdefault(topic, {})
                topic_sources.update(language_feeds)
            news_feed_cache["updated"] = datetime.now(timezone.utc).isoformat()
            snapshot = {
                "updated": news_feed_cache["updated"],
                "sources": sources,
            }
            try:
                _save_news_feed_cache(snapshot)
            except OSError as error:
                print(f"Could not save refreshed news feeds: {error}", flush=True)
    finally:
        news_feed_refresh_lock.release()


def _news_articles_for(topics, languages):
    _load_news_feed_cache()
    with news_feed_cache_lock:
        sources = news_feed_cache["sources"]
        updated = news_feed_cache["updated"]
        articles = []
        for topic in topics:
            language_feeds = [
                sources.get(topic, {}).get(language, [])
                for language in languages
            ]
            for index in range(max((len(feed) for feed in language_feeds), default=0)):
                for language_feed in language_feeds:
                    if index < len(language_feed):
                        articles.append(language_feed[index])
        return articles, updated


def _make_news_feed_document(feed_type, title, path, articles, updated):
    current_time = _parse_news_date(updated) or datetime.now(timezone.utc)
    base_url = f"http://{HOST}:{PORT}"
    feed_url = f"{base_url}{path}"
    if feed_type == "rss":
        root = ET.Element("rss", {"version": "2.0"})
        channel = ET.SubElement(root, "channel")
        ET.SubElement(channel, "title").text = _xml_safe_text(title)
        ET.SubElement(channel, "link").text = base_url + "/"
        ET.SubElement(channel, "description").text = _xml_safe_text(f"Selected Daylight feed: {title}")
        ET.SubElement(channel, "lastBuildDate").text = format_datetime(current_time)
        for article in articles:
            link = article.get("url", "")
            if not _is_http_url(link):
                continue
            item = ET.SubElement(channel, "item")
            ET.SubElement(item, "title").text = _xml_safe_text(article.get("title", ""))
            ET.SubElement(item, "link").text = _xml_safe_text(link)
            digest = hashlib.sha256(link.encode("utf-8")).hexdigest()
            ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = f"urn:sha256:{digest}"
            published = _parse_news_date(article.get("published"))
            if published:
                ET.SubElement(item, "pubDate").text = format_datetime(published)
            if article.get("topic") in NEWS_TOPIC_LABELS:
                ET.SubElement(item, "category").text = NEWS_TOPIC_LABELS[article["topic"]]
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    atom_ns = "http://www.w3.org/2005/Atom"
    ET.register_namespace("", atom_ns)
    root = ET.Element(f"{{{atom_ns}}}feed")
    ET.SubElement(root, f"{{{atom_ns}}}id").text = feed_url
    ET.SubElement(root, f"{{{atom_ns}}}title").text = _xml_safe_text(title)
    ET.SubElement(root, f"{{{atom_ns}}}updated").text = current_time.isoformat().replace("+00:00", "Z")
    ET.SubElement(root, f"{{{atom_ns}}}link", {"href": feed_url, "rel": "self"})
    ET.SubElement(root, f"{{{atom_ns}}}link", {"href": base_url + "/"})
    for article in articles:
        link = article.get("url", "")
        if not _is_http_url(link):
            continue
        entry = ET.SubElement(root, f"{{{atom_ns}}}entry")
        digest = hashlib.sha256(link.encode("utf-8")).hexdigest()
        ET.SubElement(entry, f"{{{atom_ns}}}id").text = f"urn:sha256:{digest}"
        ET.SubElement(entry, f"{{{atom_ns}}}title").text = _xml_safe_text(article.get("title", ""))
        ET.SubElement(entry, f"{{{atom_ns}}}link", {"href": _xml_safe_text(link)})
        published = _parse_news_date(article.get("published")) or current_time
        ET.SubElement(entry, f"{{{atom_ns}}}updated").text = published.isoformat().replace("+00:00", "Z")
        topic = article.get("topic")
        if topic in NEWS_TOPIC_LABELS:
            ET.SubElement(entry, f"{{{atom_ns}}}category", {"term": topic, "label": NEWS_TOPIC_LABELS[topic]})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def news_feed_refresh_loop():
    while True:
        refresh_news_feed_cache()
        news_feed_refresh_event.wait(NEWS_FEED_REFRESH_INTERVAL_SECONDS)
        news_feed_refresh_event.clear()


def fetch_nasa_archive_image(rotation=0):
    search_url = "https://images-api.nasa.gov/search?" + urlencode({
        "q": "nebula astronomy",
        "media_type": "image",
        "page_size": "100",
    })
    request = Request(search_url, headers={"User-Agent": "DaylightWallpaper/1.0"})
    with urlopen(request, timeout=12) as response:
        items = json.load(response)["collection"]["items"]
    if not items:
        raise ValueError("NASA's image archive did not return any pictures.")
    start = (date.today().toordinal() - rotation) % len(items)
    for offset in range(len(items)):
        item = items[(start + offset) % len(items)]
        metadata = item.get("data", [{}])[0]
        images = [link for link in item.get("links", []) if link.get("render") == "image" and link.get("href")]
        if not metadata.get("title") or not images:
            continue
        if has_nsfw_metadata(metadata.get("title"), metadata.get("description")):
            continue
        image = max(images, key=lambda link: link.get("width") or 0)
        return {
            "media_type": "image",
            "title": metadata["title"],
            "explanation": metadata.get("description", ""),
            "copyright": metadata.get("secondary_creator", "NASA Image and Video Library"),
            "url": image["href"],
            "hdurl": image["href"],
        }
    raise ValueError("NASA's image archive had no items that passed the content filter.")


def has_nsfw_metadata(*values):
    return any(NSFW_METADATA_PATTERN.search(value) for value in values if isinstance(value, str))


def wttr_weather_code(code):
    if code == 113:
        return 0
    if code == 116:
        return 2
    if code in {119, 122}:
        return 3
    if code in {143, 248, 260}:
        return 45
    if code in {176, 263, 266}:
        return 51
    if code in {281, 284}:
        return 57
    if code in {293, 296}:
        return 61
    if code in {299, 302}:
        return 63
    if code in {305, 308}:
        return 65
    if code in {311, 317, 320}:
        return 66
    if code == 314:
        return 67
    if code in {179, 323, 326, 368}:
        return 71
    if code in {227, 329, 332, 362, 371, 392}:
        return 73
    if code in {230, 335, 338, 365, 395}:
        return 75
    if code in {350, 374, 377}:
        return 77
    if code == 353:
        return 80
    if code == 356:
        return 81
    if code == 359:
        return 82
    if code in {200, 386}:
        return 95
    if code == 389:
        return 96
    if code in {392, 395}:
        return 99
    return -1


def read_settings():
    if not SETTINGS_FILE.exists():
        return json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        value = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return migrate_settings(value)
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as error:
        print(f"Could not load Daylight settings; using defaults: {error}", flush=True)
        return json.loads(json.dumps(DEFAULT_SETTINGS))


def migrate_settings(value):
    if not isinstance(value, dict):
        raise ValueError("Settings must be a JSON object.")
    value = dict(value)
    version = value.get("settingsVersion", 0)
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise ValueError("Settings version is invalid.")
    if version > SETTINGS_VERSION:
        raise ValueError(
            f"Settings version {version} is newer than supported version {SETTINGS_VERSION}."
        )
    if version == 0:
        if "imageSources" not in value and "imageSource" in value:
            old_source = value.pop("imageSource")
            value["imageSources"] = list(IMAGE_SOURCES) if old_source == "rotate" else [old_source]
        value.setdefault("newsTopics", ["world"])
    if version < SETTINGS_VERSION:
        value["settingsVersion"] = SETTINGS_VERSION
    validate_settings(value)
    return value


def validate_coordinate(value, minimum, maximum, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")


def validate_settings(value):
    if not isinstance(value, dict):
        raise ValueError("Settings must be a JSON object.")
    version = value.get("settingsVersion")
    if isinstance(version, bool) or not isinstance(version, int) or version != SETTINGS_VERSION:
        raise ValueError(f"Settings must use version {SETTINGS_VERSION}.")
    image_sources = value.get("imageSources")
    if (
        not isinstance(image_sources, list)
        or not image_sources
        or any(not isinstance(source, str) or source not in IMAGE_SOURCES for source in image_sources)
    ):
        raise ValueError("Choose at least one supported image source.")
    if len(set(image_sources)) != len(image_sources):
        raise ValueError("Image sources must not contain duplicates.")
    languages = value.get("newsLanguages")
    if not isinstance(languages, list) or not languages:
        raise ValueError("Select at least one news language.")
    if any(not isinstance(language, str) or language not in NEWS_LANGUAGES for language in languages):
        raise ValueError("One or more news languages are not supported.")
    if len(set(languages)) != len(languages):
        raise ValueError("News languages must not contain duplicates.")
    topics = value.get("newsTopics")
    if (
        not isinstance(topics, list)
        or not topics
        or any(not isinstance(topic, str) or topic not in NEWS_TOPICS for topic in topics)
    ):
        raise ValueError("Select at least one supported news topic.")
    if len(set(topics)) != len(topics):
        raise ValueError("News topics must not contain duplicates.")
    weather = value.get("weather")
    if not isinstance(weather, dict) or not isinstance(weather.get("enabled"), bool):
        raise ValueError("Weather settings are invalid.")
    latitude = weather.get("latitude")
    longitude = weather.get("longitude")
    if weather["enabled"] or latitude is not None or longitude is not None:
        validate_coordinate(latitude, -90, 90, "Latitude")
        validate_coordinate(longitude, -180, 180, "Longitude")
    label = weather.get("label", "")
    if not isinstance(label, str) or len(label) > 80:
        raise ValueError("Location name must be 80 characters or fewer.")
    refresh_id = value.get("refreshId", 0)
    if isinstance(refresh_id, bool) or not isinstance(refresh_id, int) or refresh_id < 0:
        raise ValueError("Refresh ID is invalid.")


class WallpaperHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _json(self, status, value):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _request_is_local(self):
        host = self.headers.get("Host", "").lower()
        if host not in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/daylight-settings.json":
            self.send_error(404)
            return
        if path == "/api/settings":
            if not self._request_is_local():
                self._json(403, {"error": "Settings are available only from this computer."})
                return
            with settings_lock:
                settings = read_settings()
                settings["port"] = PORT
                self._json(200, settings)
            return
        if path == "/api/server-config":
            if not self._request_is_local():
                self._json(403, {"error": "Server settings are available only from this computer."})
                return
            self._json(200, {"port": PORT})
            return
        if path == "/api/bing":
            if not self._request_is_local():
                self._json(403, {"error": "Image feeds are available only from this computer."})
                return
            try:
                rotation = int(parse_qs(urlsplit(self.path).query).get("rotation", ["0"])[0]) % 8
            except ValueError:
                self._json(400, {"error": "Image rotation is invalid."})
                return
            request = Request(
                f"https://www.bing.com/HPImageArchive.aspx?format=js&idx={rotation}&n=8&mkt=en-US",
                headers={"User-Agent": "DaylightWallpaper/1.0"},
            )
            try:
                with urlopen(request, timeout=10) as response:
                    data = json.load(response)
                data["images"] = [
                    item for item in data.get("images", [])
                    if not has_nsfw_metadata(item.get("title"), item.get("copyright"))
                ][:1]
                if not data["images"]:
                    self._json(502, {"error": "Bing returned no images that passed the content filter."})
                    return
                self._json(200, data)
            except (OSError, URLError, ValueError) as error:
                self._json(502, {"error": f"Bing's image feed is unavailable: {error}"})
            return
        if path == "/api/news":
            if not self._request_is_local():
                self._json(403, {"error": "News feeds are available only from this computer."})
                return
            requested_languages = parse_qs(urlsplit(self.path).query).get("languages", ["English"])[0].split(",")
            requested_languages = list(dict.fromkeys(requested_languages))
            requested_topics = parse_qs(urlsplit(self.path).query).get("topics", ["world"])[0].split(",")
            requested_topics = list(dict.fromkeys(requested_topics))
            if not requested_languages or len(requested_languages) > len(NEWS_LANGUAGES) or any(
                language not in NEWS_LANGUAGES for language in requested_languages
            ):
                self._json(400, {"error": "Choose supported news languages."})
                return
            if not requested_topics or any(topic not in NEWS_TOPICS for topic in requested_topics):
                self._json(400, {"error": "Choose supported news topics."})
                return
            topic_feeds = {topic: [] for topic in requested_topics}
            failures = []
            feed_requests = [
                (language, topic)
                for topic in requested_topics
                for language in requested_languages
            ]
            with ThreadPoolExecutor(max_workers=min(16, len(feed_requests))) as executor:
                results = {
                    (language, topic): executor.submit(fetch_news, language, topic)
                    for language, topic in feed_requests
                }
                for language, topic in feed_requests:
                    try:
                        articles = results[(language, topic)].result()
                    except (OSError, URLError, ET.ParseError, ValueError):
                        failures.append({"language": language, "topic": topic})
                        continue
                    if articles:
                        topic_feeds[topic].append(articles)
                    else:
                        failures.append({"language": language, "topic": topic})
            feeds = []
            for topic in requested_topics:
                combined = []
                for index in range(8):
                    for language_feed in topic_feeds[topic]:
                        if index < len(language_feed):
                            combined.append(language_feed[index])
                if combined:
                    feeds.append({"topic": topic, "articles": combined})
            if not feeds:
                self._json(502, {"error": "No headlines are available from the selected language feeds."})
                return
            self._json(200, {
                "feeds": feeds,
                "articles": [article for feed in feeds for article in feed["articles"]],
                "unavailableFeeds": failures,
            })
            return
        if path.startswith("/feeds/"):
            if not self._request_is_local():
                self._json(403, {"error": "News feeds are available only from this computer."})
                return
            with settings_lock:
                settings = read_settings()
            match = re.fullmatch(r"/feeds/(rss|atom)\.xml", path)
            if match:
                feed_type = match.group(1)
                topics = settings["newsTopics"]
                title = "Daylight — Selected News"
            else:
                match = re.fullmatch(r"/feeds/([a-z_]+)\.(rss|atom)", path)
                if not match:
                    self.send_error(404)
                    return
                topic, feed_type = match.groups()
                topics = settings["newsTopics"]
                if topic not in NEWS_TOPICS or topic not in topics:
                    self.send_error(404)
                    return
                topics = [topic]
                title = f"Daylight — {NEWS_TOPIC_LABELS[topic]}"

            articles, updated = _news_articles_for(topics, settings["newsLanguages"])
            body = _make_news_feed_document(feed_type, title, path, articles, updated)
            self.send_response(200)
            content_type = "application/rss+xml" if feed_type == "rss" else "application/atom+xml"
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/image-feed":
            if not self._request_is_local():
                self._json(403, {"error": "Image feeds are available only from this computer."})
                return
            source = parse_qs(urlsplit(self.path).query).get("source", [""])[0]
            feed_url = IMAGE_FEEDS.get(source)
            if feed_url is None and source != "xkcd":
                self._json(400, {"error": "Choose a supported image feed."})
                return
            try:
                rotation = int(parse_qs(urlsplit(self.path).query).get("rotation", ["0"])[0]) % 365
            except ValueError:
                self._json(400, {"error": "Image rotation is invalid."})
                return
            if source == "nasa":
                feed_url += "&date=" + (date.today() - timedelta(days=rotation)).isoformat()
            request = Request(feed_url or "https://xkcd.com/info.0.json", headers={"User-Agent": "DaylightWallpaper/1.0"})
            try:
                with urlopen(request, timeout=12) as response:
                    image_data = json.load(response)
                if source == "nasa" and has_nsfw_metadata(image_data.get("title"), image_data.get("explanation")):
                    image_data = fetch_nasa_archive_image(rotation)
                if source == "xkcd" and rotation:
                    comic_number = max(1, image_data["num"] - rotation)
                    comic_url = f"https://xkcd.com/{comic_number}/info.0.json"
                    with urlopen(Request(comic_url, headers={"User-Agent": "DaylightWallpaper/1.0"}), timeout=12) as response:
                        image_data = json.load(response)
                if source == "xkcd" and has_nsfw_metadata(image_data.get("safe_title"), image_data.get("alt")):
                    raise ValueError("xkcd returned a comic that did not pass the content filter.")
                if source == "nasa" and (
                    image_data.get("media_type") != "image"
                    or not image_data.get("url")
                    or "nasa-logo" in image_data["url"]
                ):
                    image_data = fetch_nasa_archive_image(rotation)
                self._json(200, image_data)
            except (OSError, URLError, ValueError) as error:
                if source == "nasa":
                    try:
                        self._json(200, fetch_nasa_archive_image(rotation))
                    except (OSError, URLError, ValueError, KeyError, IndexError) as fallback_error:
                        self._json(502, {"error": f"NASA's image feed is unavailable: {fallback_error}"})
                else:
                    self._json(502, {"error": f"{source.title()} image feed is unavailable: {error}"})
            return
        if path == "/api/weather":
            if not self._request_is_local():
                self._json(403, {"error": "Weather is available only from this computer."})
                return
            parameters = parse_qs(urlsplit(self.path).query)
            try:
                latitude = float(parameters["latitude"][0])
                longitude = float(parameters["longitude"][0])
                validate_coordinate(latitude, -90, 90, "Latitude")
                validate_coordinate(longitude, -180, 180, "Longitude")
                weather_url = f"https://wttr.in/{latitude:.5f},{longitude:.5f}?format=j1"
                request = Request(weather_url, headers={"User-Agent": "curl/8.0"})
                with urlopen(request, timeout=12) as response:
                    data = json.load(response)
                current = data["current_condition"][0]
                result = {
                    "current": {
                        "temperature_2m": float(current["temp_C"]),
                        "apparent_temperature": float(current["FeelsLikeC"]),
                        "weather_code": wttr_weather_code(int(current["weatherCode"])),
                    }
                }
                self._json(200, result)
            except (KeyError, IndexError, TypeError, ValueError, OSError, URLError) as error:
                self._json(502, {"error": f"Weather service is unavailable: {error}"})
            return
        super().do_GET()

    def do_POST(self):
        if not self._request_is_local():
            self._json(403, {"error": "Settings are available only from this computer."})
            return

        route = urlsplit(self.path).path
        if route not in {"/api/settings", "/api/refresh", "/api/server-config"}:
            self._json(404, {"error": "Not found."})
            return
        if route == "/api/server-config":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 1024:
                    raise ValueError("Server settings request size is invalid.")
                updates = json.loads(self.rfile.read(length))
                if not isinstance(updates, dict):
                    raise ValueError("Server settings must be a JSON object.")
                port = updates.get("port")
                validate_port(port)
                if port == PORT:
                    self._json(200, {"port": PORT, "restartRequired": False})
                    return
                with settings_lock:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        try:
                            listener.bind((HOST, port))
                        except OSError as error:
                            raise ValueError(f"Port {port} is unavailable: {error.strerror}.") from error
                    self._save_server_port(port)
                self._json(200, {"port": port, "restartRequired": True})
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                self._json(400, {"error": str(error)})
            except OSError as error:
                self._json(500, {"error": f"Could not save server settings: {error}"})
                return
            try:
                result = subprocess.run(
                    ["systemctl", "--user", "restart", "--no-block", "daylight-wallpaper.service"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode:
                    print(f"Could not restart Daylight after port change: {result.stderr.strip()}", flush=True)
            except (OSError, subprocess.SubprocessError) as error:
                print(f"Could not restart Daylight after port change: {error}", flush=True)
            return
        if route == "/api/refresh":
            with settings_lock:
                settings = read_settings()
                settings["refreshId"] += 1
                self._save(settings)
                self._json(200, settings)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16_384:
                raise ValueError("Settings request size is invalid.")
            updates = json.loads(self.rfile.read(length))
            if not isinstance(updates, dict):
                raise ValueError("Settings must be a JSON object.")
            with settings_lock:
                settings = read_settings()
                settings.update({key: updates[key] for key in ("imageSources", "newsLanguages", "newsTopics", "weather") if key in updates})
                validate_settings(settings)
                self._save(settings)
                news_feed_refresh_event.set()
                self._json(200, settings)
        except (ValueError, TypeError, json.JSONDecodeError) as error:
            self._json(400, {"error": str(error)})
        except OSError:
            self._json(500, {"error": "Could not save settings."})

    @staticmethod
    def _save(settings):
        settings["settingsVersion"] = SETTINGS_VERSION
        payload = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ROOT, delete=False) as temporary:
                temporary.write(payload)
                temporary_path = temporary.name
            os.replace(temporary_path, SETTINGS_FILE)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)

    @staticmethod
    def _save_server_port(port):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"port": port}, indent=2) + "\n"
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=CONFIG_DIR, delete=False) as temporary:
                temporary.write(payload)
                temporary_path = temporary.name
            os.replace(temporary_path, SERVER_CONFIG_FILE)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)


if __name__ == "__main__":
    print(f"Daylight wallpaper: http://{HOST}:{PORT}/", flush=True)
    print(f"Settings page: http://{HOST}:{PORT}/settings.html", flush=True)
    Thread(target=news_feed_refresh_loop, name="news-feed-updater", daemon=True).start()
    ThreadingHTTPServer((HOST, PORT), WallpaperHandler).serve_forever()
