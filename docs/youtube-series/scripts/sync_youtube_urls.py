#!/usr/bin/env python3
"""Backfill published YouTube episode & playlist URLs into GitHub documentation.

Usage:
  1. Copy docs/youtube-series/published_urls.example.json -> published_urls.json
  2. Fill in the live playlist_url and per-episode https://youtu.be/... URLs
  3. Run: python3 docs/youtube-series/scripts/sync_youtube_urls.py --urls docs/youtube-series/published_urls.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MATRIX_PATH = REPO_ROOT / "docs" / "USE_CASE_MATRIX.md"
USE_CASES_DIR = REPO_ROOT / "docs" / "use-cases"
README_PATH = REPO_ROOT / "README.md"
USER_GUIDE_PATH = REPO_ROOT / "UserGuide.md"
LAUNCH_POSTS_PATH = REPO_ROOT / "docs" / "youtube-series" / "LAUNCH_POSTS.md"

UC_EPISODES: dict[str, list[str]] = {
    "UC01": ["02", "03", "04", "05"],
    "UC02": ["16", "17", "18", "19", "20", "31"],
    "UC03": ["06"],
    "UC04": ["07"],
    "UC05": ["08"],
    "UC06": ["09", "30"],
    "UC07": ["12", "13"],
    "UC08": ["14", "30"],
    "UC09": ["10", "11", "27"],
    "UC10": ["15", "23", "27"],
    "UC11": ["01", "22"],
    "UC12": ["21"],
    "UC13": ["24", "25"],
    "UC14": ["26", "27"],
    "UC16": ["28"],
    "UC17": ["29"],
    "UC18": ["31"],
}


_YT_VIDEO_URL_RE = re.compile(r"^https://(?:youtu\.be/[A-Za-z0-9_-]{11}|www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11})$")
_YT_PLAYLIST_URL_RE = re.compile(r"^https://www\.youtube\.com/playlist\?list=[A-Za-z0-9_-]{10,64}$")


def _is_real_url(url: str, *, kind: str = "any") -> bool:
    if not url or "XXXXX" in url or "xxxx" in url:
        return False
    if any(ch in url for ch in (" ", "\n", "\r", "\t", "[", "]", "(", ")", "<", ">")):
        return False
    if kind == "video":
        return bool(_YT_VIDEO_URL_RE.match(url))
    if kind == "playlist":
        return bool(_YT_PLAYLIST_URL_RE.match(url))
    return bool(_YT_VIDEO_URL_RE.match(url) or _YT_PLAYLIST_URL_RE.match(url))


def sync_use_case_files(episodes: dict[str, str], dry_run: bool) -> int:
    updated = 0
    row_re = re.compile(r"^(\|\s*(\d{2})\s*\|[^|]+\|)\s*([^|]+?)\s*(\|)$", re.MULTILINE)
    for path in sorted(USE_CASES_DIR.glob("*.md")):
        orig = path.read_text(encoding="utf-8")

        def _repl(match: re.Match[str]) -> str:
            ep = match.group(2)
            url = episodes.get(ep, "")
            if not _is_real_url(url):
                return match.group(0)
            return f"{match.group(1)} [Watch Ep {ep}]({url}) {match.group(4)}"

        new = row_re.sub(_repl, orig)
        if new != orig:
            updated += 1
            if not dry_run:
                path.write_text(new, encoding="utf-8")
            print(f"[SYNC] {path.relative_to(REPO_ROOT)}")
    return updated


def sync_matrix(playlist_url: str, episodes: dict[str, str], dry_run: bool) -> bool:
    orig = MATRIX_PATH.read_text(encoding="utf-8")
    new = orig

    # Update Section 4C 27-episode table rows: | **00** | Title | Coverage | Status |
    ep_row_re = re.compile(r"^(\|\s*\*\*(\d{2})\*\*\s*\|[^|]+\|[^|]+\|)\s*([^|]+?)\s*(\|)$", re.MULTILINE)

    def _ep_repl(match: re.Match[str]) -> str:
        ep = match.group(2)
        url = episodes.get(ep, "")
        if not _is_real_url(url):
            return match.group(0)
        return f"{match.group(1)} [Watch Ep {ep}]({url}) {match.group(4)}"

    new = ep_row_re.sub(_ep_repl, new)

    # Update Section 1 UC rows (column 6: Video Status & URL); handle escaped \| in cells
    for uc_id, ep_list in UC_EPISODES.items():
        links = [
            f"[Ep {ep}]({episodes[ep]})"
            for ep in ep_list
            if _is_real_url(episodes.get(ep, ""), kind="video")
        ]
        if not links:
            continue
        link_cell = " · ".join(links)
        uc_re = re.compile(
            rf"^(\|\s*\*\*{uc_id}\*\*\s*\|(?:(?:\\.|[^|\n])+\|){{4}})\s*(?:\\.|[^|\n])+?\s*(\|\s*`[^`]+`\s*\|)$",
            re.MULTILINE,
        )
        new, count = uc_re.subn(lambda m, cell=link_cell: f"{m.group(1)} {cell} {m.group(2)}", new)
        if count == 0:
            raise RuntimeError(f"Failed to match {uc_id} row in {MATRIX_PATH.relative_to(REPO_ROOT)}")

    if _is_real_url(playlist_url, kind="playlist"):
        ep_count = sum(1 for v in episodes.values() if _is_real_url(v, kind="video"))
        pl_line = f"> **YouTube Series Playlist:** [Complete {ep_count}-Episode Walkthrough]({playlist_url})<br>\n"
        if "YouTube Series Playlist:" in new:
            new = re.sub(
                r"^> \*\*YouTube Series Playlist:\*\* .*?\n",
                lambda _m: pl_line,
                new,
                count=1,
                flags=re.MULTILINE,
            )
        else:
            new = new.replace(
                "> **Repository:** `seamusclawbot/antigravity-bridge`  \n",
                f"> **Repository:** `seamusclawbot/antigravity-bridge`  \n{pl_line}",
                1,
            )

    if new != orig:
        if not dry_run:
            MATRIX_PATH.write_text(new, encoding="utf-8")
        print(f"[SYNC] {MATRIX_PATH.relative_to(REPO_ROOT)}")
        return True
    return False


def sync_top_docs(playlist_url: str, ep00_url: str, episodes: dict[str, str], dry_run: bool) -> None:
    if not _is_real_url(playlist_url):
        return
    live_eps = sorted(k for k, v in episodes.items() if _is_real_url(v, kind="video"))
    ep_count = len(live_eps)
    last_ep = live_eps[-1] if live_eps else "26"
    # README.md Documentation table (idempotent: replace existing row or insert before matrix row)
    readme_orig = README_PATH.read_text(encoding="utf-8")
    row = f"| [📺 {ep_count}-Episode YouTube Series]({playlist_url}) | 2–3 minute prompt-first walkthroughs for all 17 Use Cases (`Ep 00`–`Ep {last_ep}`) |\n"
    readme_row_re = re.compile(
        r"^\| \[📺 \d+-Episode YouTube Series\]\([^)]+\) \|[^\n]*\n",
        re.MULTILINE,
    )
    if readme_row_re.search(readme_orig):
        readme_new = readme_row_re.sub(lambda _m: row, readme_orig, count=1)
    else:
        readme_new = readme_orig.replace(
            "| [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md)",
            row + "| [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md)",
            1,
        )
    if readme_new != readme_orig:
        if not dry_run:
            README_PATH.write_text(readme_new, encoding="utf-8")
        print("[SYNC] README.md")

    # UserGuide.md companion docs line (idempotent: update existing link or plain text)
    ug_orig = USER_GUIDE_PATH.read_text(encoding="utf-8")
    target_ug = f"the [{ep_count}-episode YouTube walkthrough series]({playlist_url})."
    ug_link_re = re.compile(r"the \[\d+-episode YouTube walkthrough series\]\([^)]+\)(?: \(Ep 00–25 available, Ep 26 Planned\))?\.")
    if ug_link_re.search(ug_orig):
        ug_new = ug_link_re.sub(lambda _m: target_ug, ug_orig, count=1)
    else:
        ug_new = re.sub(
            r"the \d+-episode YouTube walkthrough series\.",
            lambda _m: target_ug,
            ug_orig,
            count=1,
        )
    if ug_new != ug_orig:
        if not dry_run:
            USER_GUIDE_PATH.write_text(ug_new, encoding="utf-8")
        print("[SYNC] UserGuide.md")

    # LAUNCH_POSTS.md placeholders
    if LAUNCH_POSTS_PATH.exists():
        lp_orig = LAUNCH_POSTS_PATH.read_text(encoding="utf-8")
        lp_new = lp_orig.replace("<PLAYLIST_URL>", playlist_url)
        if _is_real_url(ep00_url):
            lp_new = lp_new.replace("<EP00_URL>", ep00_url)
        if lp_new != lp_orig:
            if not dry_run:
                LAUNCH_POSTS_PATH.write_text(lp_new, encoding="utf-8")
            print(f"[SYNC] {LAUNCH_POSTS_PATH.relative_to(REPO_ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill published YouTube URLs into GitHub docs.")
    parser.add_argument("--urls", required=True, help="Path to published_urls.json")
    parser.add_argument("--dry-run", action="store_true", help="Print files that would be updated")
    args = parser.parse_args()

    payload = json.loads(Path(args.urls).read_text(encoding="utf-8"))
    playlist_url = str(payload.get("playlist_url", "")).strip()
    episodes = {str(k).zfill(2): str(v).strip() for k, v in payload.get("episodes", {}).items()}

    sync_use_case_files(episodes, args.dry_run)
    sync_matrix(playlist_url, episodes, args.dry_run)
    sync_top_docs(playlist_url, episodes.get("00", ""), episodes, args.dry_run)
    print("Done." + (" (dry-run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
