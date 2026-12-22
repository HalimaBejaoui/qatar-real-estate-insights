"""Download the official real estate bulletin archive.

The publisher's bulletin page lists weekly, monthly, quarterly and annual bulletins
as CSV, Excel and PDF files, back to 2019. The weekly files are one row per sale,
with a column the open data portal does not carry ("Property Type Municipality").

Files go to data/raw/bulletins/ (git-ignored). The listing of every file seen goes to
data/raw/bulletins/file_list.csv. Already downloaded files are skipped, so the
script can be re-run to pick up new weeks. One request per second.

Licence note: the site says its data is owned by the publisher (no open licence on
the site itself). The same bulletins are published under CC BY on data.gov.qa.
Raw files from this archive are not redistributed; only results are in the repository.

Needs the environment variable BULLETIN_SITE (the address of the publisher's website).

Run:  .venv/Scripts/python -X utf8 src/collect_bulletins.py
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urljoin

import requests
import truststore

# The site serves an incomplete certificate chain. Verify against the Windows
# trust store (which completes it), instead of turning verification off.
truststore.inject_into_ssl()

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "bulletins"
META = ROOT / "data" / "meta"
BASE = os.environ.get("BULLETIN_SITE", "").rstrip("/")      # the publisher's address, not kept in the code
LISTING = BASE + "/en/real-estate-bulletin?page={page}"
DELAY_S = 1.0

FIELDS = ["page", "title", "size_label", "posted", "url", "file_name", "ext", "local_path", "bytes", "status"]


def get(s: requests.Session, url: str, tries: int = 4, timeout: int = 120) -> requests.Response:
    """GET with retries and growing pauses: the server sometimes drops connections."""
    for attempt in range(1, tries + 1):
        try:
            r = s.get(url, timeout=timeout)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == tries:
                raise
            time.sleep(15 * attempt)


def write_listing(rows: list[dict]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    (OUT / "file_list.csv").write_text(buf.getvalue(), encoding="utf-8")


def parse_cards(page_html: str) -> list[dict]:
    cards = []
    for chunk in page_html.split('<div class="col-lg-4 col-sm-6">')[1:]:
        links = re.findall(r'href="([^"]+\.(?:csv|xlsx|xls|pdf))"', chunk, flags=re.I)
        if not links:
            continue
        text = re.sub(r"<svg.*?</svg>", "", chunk, flags=re.S)
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()
        m = re.match(r"(.*?)\s+([\d.]+\s*[KMG]?B)\s+(\d{1,2} \w+ \d{4})", text)
        cards.append({
            "title": m.group(1) if m else "", "size_label": m.group(2) if m else "",
            "posted": m.group(3) if m else "", "url": urljoin(BASE, links[0]),
        })
    return cards


def last_page(page_html: str) -> int:
    pages = [int(p) for p in re.findall(r'href="\?page=(\d+)"', page_html)]
    return max(pages) if pages else 0


def main(argv: list[str]) -> int:
    """Pass --no-pdf to list PDFs without downloading them (they repeat the XLSX rows)."""
    if not BASE:
        print("Set BULLETIN_SITE to the address of the publisher's website first.")
        return 2
    skip_pdf = "--no-pdf" in argv
    OUT.mkdir(parents=True, exist_ok=True)
    META.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "qatar-real-estate-insights research (polite, 1 req/s)"

    first = get(s, LISTING.format(page=0))
    n_pages = last_page(first.text) + 1
    print(f"{n_pages} listing pages")

    rows, seen, failed_pages = [], set(), []
    for page in range(n_pages):
        try:
            text = first.text if page == 0 else get(s, LISTING.format(page=page)).text
        except requests.RequestException as exc:
            failed_pages.append(page)
            print(f"page {page + 1}/{n_pages}: FAILED ({exc})", flush=True)
            continue
        cards = parse_cards(text)
        for c in cards:
            if c["url"] in seen:
                continue
            seen.add(c["url"])
            name = unquote(c["url"].rsplit("/", 1)[1])
            folder = c["url"].split("/files/")[1].rsplit("/", 1)[0]       # e.g. 2026-12
            local = OUT / folder / name
            c.update(page=page, file_name=name, ext=name.rsplit(".", 1)[-1].lower(),
                     local_path=local.relative_to(ROOT).as_posix())
            if local.exists() and local.stat().st_size > 0:
                c.update(bytes=local.stat().st_size, status="already_had")
            elif skip_pdf and c["ext"] == "pdf":
                c.update(bytes=0, status="skipped_pdf")
            else:
                time.sleep(DELAY_S)
                try:
                    r = get(s, c["url"])
                    local.parent.mkdir(parents=True, exist_ok=True)
                    tmp = local.with_suffix(local.suffix + ".tmp")
                    tmp.write_bytes(r.content)
                    tmp.replace(local)
                    c.update(bytes=len(r.content), status="downloaded")
                except requests.RequestException as exc:
                    c.update(bytes=0, status=f"failed: {exc}")
            rows.append(c)
        print(f"page {page + 1}/{n_pages}: {len(cards)} files, {len(rows)} total", flush=True)
        time.sleep(DELAY_S)

        if page % 10 == 0:
            write_listing(rows)          # keep a partial listing in case a run stops
    write_listing(rows)
    failed = [r for r in rows if str(r["status"]).startswith("failed")]
    print(f"\n{len(rows)} files listed, {len(failed)} files failed, listing pages failed: {failed_pages}; "
          f"listing written {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    return 1 if failed or failed_pages else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
