#!/usr/bin/env python3
"""Build a personal RSS 2.0 feed from Mathabhanga news pages."""

import json
import logging
import re
import time
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

from config import (
    BASE_URL,
    FEED_TITLE,
    FEED_DESCRIPTION,
    FEED_LINK,
    OUTPUT_FILE,
    DATABASE_FILE,
    REQUEST_TIMEOUT,
    REQUEST_DELAY,
    MAX_PAGES_PER_CATEGORY,
    MAX_FEED_ITEMS,
    USER_AGENT,
    CATEGORY_NAMES,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "bn-BD,bn;q=0.9,en;q=0.8",
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)
SITE_HOST = urlparse(BASE_URL).netloc


def fetch(url):
    """Fetch a page and return BeautifulSoup, or None on failure."""
    try:
        response = SESSION.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        response.encoding = response.apparent_encoding
        return BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as exc:
        log.warning("Request failed: %s (%s)", url, exc)
        return None


def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def same_site(url):
    return urlparse(url).netloc in (SITE_HOST, "www." + SITE_HOST)


def get_categories(soup):
    """Find category links whose visible labels match configured names."""
    categories = {}
    wanted = {clean_text(name) for name in CATEGORY_NAMES}

    for anchor in soup.find_all("a", href=True):
        name = clean_text(anchor.get_text(" ", strip=True))
        if name not in wanted:
            continue

        url = urljoin(BASE_URL, anchor["href"])
        if same_site(url):
            categories[name] = url

    return categories


EXCLUDED_PAGE_TERMS = (
    "about", "about-us", "advertisement", "ads", "contact",
    "privacy", "privacy-policy", "terms", "terms-and-conditions",
    "নীতিমালা", "নীতি", "শর্ত", "যোগাযোগ", "আমাদের-সম্পর্কে",
    "বিজ্ঞাপন", "গোপনীয়তা", "গোপনীয়তা",
)

EXCLUDED_TITLES = {
    "আমাদের সম্পর্কে",
    "বিজ্ঞাপন",
    "যোগাযোগ",
    "গোপনীয়তা নীতি",
    "গোপনীয়তা নীতি",
    "নীতি ও শর্ত",
}


def is_excluded_page(url, title=""):
    path = urlparse(url).path.lower()
    normalized_title = clean_text(title).casefold()

    if normalized_title in {item.casefold() for item in EXCLUDED_TITLES}:
        return True

    segments = [segment for segment in path.split("/") if segment]
    return any(
        term.casefold() in segment.casefold()
        for segment in segments
        for term in EXCLUDED_PAGE_TERMS
    )


def get_article_links(soup, category_url):
    """Collect likely article URLs from a category page."""
    links = set()
    category_path = urlparse(category_url).path.rstrip("/")

    for anchor in soup.find_all("a", href=True):
        label = clean_text(anchor.get_text(" ", strip=True))
        url = urljoin(category_url, anchor["href"])
        parsed = urlparse(url)
        path = parsed.path.rstrip("/")

        if not label or not same_site(url) or is_excluded_page(url, label):
            continue
        if path == category_path or not path.startswith(category_path + "/"):
            continue
        if len(path.split("/")) <= len(category_path.split("/")):
            continue
        if parsed.query or parsed.fragment:
            continue

        links.add(url)

    return links


def get_pagination_links(soup, category_url):
    """Find next-page and numbered pagination links."""
    links = []
    for anchor in soup.find_all("a", href=True):
        label = clean_text(anchor.get_text(" ", strip=True)).lower()
        rel = anchor.get("rel", [])
        is_next = "next" in rel or label in {
            "›", "»", "next", "পরবর্তী", "পরের",
        }
        is_number = label.isdigit()

        if not (is_next or is_number):
            continue

        url = urljoin(category_url, anchor["href"])
        if same_site(url) and url != category_url:
            links.append(url)

    return list(dict.fromkeys(links))


def extract_date(soup):
    selectors = [
        'meta[property="article:published_time"]',
        'meta[name="date"]',
        'meta[name="pubdate"]',
        "time[datetime]",
    ]

    for selector in selectors:
        element = soup.select_one(selector)
        if not element:
            continue

        value = element.get("content") or element.get("datetime")
        if not value:
            continue

        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            continue

    # A missing publication date should not be presented as the actual
    # publication time. Use retrieval time as a safe fallback.
    return datetime.now(timezone.utc)


def extract_article(url, category):
    soup = fetch(url)
    if not soup:
        return None

    title_element = (
        soup.select_one("h1")
        or soup.select_one('meta[property="og:title"]')
    )
    if not title_element:
        return None

    title = clean_text(
        title_element.get("content") or title_element.get_text(" ", strip=True)
    )
    if not title or is_excluded_page(url, title):
        return None

    image_element = soup.select_one('meta[property="og:image"]')
    image = ""
    if image_element and image_element.get("content"):
        image = urljoin(url, image_element["content"])
    else:
        image_element = soup.select_one(
            "article img, .post-content img, .entry-content img, main img"
        )
        if image_element:
            image = urljoin(
                url,
                image_element.get("src") or image_element.get("data-src") or "",
            )

    content_element = None
    selectors = [
        "article .entry-content",
        "article .post-content",
        ".single-content",
        ".post-content",
        "article",
        "main",
    ]
    for selector in selectors:
        candidate = soup.select_one(selector)
        if candidate and len(candidate.get_text(" ", strip=True)) > 100:
            content_element = candidate
            break

    if not content_element:
        return None

    for element in content_element.select(
        "script, style, nav, footer, form, "
        ".related-posts, .social-share, .advertisement"
    ):
        element.decompose()

    # Remove article images so RSS readers display text without thumbnails.
    for image_tag in content_element.find_all("img"):
        image_tag.decompose()

    # Keep article links absolute.
    for tag in content_element.find_all("a", href=True):
        tag["href"] = urljoin(url, tag["href"])

    content_html = str(content_element)
    description = clean_text(content_element.get_text(" ", strip=True))
    if len(description) < 50:
        return None

    return {
        "id": url,
        "title": title,
        "url": url,
        "category": category,
        "description": description[:500],
        "content": content_html,
        "image": image,
        "published": extract_date(soup).isoformat(),
    }


def load_database():
    path = Path(DATABASE_FILE)
    if not path.exists():
        return {}

    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("Could not read database: %s", exc)
        return {}


def save_database(database):
    path = Path(DATABASE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")

    with temporary.open("w", encoding="utf-8") as file:
        json.dump(database, file, ensure_ascii=False, indent=2)

    temporary.replace(path)


def scrape_category(name, category_url, database):
    log.info("Category: %s (%s)", name, category_url)
    visited_pages = set()
    pending_pages = [category_url]
    page_count = 0

    while pending_pages and page_count < MAX_PAGES_PER_CATEGORY:
        page_url = pending_pages.pop(0)
        if page_url in visited_pages:
            continue

        visited_pages.add(page_url)
        page_count += 1
        log.info("Reading page %s/%s", page_count, MAX_PAGES_PER_CATEGORY)

        soup = fetch(page_url)
        if not soup:
            continue

        article_links = get_article_links(soup, category_url)
        log.info("Found %s candidate article links", len(article_links))

        for article_url in article_links:
            if article_url in database:
                continue

            article = extract_article(article_url, name)
            if article:
                database[article_url] = article
                log.info("Added: %s", article["title"])
                save_database(database)

            time.sleep(REQUEST_DELAY)

        for link in get_pagination_links(soup, category_url):
            if link not in visited_pages and link not in pending_pages:
                pending_pages.append(link)

        time.sleep(REQUEST_DELAY)


def generate_rss(database):
    ET.register_namespace("content", "http://purl.org/rss/1.0/modules/content/")
    ET.register_namespace("atom", "http://www.w3.org/2005/Atom")

    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")

    ET.SubElement(channel, "title").text = FEED_TITLE
    ET.SubElement(channel, "description").text = FEED_DESCRIPTION
    ET.SubElement(channel, "link").text = FEED_LINK
    ET.SubElement(channel, "language").text = "bn-BD"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(
        datetime.now(timezone.utc)
    )
    ET.SubElement(
        channel,
        "{http://www.w3.org/2005/Atom}link",
        {
            "href": FEED_LINK.rstrip("/") + "/",
            "rel": "self",
            "type": "application/rss+xml",
        },
    )

    articles = [
        article for article in database.values()
        if not is_excluded_page(
            article.get("url", ""),
            article.get("title", ""),
        )
    ]

    for article in articles:
        if article.get("content"):
            content_soup = BeautifulSoup(article["content"], "html.parser")
            for image_tag in content_soup.find_all("img"):
                image_tag.decompose()
            article["content"] = str(content_soup)

    articles = sorted(
        articles,
        key=lambda item: item.get("published", ""),
        reverse=True,
    )[:MAX_FEED_ITEMS]

    for article in articles:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = article.get("title", "")
        ET.SubElement(item, "link").text = article.get("url", "")
        ET.SubElement(
            item, "guid", {"isPermaLink": "true"}
        ).text = article.get("url", "")
        ET.SubElement(item, "description").text = article.get("description", "")
        ET.SubElement(item, "category").text = article.get("category", "")

        try:
            published = datetime.fromisoformat(article["published"])
            ET.SubElement(item, "pubDate").text = format_datetime(published)
        except (KeyError, ValueError, TypeError):
            pass

        ET.SubElement(
            item,
            "{http://purl.org/rss/1.0/modules/content/}encoded",
        ).text = article.get("content", "")

    output = Path(OUTPUT_FILE)
    output.parent.mkdir(parents=True, exist_ok=True)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(output, encoding="utf-8", xml_declaration=True)
    log.info("RSS generated: %s", output.resolve())


def main():
    log.info("Starting Mathabhanga RSS Generator")
    database = load_database()

    soup = fetch(BASE_URL)
    if not soup:
        log.error("Unable to access website.")
        return

    categories = get_categories(soup)
    if not categories:
        log.error(
            "No configured category links found. Check CATEGORY_NAMES in config.py "
            "against the website's current navigation."
        )
        return

    log.info("Found %s configured categories", len(categories))
    for name, url in categories.items():
        scrape_category(name, url, database)

    save_database(database)
    generate_rss(database)
    log.info("Total saved articles: %s", len(database))
    log.info("Finished.")


if __name__ == "__main__":
    main()
