# Antigravity Bridge — YouTube Channel Setup & Branding Kit

> **YouTube Studio:** `https://studio.youtube.com/channel/UCyFxxVD-p82WPIpWLJ_de_w/editing/profile`  
> **Channel Handle:** `@antigravity-bridge`  
> **Generated Visuals (local, gitignored):**
> - Avatar (`800×800`): `docs/youtube-series/renders/branding/channel-avatar-800x800.png`
> - Banner (`2560×1440`, safe-zone centered): `docs/youtube-series/renders/branding/channel-banner-2560x1440.png`
> - GitHub Social Preview (`1280×640`): `docs/youtube-series/renders/branding/github-social-preview-1280x640.png`
> - 26 Episode Thumbnails (`1280×720`): `docs/youtube-series/renders/thumbnails/ep00..ep25-*.png`  
> *(Regenerate anytime via `python3 docs/youtube-series/scripts/generate_branding_assets.py`.)*

---

## 1. Channel Profile (`Customization → Profile`)

- **Name:** `Antigravity Bridge`
- **Handle:** `@antigravity-bridge` *(fallback if taken: `@agy-bridge` or `@seamusclawbot`)*
- **Picture:** Upload `docs/youtube-series/renders/branding/channel-avatar-800x800.png`
- **Banner image:** Upload `docs/youtube-series/renders/branding/channel-banner-2560x1440.png`

### Channel Description (Copy-Paste)

```text
Keep your IDE. Choose your intelligence. Control your costs.

Antigravity Bridge (agy-bridge) is an open-source, zero-dependency Python bridge that connects Google Antigravity (CLI, IDE & Desktop App) with NEAR AI Cloud (including TEE-classified, open-weight, abliterated, and frontier models), local/LAN servers (Ollama, MLX, LM Studio, llama-server), Google Colab GPUs & Hugging Face, Codex CLI, Claude Code, Grok (xAI), Two-Layer DLP, and stdio MCP.

Every video in the 26-episode developer series pairs plain-English Antigravity prompts with a permanent GitHub Use-Case Playbook (commands, trust boundaries, and cost accounting).

Start here:
• GitHub Repository (MIT): https://github.com/seamusclawbot/antigravity-bridge
• Living Use-Case Matrix & 13 Playbooks: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/USE_CASE_MATRIX.md

Disclaimer: Antigravity Bridge is an independent, unofficial, MIT-licensed community project and is not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI.
```

### Channel Links (`Customization → Profile → Links`)

| Link Title | URL |
| :--- | :--- |
| `GitHub Repository` | `https://github.com/seamusclawbot/antigravity-bridge` |
| `13 Use-Case Playbooks` | `https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/USE_CASE_MATRIX.md` |
| `User Guide` | `https://github.com/seamusclawbot/antigravity-bridge/blob/main/UserGuide.md` |

---

## 2. One-Time Channel Verification & Upload Defaults

1. **Feature Eligibility (`Settings → Channel → Feature eligibility`):**
   - Complete **Intermediate features** (phone verification) **before uploading** — this unlocks **custom `1280×720` thumbnails** and higher daily upload limits.
2. **Upload Defaults (`Settings → Upload defaults`):**
   - **Visibility:** `Unlisted` *(switch to `Public` after all 23 URLs are synced into GitHub)*
   - **Category:** `Science & Technology`
   - **Video language:** `English (United States)`
   - **Audience:** `No, set this channel as not made for kids`
   - **Default Tags:**
     ```text
     antigravity bridge, agy-bridge, google antigravity, near ai, ai coding, llm routing, local llm, ollama, google colab gpu, hugging face, mcp server, confidential computing, python
     ```
3. **Channel Homepage (`Customization → Home tab`):**
   - **Channel trailer for people who haven't subscribed:** `Episode 00 — What Is Antigravity Bridge?`
   - **Featured video for returning subscribers:** `Episode 00` (or `Episode 16 — Browse Hugging Face & Run Any Model on a Colab GPU`)
   - **Featured sections:**
     1. Single Playlist: `Antigravity Bridge — Complete 26-Episode Guide`
     2. Single Playlist: `Google Colab GPUs & Hugging Face Lab`
     3. Single Playlist: `Private AI, Two-Layer DLP & TEE Attestation`

---

## 3. Playlists to Create

| Playlist Title | Episodes | Notes |
| :--- | :--- | :--- |
| **Antigravity Bridge — Complete 26-Episode Guide** | `00` → `25` (in order) | Enable **"Set as official series for this playlist"** in Playlist Settings |
| **Google Colab GPUs & Hugging Face Lab** | `00`, `16`, `17`, `18`, `19`, `20` | Great standalone shareable arc for HF/Colab users |
| **Private AI, Two-Layer DLP, TEE Attestation & E2EE** | `00`, `11`, `12`, `13`, `14` | Security & privacy-focused viewers |
| **Local LLMs, Multi-Model Review & Peer Subscriptions** | `00`, `06`, `07`, `08`, `09`, `10`, `21` | Everyday multi-model coding workflows |

---

## 4. Upload & Two-Way Linking Checklist

1. Upload `docs/youtube-series/renders/ep00..ep22-*.mp4` in batches of 5–10 as **`Unlisted`** using titles, descriptions, chapters, and tags from [`YOUTUBE_METADATA.md`](YOUTUBE_METADATA.md).
2. Attach each episode's matching thumbnail from `docs/youtube-series/renders/thumbnails/epXX-*.png`.
3. Add each video to the **Complete 26-Episode Guide** playlist (and its topic playlist).
4. Copy the playlist URL and the 23 `https://youtu.be/...` URLs into `docs/youtube-series/published_urls.json` (see `published_urls.example.json`).
5. Run:
   ```bash
   python3 docs/youtube-series/scripts/sync_youtube_urls.py --urls docs/youtube-series/published_urls.json
   ./.venv/bin/pytest -q
   ```
6. Commit & push the updated GitHub docs, set the GitHub repo website to the playlist URL, upload `github-social-preview-1280x640.png` under GitHub *Settings → General → Social preview*, tag/publish `v2.1.0`, and flip all 23 videos from `Unlisted` → `Public`.
