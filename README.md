# imdb500

> A small Python scraper that pulls a public IMDb list (by default the *Top 500*
> list) and exports it to **CSV**, **JSON**, or **Excel**.

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

## About

This started years ago as a quick script that scraped IMDb's old
`lister-item-content` HTML layout. IMDb has since rebuilt its site as a
React/Next.js app, so the original CSS-based approach no longer works.

The rewrite extracts the JSON that IMDb now embeds in the page's
`__NEXT_DATA__` script tag — which is far more stable than scraping CSS class
names — and falls back to the legacy layout if that blob is missing. For each
film it collects:

| Field | Description |
| --- | --- |
| `title` | Movie title |
| `year` | Release year |
| `rating` | IMDb user rating |
| `metascore` | Metacritic score (if available) |
| `runtime_minutes` | Runtime in minutes |
| `genres` | List of genres |
| `directors` | Director(s) |
| `stars` | Top-billed cast |
| `imdb_id` | IMDb title id (e.g. `tt0111161`) |
| `url` | Canonical IMDb URL |

## Requirements

- Python 3.9+
- Dependencies listed in [`requirements.txt`](requirements.txt)

## Installation

```bash
git clone https://github.com/masoudqashqai/imdb500.git
cd imdb500
python -m venv .venv && source .venv/bin/activate   # optional but recommended
pip install -r requirements.txt
```

## Usage

```bash
# Default: scrape the built-in list (5 pages) into output.csv
python imdb500.py

# Pick a different list, page count, and output format
python imdb500.py --list-id ls050782187 --pages 5 --format xlsx

# Export to JSON at a custom path with verbose logging
python imdb500.py --format json --output movies.json --verbose
```

### Options

| Flag | Default | Description |
| --- | --- | --- |
| `--list-id` | `ls050782187` | IMDb list id to scrape |
| `--pages` | `5` | Number of pages to fetch |
| `--format` | `csv` | Output format: `csv`, `json`, or `xlsx` |
| `--output` | `output.<format>` | Output file path |
| `--delay` | `1.0` | Seconds to wait between page requests |
| `-v`, `--verbose` | off | Enable debug logging |

The IMDb list id is the `ls…` segment in a list URL, e.g.
`https://www.imdb.com/list/ls050782187/`.

## How it works

1. Fetch each list page with a realistic `User-Agent` and retry/backoff on
   transient failures.
2. Parse the `__NEXT_DATA__` JSON blob, recursively locating title records and
   mapping them to a `Movie` dataclass (legacy CSS layout used as a fallback).
3. De-duplicate by IMDb id and export to the chosen format.

## Notes & limitations

- **Be polite.** Scraping is rate-limited via `--delay`; please don't hammer
  IMDb. Review IMDb's [Conditions of Use](https://www.imdb.com/conditions)
  before scraping, and consider the official
  [IMDb datasets](https://developer.imdb.com/non-commercial-datasets/) for bulk
  or commercial use.
- IMDb may block automated requests from some networks (e.g. datacenter IPs),
  returning `403`. If that happens the script reports it and exits non-zero.
- IMDb's page structure can change at any time; the parser is written
  defensively, but breakage is always possible.

## License

[MIT](LICENSE)
