#!/usr/bin/env python3
"""Generate YouTube upload titles, descriptions, tags, playlists, and chapters."""

from __future__ import annotations

import json
from pathlib import Path

SERIES_DIR = Path(__file__).resolve().parents[1]
OUTPUT_PATH = SERIES_DIR / "YOUTUBE_METADATA.md"

REPO_BASE_URL = "https://github.com/seamusclawbot/antigravity-bridge"

# Map episode number -> (playbook_path, topic_playlist_or_None, extra_tags)
EPISODE_META: dict[str, tuple[str, str | None, str]] = {
    "00": ("docs/QUICKSTART.md", "All Playlists (Series Opener)", "antigravity bridge, google antigravity, near ai, ai coding, llm routing, overview"),
    "01": ("docs/use-cases/11-onboarding-and-diagnostics.md", None, "antigravity setup, agy-bridge init, doctor, context budget, python stdlib"),
    "02": ("docs/use-cases/01-nearai-models-and-routing.md", None, "near ai, llm catalog, open weight models, qwen, deepseek, glm, frontier models"),
    "03": ("docs/use-cases/01-nearai-models-and-routing.md", None, "antigravity ide, antigravity cli, desktop app, isolated session, profiles"),
    "04": ("docs/use-cases/01-nearai-models-and-routing.md", None, "multi-agent, gemini orchestrator, subagents, claude, deepseek, delegation"),
    "05": ("docs/use-cases/01-nearai-models-and-routing.md", None, "llm benchmark, model recommendation, reasoning_effort, gateway proxy"),
    "06": ("docs/use-cases/03-multi-model-council.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "code review, multi-model council, git diff review, adversarial review"),
    "07": ("docs/use-cases/04-breaking-debugging-loops.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "ai debugging, second opinion, regression tests, multi-model workflow"),
    "08": ("docs/use-cases/05-quotas-and-outages.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "llm failover, circuit breaker, rate limits, api outage, fallback"),
    "09": ("docs/use-cases/06-local-and-lan-models.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "ollama, mlx, lm studio, llama-server, local llm, lan inference"),
    "10": ("docs/use-cases/09-external-subscriptions-and-dlp.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "openai codex, claude code, grok xai, openrouter, cli bridge"),
    "11": ("docs/use-cases/09-external-subscriptions-and-dlp.md", "Private AI, Two-Layer DLP, TEE Attestation & E2EE", "dlp, secret scanning, privacy filter, prompt security, llm security"),
    "12": ("docs/use-cases/07-private-routing-attestation-e2ee.md", "Private AI, Two-Layer DLP, TEE Attestation & E2EE", "private ai, tee routing, abliterated llm, defensive security, qwen"),
    "13": ("docs/use-cases/07-private-routing-attestation-e2ee.md", "Private AI, Two-Layer DLP, TEE Attestation & E2EE", "tee attestation, intel tdx, nvidia confidential computing, e2ee, security"),
    "14": ("docs/use-cases/08-private-non-chat-utilities.md", "Private AI, Two-Layer DLP, TEE Attestation & E2EE", "private vision, semantic code search, sqlite vectors, whisper transcription"),
    "15": ("docs/use-cases/10-budget-and-ledger.md", None, "ai cost optimization, token usage ledger, local llm savings, budget routing"),
    "16": ("docs/use-cases/02-colab-hugging-face-lab.md", "Google Colab GPUs & Hugging Face Lab", "google colab gpu, hugging face, vllm, llama-server, serve llm"),
    "17": ("docs/use-cases/02-colab-hugging-face-lab.md", "Google Colab GPUs & Hugging Face Lab", "vram calculator, hugging face fit, colab t4, colab l4, a100"),
    "18": ("docs/use-cases/02-colab-hugging-face-lab.md", "Google Colab GPUs & Hugging Face Lab", "llm quantization, gguf, imatrix, llama.cpp, mlx, apple silicon, edge ai"),
    "19": ("docs/use-cases/02-colab-hugging-face-lab.md", "Google Colab GPUs & Hugging Face Lab", "lora fine-tuning, peft, trl, colab gpu, dataset hygiene, sft"),
    "20": ("docs/use-cases/02-colab-hugging-face-lab.md", "Google Colab GPUs & Hugging Face Lab", "google colab gpu, pytorch, cuda, monte carlo simulation, scientific computing"),
    "21": ("docs/use-cases/12-outbound-mcp-server.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "mcp server, model context protocol, cursor, zed, claude code, codex"),
    "22": ("docs/use-cases/11-onboarding-and-diagnostics.md", None, "llm diagnostics, tool calling probe, smoke test, systems test"),
    "23": ("docs/use-cases/10-budget-and-ledger.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "quota monitoring, spend cap, spendfuse, token ledger, worktree spend, budget"),
    "24": ("docs/use-cases/13-swarm-and-virtual-router.md", "Local LLMs, Multi-Model Review & Peer Subscriptions", "swarm, multi-agent, doctor swarm, colab lease, ack json, artifact sink"),
    "25": ("docs/use-cases/13-swarm-and-virtual-router.md", "Private AI, Two-Layer DLP, TEE Attestation & E2EE", "virtual router, multi-provider ai, swarm tee, ollama, trust policy, spendfuse"),
    "26": (
        "docs/use-cases/14-lightweight-side-pane-ui.md",
        "Local LLMs, Multi-Model Review & Peer Subscriptions",
        "antigravity bridge, agy-bridge-ui, Antigravity IDE, Antigravity Desktop App, AI code review, model council, usage ledger, quota, SpendFuse",
    ),
    "27": (
        "docs/use-cases/10-budget-and-ledger.md",
        "Local LLMs, Multi-Model Review & Peer Subscriptions",
        "antigravity mobile, remote control, spendfuse, hard spend cap, grok xai, dlp",
    ),
    "28": (
        "docs/use-cases/16-privacy-preserving-delegation.md",
        "Private AI, Two-Layer DLP, TEE Attestation & E2EE",
        "privacy explain, data flow inspector, zero echo dlp, fresh context, delegation receipt, tee",
    ),
    "29": (
        "docs/use-cases/17-scheduled-watchdogs-and-model-drift.md",
        "Local LLMs, Multi-Model Review & Peer Subscriptions",
        "enterprise gateway, model drift, watchdog, desktop sidecar, gemini peer, statusline",
    ),
    "30": (
        "docs/use-cases/06-local-and-lan-models.md",
        "Local LLMs, Multi-Model Review & Peer Subscriptions",
        "offline llm, gemma 4, litert-lm, embeddinggemma, local semantic search, apple silicon",
    ),
    "31": (
        "docs/use-cases/18-empirical-cross-provider-benchmarking.md",
        "Google Colab GPUs & Hugging Face Lab",
        "colab hosted, kaggle gpu, model graduation, llm evals, opentelemetry, cloud harbor, nvidia nim",
    ),
    "32": (
        "CHANGELOG.md",
        "Release Roundups & Project History",
        "compat snapshot, jules migration, firebase studio, async batch, cloud run gpu, a2a, mcp auth, confidential space, intel trust authority, spendfuse, statusline",
    ),
    "33": (
        "docs/QUICKSTART.md",
        "Release Roundups & Project History",
        "pypi, agy-bridge, supply chain security, slsa, pep 740, oidc trusted publishing, nvidia nim, nemotron 3.5, ttft, sev-snp, github actions",
    ),
}


def _fmt_mmss(total_seconds: float) -> str:
    sec = max(0, int(round(total_seconds)))
    return f"{sec // 60}:{sec % 60:02d}"


def build_metadata_markdown() -> str:
    manifests = sorted(SERIES_DIR.glob("[0-9][0-9]-*/render_manifest.json"))
    last_ep = str(len(manifests) - 1).zfill(2) if manifests else "00"
    lines: list[str] = [
        "# Antigravity Bridge — YouTube Upload Metadata, Tags & Chapters",
        "",
        "> Auto-generated from `docs/youtube-series/*/render_manifest.json` by "
        "`docs/youtube-series/scripts/export_youtube_metadata.py`.",
        "",
        f"- **Episodes:** {len(manifests)} (`00`–`{last_ep}`)",
        f"- **Repository:** {REPO_BASE_URL}",
        f"- **3-Minute Quick Start:** {REPO_BASE_URL}/blob/main/docs/QUICKSTART.md",
        f"- **Video Guide by Task:** {REPO_BASE_URL}/blob/main/docs/videos/README.md",
        "- **Channel Branding Guide:** [`CHANNEL_BRANDING.md`](CHANNEL_BRANDING.md)",
        "",
        "---",
        "",
    ]

    for manifest_path in manifests:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        ep_num = str(data["episodeNumber"]).zfill(2)
        title = data["title"]
        if ep_num == "00":
            title = "What Is Antigravity Bridge? — Original Overview"
        subtitle = data.get("subtitle", "")
        fps = float(data.get("fps", 30) or 30)
        total_frames = int(data.get("totalDurationInFrames", 0))
        duration_str = _fmt_mmss(total_frames / fps)
        slug = manifest_path.parent.name
        mp4_name = f"ep{slug}.mp4"
        thumb_name = f"ep{slug}.png"
        playbook_rel, topic_playlist, tags = EPISODE_META.get(
            ep_num, ("docs/USE_CASE_MATRIX.md", None, "antigravity bridge, google antigravity")
        )
        playbook_url = f"{REPO_BASE_URL}/blob/main/{playbook_rel}"
        playlists = f"Antigravity Bridge — Complete {len(manifests)}-Episode Guide"
        if topic_playlist:
            playlists += f" + {topic_playlist}"

        lines.append(f"## Episode {ep_num} — {title}")
        lines.append("")
        lines.append(f"- **Video File:** `renders/{mp4_name}` (`{duration_str}`)")
        lines.append(f"- **Thumbnail File:** `renders/thumbnails/{thumb_name}` (`1280×720`)")
        lines.append(f"- **Playlists:** {playlists}")
        upload_title = title if ep_num in {"00", "26"} else f"Antigravity Bridge Ep {ep_num}: {title}"
        pin = f"Full CLI commands, prompts, and trust-boundary notes for Episode {ep_num}: {playbook_url}"
        links = [f"Playbook & CLI reference: {playbook_url}"]
        if ep_num == "26":
            subtitle = "Which models should review this change, and what have I spent? Open Bridge Assistant in Antigravity Desktop App or IDE, choose reviewers, inspect attached context and check recorded usage. See what gateway evidence can establish before you send."
            pin = f"Try changing one reviewer after Attach. Clear and reattach, then check the pill before sending. Which pair would you choose? {playbook_url}"
            links = [
                f"UC14 · Install and open the Assistant: {playbook_url}",
                f"Bridge installation: {REPO_BASE_URL}#60-second-quick-start",
            ]
        lines.append(f"- **YouTube Title:** `{upload_title}`")
        lines.append(f"- **Tags:** `{tags}`")
        lines.append(f"- **Pinned Comment:** `{pin}`")
        lines.extend(["", "```text", subtitle, "", *links])
        lines.append(f"3-Minute Quick Start: {REPO_BASE_URL}/blob/main/docs/QUICKSTART.md")
        lines.append(f"Workflows & Video Guide: {REPO_BASE_URL}/blob/main/docs/videos/README.md")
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
        if int(ep_num) >= 27:
            lines.append(
                "Disclaimer: Antigravity Bridge (agy-bridge) is an independent, unofficial, "
                "MIT-licensed community project and is not affiliated with, endorsed by, "
                "or sponsored by Google LLC, NEAR AI, or other third-party providers."
            )
        else:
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
