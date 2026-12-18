#!/usr/bin/env python3
"""Generate YouTube upload titles, descriptions, and scene chapters from render manifests."""

from __future__ import annotations

import json
from pathlib import Path

SERIES_DIR = Path(__file__).resolve().parents[1]
OUTPUT_PATH = SERIES_DIR / "YOUTUBE_METADATA.md"

REPO_BASE_URL = "https://github.com/seamusclawbot/antigravity-bridge"

# Map episode number -> primary playbook path (relative to repo root)
EPISODE_PLAYBOOK: dict[str, str] = {
    "00": "docs/USE_CASE_MATRIX.md",
    "01": "docs/use-cases/11-onboarding-and-diagnostics.md",
    "02": "docs/use-cases/01-nearai-models-and-routing.md",
    "03": "docs/use-cases/01-nearai-models-and-routing.md",
    "04": "docs/use-cases/01-nearai-models-and-routing.md",
    "05": "docs/use-cases/01-nearai-models-and-routing.md",
    "06": "docs/use-cases/03-multi-model-council.md",
    "07": "docs/use-cases/04-breaking-debugging-loops.md",
    "08": "docs/use-cases/05-quotas-and-outages.md",
    "09": "docs/use-cases/06-local-and-lan-models.md",
    "10": "docs/use-cases/09-external-subscriptions-and-dlp.md",
    "11": "docs/use-cases/09-external-subscriptions-and-dlp.md",
    "12": "docs/use-cases/07-private-routing-attestation-e2ee.md",
    "13": "docs/use-cases/07-private-routing-attestation-e2ee.md",
    "14": "docs/use-cases/08-private-non-chat-utilities.md",
    "15": "docs/use-cases/10-budget-and-ledger.md",
    "16": "docs/use-cases/02-colab-hugging-face-lab.md",
    "17": "docs/use-cases/02-colab-hugging-face-lab.md",
    "18": "docs/use-cases/02-colab-hugging-face-lab.md",
    "19": "docs/use-cases/02-colab-hugging-face-lab.md",
    "20": "docs/use-cases/02-colab-hugging-face-lab.md",
    "21": "docs/use-cases/12-outbound-mcp-server.md",
    "22": "docs/use-cases/11-onboarding-and-diagnostics.md",
}


def _fmt_mmss(total_seconds: float) -> str:
    sec = max(0, int(round(total_seconds)))
    return f"{sec // 60}:{sec % 60:02d}"


def build_metadata_markdown() -> str:
    manifests = sorted(SERIES_DIR.glob("[0-9][0-9]-*/render_manifest.json"))
    lines: list[str] = [
        "# Antigravity Bridge — YouTube Upload Metadata & Chapters",
        "",
        "> Auto-generated from `docs/youtube-series/*/render_manifest.json` by "
        "`docs/youtube-series/scripts/export_youtube_metadata.py`.",
        "",
        f"- **Episodes:** {len(manifests)} (`00`–`22`)",
        f"- **Repository:** {REPO_BASE_URL}",
        f"- **Living Use-Case Matrix:** {REPO_BASE_URL}/blob/main/docs/USE_CASE_MATRIX.md",
        "",
        "---",
        "",
    ]

    for manifest_path in manifests:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        ep_num = str(data["episodeNumber"]).zfill(2)
        title = data["title"]
        subtitle = data.get("subtitle", "")
        fps = float(data.get("fps", 30) or 30)
        total_frames = int(data.get("totalDurationInFrames", 0))
        duration_str = _fmt_mmss(total_frames / fps)
        slug = manifest_path.parent.name
        mp4_name = f"ep{slug}.mp4"
        playbook_rel = EPISODE_PLAYBOOK.get(ep_num, "docs/USE_CASE_MATRIX.md")
        playbook_url = f"{REPO_BASE_URL}/blob/main/{playbook_rel}"

        lines.append(f"## Episode {ep_num} — {title}")
        lines.append("")
        lines.append(f"- **File:** `renders/{mp4_name}` (`{duration_str}`)")
        lines.append(f"- **YouTube Title:** `Antigravity Bridge Ep {ep_num}: {title}`")
        lines.append("")
        lines.append("```text")
        lines.append(subtitle)
        lines.append("")
        lines.append(f"Playbook & CLI reference: {playbook_url}")
        lines.append(f"Full 12-Use-Case Matrix: {REPO_BASE_URL}/blob/main/docs/USE_CASE_MATRIX.md")
        lines.append(f"Repository (MIT): {REPO_BASE_URL}")
        lines.append("")
        lines.append("Chapters:")
        cursor_frames = 0
        for scene in data.get("scenes", []):
            ts = _fmt_mmss(cursor_frames / fps)
            chapter = scene.get("chapter") or scene.get("heading") or scene.get("id")
            lines.append(f"{ts} {chapter}")
            cursor_frames += int(scene.get("durationInFrames", 0))
        lines.append("")
        lines.append(
            "Disclaimer: Antigravity Bridge (agy-bridge) is an independent, unofficial, "
            "MIT-licensed community project and is not affiliated with, endorsed by, "
            "or sponsored by Google LLC or NEAR AI."
        )
        lines.append("```")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    OUTPUT_PATH.write_text(build_metadata_markdown(), encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
