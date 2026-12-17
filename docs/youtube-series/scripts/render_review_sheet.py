#!/usr/bin/env python3
"""Render a concise 1-page Markdown Review Sheet from an episode's storyboard.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _format_visual_lines(scene_type: str, visual: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    if scene_type == "title":
        lines.append(f"- **Badge:** `{visual.get('badge', '')}`")
        for h in visual.get("highlights", []):
            lines.append(f"- **Highlight:** {h}")
    elif scene_type == "prompt_vs_tool":
        lines.append(f"- **On-Screen Prompt:** “{visual.get('prompt', '')}”")
        for step in visual.get("automatedSteps", []):
            lines.append(f"- **Automated Step:** ✓ {step}")
    elif scene_type == "terminal":
        if visual.get("prompt"):
            lines.append(f"- **Hero Prompt:** “{visual.get('prompt', '')}”")
        lines.append(f"- **Command:** `{visual.get('command', '')}`")
        if visual.get("lines"):
            lines.append("- **Terminal Output:**")
            lines.append("  ```text")
            for ln in visual["lines"]:
                lines.append(f"  {ln}")
            lines.append("  ```")
        if visual.get("callout"):
            lines.append(f"- **Callout:** {visual['callout']}")
    elif scene_type == "architecture":
        nodes = " → ".join(f"**{n.get('label', '')}** ({n.get('detail', '')})" for n in visual.get("nodes", []))
        lines.append(f"- **Flow:** {nodes}")
        if visual.get("caption"):
            lines.append(f"- **Caption:** {visual['caption']}")
    elif scene_type == "comparison":
        cols = " | ".join(visual.get("columns", []))
        lines.append(f"- **Columns:** {cols}")
        for row in visual.get("rows", []):
            lines.append(f"  - {' · '.join(row)}")
    elif scene_type == "trust_boundary":
        for item in visual.get("items", []):
            icon = "✓" if item.get("tone") == "benefit" else "⚠"
            lines.append(f"- **{icon} {item.get('title', '')}:** {item.get('detail', '')}")
    elif scene_type == "outro":
        for t in visual.get("takeaways", []):
            lines.append(f"- **Takeaway:** {t}")
        lines.append(f"- **Next Episode:** {visual.get('nextEpisode', '')}")
        lines.append(f"- **Disclaimer:** {visual.get('disclaimer', '')}")
    return lines


def render_review_sheet(storyboard: dict[str, Any]) -> str:
    scenes = storyboard.get("scenes", [])
    total_words = sum(len(str(s.get("narration", "")).split()) for s in scenes)
    est_minutes = total_words / 150.0

    out: list[str] = [
        f"# Episode {storyboard.get('episodeNumber', '?')} Review Sheet — {storyboard.get('title', '')}",
        "",
        f"> **Subtitle:** {storyboard.get('subtitle', '')}  ",
        f"> **Scenes:** {len(scenes)} · **Spoken Words:** ~{total_words} · **Est. Runtime:** ~{est_minutes:.1f} min (`~150 wpm`)  ",
        f"> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.",
        "",
        "---",
    ]

    for idx, scene in enumerate(scenes, start=1):
        out.extend(
            [
                "",
                f"## Scene {idx} · `{scene.get('id', '')}` (`{scene.get('type', '')}` — {scene.get('chapter', '')})",
                "",
                f"**Heading:** {scene.get('heading', '')}  ",
                f"**Subheading:** {scene.get('subheading', '')}",
                "",
                "**On-Screen Copy & Visuals:**",
            ]
        )
        out.extend(_format_visual_lines(scene.get("type", ""), scene.get("visual", {})))
        out.extend(
            [
                "",
                "**Spoken Narration:**",
                f"> {scene.get('narration', '')}",
                "",
                "---",
            ]
        )

    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("episode_dir", help="Path to episode dir containing storyboard.json")
    ap.add_argument("--stdout", action="store_true", help="Print review sheet to stdout instead of writing REVIEW_SHEET.md")
    args = ap.parse_args()

    ep_dir = Path(args.episode_dir).resolve()
    sb_path = ep_dir / "storyboard.json"
    if not sb_path.is_file():
        print(f"Missing {sb_path}", file=sys.stderr)
        return 1

    storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
    md = render_review_sheet(storyboard)
    if args.stdout:
        print(md)
    else:
        out_path = ep_dir / "REVIEW_SHEET.md"
        out_path.write_text(md, encoding="utf-8")
        print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
