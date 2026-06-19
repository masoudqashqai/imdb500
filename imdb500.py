#!/usr/bin/env python3
"""imdb500 — scrape an IMDb list into CSV, JSON, or Excel.

IMDb retired the old ``lister-item-content`` HTML layout this script was
originally written against. Modern IMDb pages are React/Next.js apps that embed
their data as JSON in a ``__NEXT_DATA__`` script tag, so this rewrite extracts
that JSON instead of scraping CSS classes, falling back to the legacy CSS layout
if the JSON blob is absent.

Usage:
    python imdb500.py                       # default list -> output.csv
    python imdb500.py --list-id ls050782187 --pages 5 --format xlsx
    python imdb500.py --output movies.json --format json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

import requests
from bs4 import BeautifulSoup

LOG = logging.getLogger("imdb500")

DEFAULT_LIST_ID = "ls050782187"
BASE_URL = "https://www.imdb.com/list/{list_id}/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


@dataclass
class Movie:
    """A single film parsed from an IMDb list."""

    title: str | None = None
    year: str | None = None
    rating: float | None = None
    metascore: int | None = None
    runtime_minutes: int | None = None
    genres: list[str] = field(default_factory=list)
    directors: list[str] = field(default_factory=list)
    stars: list[str] = field(default_factory=list)
    imdb_id: str | None = None
    url: str | None = None


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def fetch_page(
    session: requests.Session,
    url: str,
    *,
    retries: int = 3,
    backoff: float = 2.0,
    timeout: float = 15.0,
) -> str | None:
    """Fetch a URL, retrying with exponential backoff on transient errors."""
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=timeout)
            resp.raise_for_status()
            return resp.text
        except requests.RequestException as exc:
            wait = backoff ** attempt
            LOG.warning("Fetch failed (%s/%s) for %s: %s", attempt, retries, url, exc)
            if attempt < retries:
                time.sleep(wait)
    LOG.error("Giving up on %s after %s attempts", url, retries)
    return None


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _first(node: Any, *keys: str) -> Any:
    """Walk a chain of dict keys, returning None if any step is missing."""
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def iter_title_nodes(obj: Any) -> Iterator[dict]:
    """Recursively yield JSON objects that look like IMDb title records."""
    if isinstance(obj, dict):
        if "titleText" in obj or ("titleType" in obj and "id" in obj):
            yield obj
        for value in obj.values():
            yield from iter_title_nodes(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from iter_title_nodes(item)


def _names_by_category(node: dict, *categories: str) -> list[str]:
    names: list[str] = []
    for credit_group in node.get("principalCredits", []) or []:
        category = _first(credit_group, "category", "id")
        if category in categories:
            for credit in credit_group.get("credits", []) or []:
                name = _first(credit, "name", "nameText", "text")
                if name:
                    names.append(name)
    return names


def node_to_movie(node: dict) -> Movie | None:
    """Convert one IMDb GraphQL-style title node into a Movie."""
    title = _first(node, "titleText", "text") or _first(node, "originalTitleText", "text")
    if not title:
        return None

    runtime_seconds = _first(node, "runtime", "seconds")
    genres = [
        g["genre"]["text"]
        for g in (_first(node, "titleGenres", "genres") or [])
        if _first(g, "genre", "text")
    ]
    imdb_id = node.get("id") if isinstance(node.get("id"), str) else None

    return Movie(
        title=title,
        year=str(_first(node, "releaseYear", "year") or "") or None,
        rating=_first(node, "ratingsSummary", "aggregateRating"),
        metascore=_first(node, "metacritic", "metascore", "score"),
        runtime_minutes=runtime_seconds // 60 if runtime_seconds else None,
        genres=genres,
        directors=_names_by_category(node, "director"),
        stars=_names_by_category(node, "cast", "star"),
        imdb_id=imdb_id,
        url=f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
    )


def parse_next_data(html: str) -> list[Movie]:
    """Parse movies from the embedded ``__NEXT_DATA__`` JSON blob."""
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return []
    try:
        data = json.loads(tag.string)
    except json.JSONDecodeError:
        LOG.warning("Could not decode __NEXT_DATA__ JSON")
        return []

    movies: dict[str, Movie] = {}
    seen_titleless = 0
    for node in iter_title_nodes(data):
        movie = node_to_movie(node)
        if movie is None:
            continue
        key = movie.imdb_id or f"_{movie.title}_{seen_titleless}"
        if not movie.imdb_id:
            seen_titleless += 1
        movies.setdefault(key, movie)
    return list(movies.values())


def parse_legacy(html: str) -> list[Movie]:
    """Fallback parser for IMDb's old ``lister-item-content`` layout."""
    soup = BeautifulSoup(html, "html.parser")
    movies: list[Movie] = []
    for item in soup.find_all("div", class_="lister-item-content"):
        title_tag = item.find("a")
        rating_tag = item.find("span", class_="ipl-rating-star__rating")
        year_tag = item.find("span", class_="lister-item-year")
        runtime_tag = item.find("span", class_="runtime")
        genre_tag = item.find("span", class_="genre")
        meta_tag = item.find("span", class_="metascore")

        people = []
        for p in item.find_all("p", class_="text-muted"):
            links = p.find_all("a")
            if links:
                people = [a.get_text(strip=True) for a in links]
                break

        runtime_minutes = None
        if runtime_tag:
            digits = "".join(ch for ch in runtime_tag.get_text() if ch.isdigit())
            runtime_minutes = int(digits) if digits else None

        movies.append(
            Movie(
                title=title_tag.get_text(strip=True) if title_tag else None,
                year=year_tag.get_text(strip=True) if year_tag else None,
                rating=float(rating_tag.get_text()) if rating_tag else None,
                metascore=int(meta_tag.get_text().strip()) if meta_tag else None,
                runtime_minutes=runtime_minutes,
                genres=[g.strip() for g in genre_tag.get_text().split(",")] if genre_tag else [],
                directors=people[:1],
                stars=people[1:4],
            )
        )
    return movies


def parse_page(html: str) -> list[Movie]:
    """Try the modern JSON parser first, then fall back to the legacy layout."""
    movies = parse_next_data(html)
    if movies:
        LOG.debug("Parsed %s movies from __NEXT_DATA__", len(movies))
        return movies
    movies = parse_legacy(html)
    if movies:
        LOG.debug("Parsed %s movies from legacy layout", len(movies))
    return movies


def scrape_list(
    list_id: str,
    pages: int = 1,
    *,
    delay: float = 1.0,
    session: requests.Session | None = None,
) -> list[Movie]:
    """Scrape one IMDb list across ``pages`` pages, being polite between hits."""
    session = session or build_session()
    base = BASE_URL.format(list_id=list_id)
    all_movies: list[Movie] = []
    seen_ids: set[str] = set()

    for page in range(1, pages + 1):
        url = base if page == 1 else f"{base}?page={page}"
        LOG.info("Fetching page %s: %s", page, url)
        html = fetch_page(session, url)
        if html is None:
            continue
        movies = parse_page(html)
        if not movies:
            LOG.warning("No movies parsed from page %s (layout may have changed)", page)
        for movie in movies:
            if movie.imdb_id and movie.imdb_id in seen_ids:
                continue
            if movie.imdb_id:
                seen_ids.add(movie.imdb_id)
            all_movies.append(movie)
        if page < pages:
            time.sleep(delay)

    return all_movies


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #
def _flatten(movie: Movie) -> dict[str, Any]:
    row = asdict(movie)
    for key in ("genres", "directors", "stars"):
        row[key] = "; ".join(row[key])
    return row


def export(movies: list[Movie], output: Path, fmt: str) -> None:
    """Write movies to ``output`` in the requested format."""
    if fmt == "json":
        output.write_text(
            json.dumps([asdict(m) for m in movies], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    elif fmt in ("csv", "xlsx"):
        import pandas as pd

        frame = pd.DataFrame([_flatten(m) for m in movies])
        if fmt == "csv":
            frame.to_csv(output, index=False)
        else:
            frame.to_excel(output, index=False)
    else:  # pragma: no cover - guarded by argparse choices
        raise ValueError(f"Unsupported format: {fmt}")
    LOG.info("Wrote %s movies to %s", len(movies), output)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list-id", default=DEFAULT_LIST_ID, help="IMDb list id (e.g. ls050782187)")
    parser.add_argument("--pages", type=int, default=5, help="Number of pages to scrape")
    parser.add_argument("--format", choices=["csv", "json", "xlsx"], default="csv", help="Output format")
    parser.add_argument("--output", type=Path, help="Output path (default: output.<format>)")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay in seconds between page requests")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )
    output = args.output or Path(f"output.{args.format}")

    movies = scrape_list(args.list_id, args.pages, delay=args.delay)
    if not movies:
        LOG.error("No movies scraped. IMDb may be blocking requests or the layout changed.")
        return 1
    export(movies, output, args.format)
    return 0


if __name__ == "__main__":
    sys.exit(main())
