# Antigravity Bridge — YouTube Channel Setup & Branding Kit

> **YouTube Studio:** `https://studio.youtube.com/channel/UCyFxxVD-p82WPIpWLJ_de_w/editing/profile`  
> **Channel Handle:** `@antigravity-bridge`  
> **Generated Visuals (local, gitignored):**
> - Avatar (`800×800`): `docs/youtube-series/renders/branding/channel-avatar-800x800.png`
> - Banner (`2560×1440`, safe-zone centered): `docs/youtube-series/renders/branding/channel-banner-2560x1440.png`
> - GitHub Social Preview (`1280×640`): `docs/youtube-series/renders/branding/github-social-preview-1280x640.png`
> - 34 episode thumbnails (`1280×720`) for Ep 00–33 in `docs/youtube-series/renders/thumbnails/`
> - The banner and GitHub social preview read **Developer Walkthrough Series** and omit episode and use-case counts.
> *(Regenerate anytime via `python3 docs/youtube-series/scripts/generate_branding_assets.py`.)*

---

## 1. Channel Profile (`Customization → Profile`)

- **Name:** `Antigravity Bridge`
- **Handle:** `@antigravity-bridge` *(fallback if taken: `@agy-bridge` or `@seamusclawbot`)*
- **Picture:** Upload `docs/youtube-series/renders/branding/channel-avatar-800x800.png`
- **Banner image:** Upload `docs/youtube-series/renders/branding/channel-banner-2560x1440.png`

### Channel Description (Copy-Paste)

```text
Unlock more models, specialist agents, multi-provider teams, and GPU workflows inside Google Antigravity.

Antigravity Bridge (agy-bridge) extends Google Antigravity (CLI, IDE & Desktop App) so you can keep Gemini in charge while delegating to specialist agents (NEAR AI, Codex, Claude Code, Grok), connect local Ollama/MLX/LiteRT servers, run multi-model code reviews and /swarm teams with hard spend caps, and use Google Colab or Cloud GPUs.

Start here:
• 3-Minute Quick Start: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/QUICKSTART.md
• Video Guide by Outcome: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/videos/README.md
• 6 Core Workflows: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/workflows/README.md
• GitHub Repository (MIT): https://github.com/seamusclawbot/antigravity-bridge

Disclaimer: Antigravity Bridge is an independent, unofficial, MIT-licensed community project and is not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI.
```

### Channel Links (`Customization → Profile → Links`)

| Link Title | URL |
| :--- | :--- |
| `3-Minute Quick Start` | `https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/QUICKSTART.md` |
| `6 Core Workflows` | `https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/workflows/README.md` |
| `Video Guide by Task` | `https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/videos/README.md` |
| `GitHub Repository` | `https://github.com/seamusclawbot/antigravity-bridge` |

---

## 2. One-Time Channel Verification & Upload Defaults

1. **Feature Eligibility (`Settings → Channel → Feature eligibility`):**
   - Complete **Intermediate features** (phone verification) **before uploading** — this unlocks **custom `1280×720` thumbnails** and higher daily upload limits.
2. **Upload Defaults (`Settings → Upload defaults`):**
   - **Visibility** — Keep Ep 00–25 public. Upload Ep 26 as `Unlisted` for review.
   - **Category:** `Science & Technology`
   - **Video language:** `English (United States)`
   - **Audience:** `No, set this channel as not made for kids`
   - **Default Tags:**
     ```text
     antigravity bridge, agy-bridge, google antigravity, near ai, ai coding, llm routing, local llm, ollama, google colab gpu, hugging face, mcp server, confidential computing, python
     ```
3. **Channel Homepage (`Customization → Home tab`):**
   - **Channel trailer for people who haven't subscribed:** `Episode 00 — What Is Antigravity Bridge? — Original Overview`
   - **Featured video for returning subscribers:** `Episode 00` (or `Episode 16 — Browse Hugging Face & Run Any Model on a Colab GPU`)
   - **Featured sections:**
     1. Single Playlist: `Antigravity Bridge — Complete 34-Episode Guide`
     2. Single Playlist: `Google Colab GPUs & Hugging Face Lab`
     3. Single Playlist: `Private AI, Two-Layer DLP & TEE Attestation`

---

## 3. Playlists to Create

| Playlist Title | Episodes | Notes |
| :--- | :--- | :--- |
| **Start Using Antigravity Bridge** | Anchor Demos 1–3, `00`, `03`, `09`, `04` | Primary entry playlist for new Antigravity users |
| **Local Models, Specialists & Subscriptions** | `04`, `07`, `08`, `09`, `10`, `21`, `30` | Ollama/MLX/LAN, Codex, Claude Code, Grok & MCP |
| **Multi-Model Reviews, `/swarm` Teams & Side-Pane UI** | `06`, `24`, `25`, `26`, `29` | Council diff reviews, `/swarm` routing & Assistant UI |
| **Google Colab GPUs & Hugging Face Lab** | `16`, `17`, `18`, `19`, `20`, `31` | HF model fit, live serving, GGUF shrinking, LoRA & evals |
| **Privacy, Two-Layer DLP, Spend Caps & TEEs** | `11`, `12`, `13`, `14`, `15`, `23`, `27`, `28` | Data-flow inspection, DLP, SpendFuse & attestation limits |
| **Antigravity Bridge — Complete 34-Episode Archive** | `00` → `33` (in order; `32`–`33` are Release Roundups) | Clean 3-sentence description linking to `docs/QUICKSTART.md` and `docs/videos/README.md` |

### Main Playlist Description (`PLJzVZZT1DsoQ` — Copy-Paste After Pushing `main`)

```text
Walkthroughs for Antigravity Bridge (agy-bridge) — unlock local Ollama/MLX models, specialist agent delegation alongside Gemini (NEAR AI, Codex, Claude Code, Grok), multi-provider code reviews, /swarm teams, Colab GPUs, and hard spend caps in Google Antigravity.

• 3-Minute Quick Start (pip install agy-bridge): https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/QUICKSTART.md
• Browse Videos by Task: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/videos/README.md
• 6 Core Workflows: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/workflows/README.md
```

---

## 4. Upload & Two-Way Linking Checklist

1. For v2.3.0, upload only `docs/youtube-series/renders/ep26-lightweight-side-pane-ui.mp4` as **Unlisted**. Use [the exported metadata](YOUTUBE_METADATA.md) and verify chapters against the final cut. Preserve the recordings and URLs for Ep 00–25.
2. Attach `renders/thumbnails/ep26-lightweight-side-pane-ui.png` and review playback and captions.
3. After approval, make Ep 26 **Public** and add it to the Complete 27-Episode Guide and the Local LLMs playlist.
4. Keep the playlist and all 27 public video URLs in the private local URL file. See [the example](published_urls.example.json) for its format.
5. Run:
   ```bash
   python3 docs/youtube-series/scripts/sync_youtube_urls.py --urls docs/youtube-series/published_urls.json
   ./.venv/bin/pytest -q
   ```
6. Review the synced links before publishing the docs for v2.3.0. Keep the playlist as the repository website and upload the evergreen banner and GitHub social preview.
