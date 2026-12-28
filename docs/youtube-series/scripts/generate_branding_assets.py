#!/usr/bin/env python3
"""Generate YouTube channel branding, GitHub social card, and episode thumbnails.

Uses stdlib Python + local Google Chrome headless screenshots to render crisp,
theme-matched PNGs into gitignored `docs/youtube-series/renders/branding/` and
`docs/youtube-series/renders/thumbnails/`.
"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

SERIES_DIR = Path(__file__).resolve().parents[1]
RENDERS_DIR = SERIES_DIR / "renders"
BRANDING_DIR = RENDERS_DIR / "branding"
THUMBS_DIR = RENDERS_DIR / "thumbnails"

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
]

# Category badge + accent color per episode (matches Remotion studio theme.ts)
EPISODE_THEME: dict[str, tuple[str, str]] = {
    "00": ("SERIES OVERVIEW", "#7aa2f7"),
    "01": ("FIRST SETUP", "#73daca"),
    "02": ("NEAR AI CATALOG", "#7aa2f7"),
    "03": ("CLI · IDE · APP", "#7aa2f7"),
    "04": ("SPECIALIST AGENTS", "#bb9af7"),
    "05": ("BENCHMARKS", "#7aa2f7"),
    "06": ("MULTI-MODEL REVIEW", "#bb9af7"),
    "07": ("DEBUGGING LOOPS", "#bb9af7"),
    "08": ("FAILOVER & QUOTAS", "#e0af68"),
    "09": ("LOCAL & LAN LLMS", "#9ece6a"),
    "10": ("PEER SUBSCRIPTIONS", "#7dcfff"),
    "11": ("TWO-LAYER DLP", "#e0af68"),
    "12": ("PRIVATE TEE ROUTING", "#73daca"),
    "13": ("ATTESTATION & E2EE", "#73daca"),
    "14": ("PRIVATE UTILITIES", "#73daca"),
    "15": ("BUDGET & LEDGER", "#9ece6a"),
    "16": ("COLAB GPU · HF SERVE", "#e0af68"),
    "17": ("COLAB GPU · FIT & RUN", "#e0af68"),
    "18": ("COLAB GPU · SHRINK", "#e0af68"),
    "19": ("COLAB GPU · LORA", "#e0af68"),
    "20": ("COLAB GPU · COMPUTE", "#e0af68"),
    "21": ("OUTBOUND MCP SERVER", "#7dcfff"),
    "22": ("PROBES & TESTS", "#7aa2f7"),
    "23": ("QUOTAS & SPEND CAP", "#9ece6a"),
    "24": ("SWARM COLLABORATION", "#bb9af7"),
    "26": ("YOUR AI TEAM, ONE PANE", "#73daca"),
    "25": ("VIRTUAL ROUTER", "#7dcfff"),
    "27": ("MOBILE · CAPS · GROK", "#9ece6a"),
    "28": ("DATA HOPS & PRIVACY", "#73daca"),
    "29": ("TEAMS & WATCHDOGS", "#bb9af7"),
    "30": ("OFFLINE GEMMA 4", "#9ece6a"),
    "31": ("GRADUATE & EVALS", "#e0af68"),
    "32": ("v2.7–v2.8 RELEASE", "#73daca"),
    "33": ("v2.8.2–v2.8.5 RELEASE", "#73daca"),
}

COMMON_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: #0f111a;
  color: #e6edf7;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Segoe UI", Roboto, sans-serif;
  -webkit-font-smoothing: antialiased;
}
.grid-bg {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(122, 162, 247, 0.05) 1px, transparent 1px),
    linear-gradient(90deg, rgba(122, 162, 247, 0.05) 1px, transparent 1px);
  background-size: 48px 48px;
}
"""

LOGO_SVG = """
<svg viewBox="0 0 120 120" fill="none" xmlns="http://www.w3.org/2000/svg" width="100%" height="100%">
  <defs>
    <linearGradient id="g1" x1="12" y1="12" x2="108" y2="108" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#7aa2f7"/>
      <stop offset="55%" stop-color="#73daca"/>
      <stop offset="100%" stop-color="#bb9af7"/>
    </linearGradient>
  </defs>
  <rect x="6" y="6" width="108" height="108" rx="26" fill="#161926" stroke="url(#g1)" stroke-width="5"/>
  <path d="M26 78 C40 38, 80 38, 94 78" stroke="url(#g1)" stroke-width="7" stroke-linecap="round"/>
  <line x1="24" y1="78" x2="96" y2="78" stroke="#7aa2f7" stroke-width="5" stroke-linecap="round"/>
  <line x1="44" y1="53" x2="44" y2="78" stroke="#73daca" stroke-width="4" stroke-linecap="round"/>
  <line x1="60" y1="48" x2="60" y2="78" stroke="#73daca" stroke-width="4" stroke-linecap="round"/>
  <line x1="76" y1="53" x2="76" y2="78" stroke="#73daca" stroke-width="4" stroke-linecap="round"/>
  <circle cx="26" cy="78" r="6" fill="#7aa2f7"/>
  <circle cx="60" cy="44" r="7" fill="#73daca"/>
  <circle cx="94" cy="78" r="6" fill="#bb9af7"/>
</svg>
"""


def find_chrome() -> str:
    for cand in CHROME_CANDIDATES:
        if Path(cand).exists():
            return cand
        resolved = shutil.which(cand)
        if resolved:
            return resolved
    raise RuntimeError("Google Chrome / Chromium not found.")


def render_html_to_png(chrome: str, html_text: str, out_path: Path, width: int, height: int) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html_text)
        tmp_path = Path(tmp.name)
    try:
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={width},{height}",
            f"--screenshot={out_path}",
            tmp_path.as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        tmp_path.unlink(missing_ok=True)


def avatar_html() -> str:
    return f"""<!doctype html><html><head><style>{COMMON_CSS}
    body {{
      display: flex; align-items: center; justify-content: center; position: relative;
      background: radial-gradient(circle at 30% 25%, #1d2744 0%, #0f111a 70%);
    }}
    .wrap {{
      position: relative; z-index: 2; display: flex; flex-direction: column;
      align-items: center; gap: 28px;
    }}
    .logo {{ width: 420px; height: 420px; filter: drop-shadow(0 24px 48px rgba(0,0,0,0.55)); }}
    .label {{
      font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 56px; font-weight: 800; letter-spacing: 0.08em; color: #e6edf7;
    }}
    .label span {{ color: #73daca; }}
    </style></head><body>
    <div class="grid-bg"></div>
    <div class="wrap">
      <div class="logo">{LOGO_SVG}</div>
      <div class="label">agy<span>-bridge</span></div>
    </div></body></html>"""


def banner_html() -> str:
    # 2560x1440 YouTube banner; all critical content inside centered 1546x423 safe zone
    return f"""<!doctype html><html><head><style>{COMMON_CSS}
    body {{
      position: relative; display: flex; align-items: center; justify-content: center;
      background:
        radial-gradient(ellipse at 25% 50%, rgba(122,162,247,0.22) 0%, transparent 55%),
        radial-gradient(ellipse at 78% 50%, rgba(115,218,202,0.18) 0%, transparent 55%),
        #0f111a;
    }}
    .safe {{
      position: relative; z-index: 2; width: 1460px; height: 380px;
      display: flex; align-items: center; justify-content: space-between; gap: 48px;
      padding: 0 36px;
    }}
    .left {{ display: flex; align-items: center; gap: 38px; }}
    .logo {{ width: 190px; height: 190px; flex-shrink: 0; }}
    .title {{ font-size: 86px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.04; }}
    .title span {{ color: #73daca; }}
    .sub {{ font-size: 32px; color: #9aa5ce; margin-top: 14px; font-weight: 500; }}
    .pills {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 22px; }}
    .pill {{
      font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 20px; font-weight: 700; padding: 8px 16px; border-radius: 999px;
      background: #161926; border: 1.5px solid #3d59a1; color: #7dcfff;
    }}
    .right {{
      text-align: right; font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      color: #9aa5ce; font-size: 22px; line-height: 1.7; flex-shrink: 0;
    }}
    .right .repo {{ color: #73daca; font-weight: 700; font-size: 24px; }}
    </style></head><body>
    <div class="grid-bg"></div>
    <div class="safe">
      <div class="left">
        <div class="logo">{LOGO_SVG}</div>
        <div>
          <div class="title">Antigravity <span>Bridge</span></div>
          <div class="sub">Keep your IDE. Choose your intelligence. Control your costs.</div>
          <div class="pills">
            <span class="pill">NEAR AI &amp; TEE</span>
            <span class="pill">Colab GPUs</span>
            <span class="pill">Local LLMs</span>
            <span class="pill">Multi-Model Council</span>
            <span class="pill">MCP</span>
          </div>
        </div>
      </div>
      <div class="right">
        <div class="repo">seamusclawbot/antigravity-bridge</div>
        <div>Developer Walkthrough Series</div>
        <div>MIT Open Source · Stdlib Python</div>
      </div>
    </div></body></html>"""


def social_preview_html() -> str:
    # 1280x640 GitHub Social Preview
    return f"""<!doctype html><html><head><style>{COMMON_CSS}
    body {{
      position: relative; padding: 64px 76px; display: flex; flex-direction: column;
      justify-content: space-between;
      background:
        radial-gradient(circle at 85% 20%, rgba(115,218,202,0.18) 0%, transparent 48%),
        radial-gradient(circle at 15% 85%, rgba(122,162,247,0.18) 0%, transparent 48%),
        #0f111a;
    }}
    .top {{ position: relative; z-index: 2; display: flex; align-items: center; gap: 24px; }}
    .logo {{ width: 88px; height: 88px; }}
    .brand {{ font-size: 32px; font-weight: 800; letter-spacing: -0.01em; }}
    .brand span {{ color: #73daca; }}
    .ver {{
      margin-left: auto; font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 22px; font-weight: 700; padding: 10px 20px; border-radius: 999px;
      background: #161926; border: 1.5px solid #3d59a1; color: #73daca;
    }}
    .hero {{ position: relative; z-index: 2; }}
    .hero h1 {{ font-size: 62px; font-weight: 800; line-height: 1.08; letter-spacing: -0.025em; max-width: 1050px; }}
    .hero h1 em {{ font-style: normal; color: #7aa2f7; }}
    .hero p {{ font-size: 26px; color: #9aa5ce; margin-top: 20px; max-width: 1020px; line-height: 1.38; }}
    .footer {{
      position: relative; z-index: 2; display: flex; align-items: center; justify-content: space-between; gap: 16px;
      border-top: 1.5px solid #2a3048; padding-top: 22px;
      font-family: "JetBrains Mono", "SF Mono", Menlo, monospace; font-size: 16px; color: #9aa5ce;
      white-space: nowrap;
    }}
    .chips {{ display: flex; gap: 10px; flex-shrink: 0; }}
    .chip {{ color: #7dcfff; background: #161926; border: 1px solid #2a3048; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
    </style></head><body>
    <div class="grid-bg"></div>
    <div class="top">
      <div class="logo">{LOGO_SVG}</div>
      <div class="brand">Antigravity <span>Bridge</span></div>
      <div class="ver">MIT</div>
    </div>
    <div class="hero">
      <h1>Keep your IDE. <em>Choose your intelligence.</em> Control your costs.</h1>
      <p>Bridge Google Antigravity (CLI, IDE &amp; App) with NEAR AI TEE/frontier models, local/LAN servers, Google Colab GPUs, Codex, Claude Code, Grok, and stdio MCP.</p>
    </div>
    <div class="footer">
      <div class="chips">
        <span class="chip">Pure Python Stdlib</span>
        <span class="chip">Use-Case Playbooks</span>
        <span class="chip">Developer Walkthrough Series</span>
      </div>
      <div>github.com/seamusclawbot/antigravity-bridge</div>
    </div></body></html>"""


def episode_thumbnail_html(ep_num: str, title: str, subtitle: str, duration: str) -> str:
    if not ep_num.isdigit() or not (0 <= int(ep_num) <= 99):
        raise ValueError(f"Invalid episode number: {ep_num!r}")
    badge, accent = EPISODE_THEME.get(ep_num, ("WALKTHROUGH", "#7aa2f7"))
    safe_ep = html.escape(ep_num)
    safe_dur = html.escape(duration)
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    title_size = "62px" if len(title) <= 44 else ("54px" if len(title) <= 58 else "48px")
    return f"""<!doctype html><html><head><style>{COMMON_CSS}
    body {{
      position: relative; padding: 54px 66px; display: flex; flex-direction: column;
      justify-content: space-between;
      background:
        radial-gradient(circle at 88% 18%, {accent}2e 0%, transparent 48%),
        radial-gradient(circle at 12% 90%, rgba(122,162,247,0.16) 0%, transparent 45%),
        #0f111a;
    }}
    .accent-bar {{
      position: absolute; left: 0; top: 0; bottom: 0; width: 12px; background: {accent};
    }}
    .top {{
      position: relative; z-index: 2; display: flex; align-items: center; gap: 18px;
    }}
    .ep-pill {{
      font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 26px; font-weight: 800; padding: 10px 22px; border-radius: 12px;
      background: {accent}; color: #0f111a; letter-spacing: 0.04em;
    }}
    .cat-pill {{
      font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 22px; font-weight: 700; padding: 10px 20px; border-radius: 12px;
      background: #161926; border: 2px solid {accent}88; color: {accent};
      letter-spacing: 0.05em;
    }}
    .dur {{
      margin-left: auto; font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 22px; font-weight: 700; color: #9aa5ce;
      background: #161926; border: 1.5px solid #2a3048; padding: 10px 18px; border-radius: 10px;
    }}
    .mid {{
      position: relative; z-index: 2; display: flex; flex-direction: column; gap: 22px;
      max-width: 1120px;
    }}
    h1 {{
      font-size: {title_size}; font-weight: 800; line-height: 1.1;
      letter-spacing: -0.025em; color: #e6edf7;
    }}
    .sub {{
      font-size: 27px; color: #9aa5ce; line-height: 1.35; max-width: 1040px;
    }}
    .bot {{
      position: relative; z-index: 2; display: flex; align-items: center; justify-content: space-between;
      border-top: 1.5px solid #2a3048; padding-top: 22px;
    }}
    .brand-row {{ display: flex; align-items: center; gap: 16px; }}
    .logo {{ width: 52px; height: 52px; }}
    .brand {{ font-size: 26px; font-weight: 800; color: #e6edf7; }}
    .brand span {{ color: #73daca; }}
    .url {{
      font-family: "JetBrains Mono", "SF Mono", Menlo, monospace;
      font-size: 21px; color: #7aa2f7;
    }}
    </style></head><body>
    <div class="grid-bg"></div>
    <div class="accent-bar"></div>
    <div class="top">
      <div class="ep-pill">EP {safe_ep}</div>
      <div class="cat-pill">{badge}</div>
      <div class="dur">{safe_dur}</div>
    </div>
    <div class="mid">
      <h1>{safe_title}</h1>
      <div class="sub">{safe_sub}</div>
    </div>
    <div class="bot">
      <div class="brand-row">
        <div class="logo">{LOGO_SVG}</div>
        <div class="brand">Antigravity <span>Bridge</span></div>
      </div>
      <div class="url">github.com/seamusclawbot/antigravity-bridge</div>
    </div></body></html>"""


def main() -> int:
    chrome = find_chrome()
    BRANDING_DIR.mkdir(parents=True, exist_ok=True)
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)

    render_html_to_png(chrome, avatar_html(), BRANDING_DIR / "channel-avatar-800x800.png", 800, 800)
    render_html_to_png(chrome, banner_html(), BRANDING_DIR / "channel-banner-2560x1440.png", 2560, 1440)
    render_html_to_png(
        chrome, social_preview_html(), BRANDING_DIR / "github-social-preview-1280x640.png", 1280, 640
    )
    print("Generated 3 branding assets in", BRANDING_DIR)

    manifests = sorted(SERIES_DIR.glob("[0-9][0-9]-*/render_manifest.json"))
    for manifest_path in manifests:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        ep_num = str(data["episodeNumber"]).zfill(2)
        fps = float(data.get("fps", 30) or 30)
        sec = max(0, int(round(int(data.get("totalDurationInFrames", 0)) / fps)))
        dur = f"{sec // 60}:{sec % 60:02d}"
        slug = manifest_path.parent.name
        out_png = THUMBS_DIR / f"ep{slug}.png"
        render_html_to_png(
            chrome,
            episode_thumbnail_html(ep_num, data["title"], data.get("subtitle", ""), dur),
            out_png,
            1280,
            720,
        )
    print(f"Generated {len(manifests)} episode thumbnails in {THUMBS_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
