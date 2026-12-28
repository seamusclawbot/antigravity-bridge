#!/usr/bin/env python3
"""Synthesize scene narration MP3s via Google Cloud TTS and emit render_manifest.json."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

PRONUNCIATION_MAP: list[tuple[str, str]] = [
    (r"\bv2\.8\.5\b", "version two point eight point five"),
    (r"\bv2\.8\.4\b", "version two point eight point four"),
    (r"\bv2\.8\.3\b", "version two point eight point three"),
    (r"\bv2\.8\.2\b", "version two point eight point two"),
    (r"\bv2\.8\.1\b", "version two point eight point one"),
    (r"\bNemotron 3\.5\b", "nemotron three point five"),
    (r"\bPEP 740\b", "pep seven forty"),
    (r"\bHTTP 410 Gone\b", "H T T P four ten gone"),
    (r"\bHTTP 410\b", "H T T P four ten"),
    (r"\b410 Gone\b", "four ten gone"),
    (r"\bSHA256SUMS\.txt\b", "S H A two fifty six sums dot text"),
    (r"\b--no-isolation\b", "dash dash no isolation"),
    (r"\bSEV-SNP\b", "S E V S N P"),
    (r"\bPyPI\b", "pie P eye"),
    (r"\bSLSA\b", "salsa"),
    (r"\bTTFT\b", "T T F T"),
    (r"\bANSI\b", "an-see"),
    (r"\bSHAs\b", "shahs"),
    (r"\bDependabot\b", "depend-a-bot"),
    (r"\bv2\.7\.1\b", "version two point seven point one"),
    (r"\bv2\.8\.0\b", "version two point eight point zero"),
    (r"\bv2\.7\.0\b", "version two point seven point zero"),
    (r"\bv2\.8\b", "version two point eight"),
    (r"\bv2\.7\b", "version two point seven"),
    (r"\bPython 3\.10\b", "Python three point ten"),
    (r"\bgcp-cs\b", "G C P C S"),
    (r"\bpro-exec\b", "pro exec"),
    (r"\bstatusline\b", "status line"),
    (r"\b0o600\b", "octal six hundred"),
    (r"\bA2A\b", "A to A"),
    (r"\bH100\b", "H one hundred"),
    (r"\bIDs\b", "I D’s"),
    (r"\bHTTP 400\b", "H T T P four hundred"),
    (r"\breturn 401 or 403\b", "return four oh one or four oh three"),
    (r"\bnon-TEE\b", "non T E E"),
    (r"\bADK\b", "A D K"),
    (r"\bSDK\b", "S D K"),
    (r"\bOIDC\b", "O I D C"),
    (r"\bEAT\b", "E A T"),
    (r"\bJWKS\b", "J W K S"),
    (r"\bJWT\b", "J W T"),
    (r"\bITA\b", "I T A"),
    (r"\bTDX\b", "T D X"),
    (r"\bIAM\b", "I A M"),
    (r"\bUSD\b", "U S D"),
    (r"\bUI\b", "U I"),
    (r"\bHTTP\b", "H T T P"),
    (r"\battest ita\b", "attest I T A"),
    (r"\bagy-bridge\b", "A G Y bridge"),
    (r"\bnearai_agy\.py\b", "near A I A G Y dot py"),
    (r"\bnearai-agy\b", "near A I A G Y"),
    (r"\bnearai\b", "near A I"),
    (r"\bagy\b", "A G Y"),
    (r"\bvLLM\b", "V L L M"),
    (r"\bllama-server\b", "llama server"),
    (r"\bllama\.cpp\b", "llama C P P"),
    (r"\bGGUF\b", "G G U F"),
    (r"\bimatrix\b", "eye matrix"),
    (r"\bcloudflared\b", "cloud flare D"),
    (r"\bTEE\b", "T E E"),
    (r"\bTEEs\b", "T E Es"),
    (r"\bCUDA\b", "kooda"),
    (r"\bJSONL\b", "JSON L"),
    (r"\bVRAM\b", "V RAM"),
    (r"\bCLI\b", "C L I"),
    (r"\bIDE\b", "I D E"),
    (r"\bAPI\b", "A P I"),
    (r"\bHTTPS\b", "H T T P S"),
    (r"\bMCP\b", "M C P"),
    (r"\bDLP\b", "D L P"),
    (r"\bE2EE\b", "E 2 E E"),
    (r"\bOAuth\b", "O Auth"),
    (r"\bErrNoMessagesFit\b", "Error No Messages Fit"),
    (r"\bGatewayProxy\b", "Gateway Proxy"),
    (r"\b--max-minutes\b", "dash dash max minutes"),
    (r"\b--allow-lan\b", "dash dash allow LAN"),
    (r"\b--context\b", "dash dash context"),
    (r"\bsync-settings\b", "sync settings"),
    (r"\breasoning_effort\b", "reasoning effort"),
    (r"\bjson_schema\b", "JSON schema"),
    (r"\balgo_math\b", "algo math"),
    (r"\bflash_lite\b", "flash lite"),
    (r"\bAST\b", "A S T"),
    (r"\bSSE\b", "S S E"),
    (r"\b5xx\b", "5 X X"),
    (r"\bGLM\b", "G L M"),
    (r"\bQwen2\.5-7B-Instruct\b", "Qwen 2.5 7 B Instruct"),
    (r"\bQwen2\.5-1\.5B-Instruct\b", "Qwen 2.5 1.5 B Instruct"),
    (r"\bfinetune-hf\b", "fine tune H F"),
    (r"\bshrink-hf\b", "shrink H F"),
    (r"\bscript-hf\b", "script H F"),
    (r"\blist-hf\b", "list H F"),
    (r"\bcolab-hf\b", "colab H F"),
    (r"\ballow-lan\b", "allow LAN"),
    (r"/content/dataset\.jsonl", "slash content slash dataset dot JSON L"),
    (r"\bMLX\b", "M L X"),
    (r"\bPEFT\b", "P E F T"),
    (r"\bTRL\b", "T R L"),
    (r"\bFP16\b", "F P 16"),
    (r"\bQ4_K_M\b", "Q 4 K M"),
    (r"\bQ3_K_S\b", "Q 3 K S"),
    (r"\bQ8_0\b", "Q 8 zero"),
    (r"\bQ2_K\b", "Q 2 K"),
    (r"\bGiB\b", "gibibytes"),
    (r"\bKV\b", "K V"),
    (r"\blocal-model run\b", "local model run"),
    (r"\bcolab serve\b", "colab serve"),
    (r"\bWebRTC\b", "web R T C"),
    (r"\bxAI\b", "X A I"),
    (r"\bgrok-imagine\b", "grock imagine"),
    (r"\bGrok\b", "grock"),
    (r"\bSpendFuse\b", "spend fuse"),
    (r"\biPadOS\b", "eye pad O S"),
    (r"\biOS\b", "eye O S"),
    (r"\bSHA-256\b", "S H A two fifty six"),
    (r"\bNEAR AI\b", "near A I"),
    (r"\bgenai\b", "gen A I"),
    (r"\bOpenAI\b", "open A I"),
    (r"\bcolab fit\b", "co lab fit"),
    (r"\bColab\b", "co lab"),
    (r"\bEmbeddingGemma 2\b", "embedding gemma two"),
    (r"\bGemma 4\b", "gemma four"),
    (r"\bSQLite\b", "sequel lite"),
    (r"\bLiteRT-LM\b", "Lite R T L M"),
    (r"\bLiteRT LM\b", "Lite R T L M"),
    (r"\bLiteRT\b", "Lite R T"),
    (r"\blitert\b", "lite R T"),
    (r"\bTensorRT\b", "tensor R T"),
    (r"\bRTX\b", "R T X"),
    (r"\bOpenVINO\b", "open vino"),
    (r"\bWAV\b", "wave"),
    (r"\bOpenTelemetry\b", "open telemetry"),
    (r"\bexport-harbor\b", "export harbor"),
    (r"\bNVIDIA\b", "en-vid-ee-ah"),
    (r"\bNIM\b", "N I M"),
    (r"\bGPU\b", "G P U"),
    (r"\bTPU\b", "T P U"),
    (r"\bACP\b", "A C P"),
    (r"\bANE\b", "A N E"),
    (r"\bNPU\b", "N P U"),
    (r"\bRPM\b", "R P M"),
]


def normalize_for_tts(text: str) -> str:
    out = text.strip()
    for pattern, repl in PRONUNCIATION_MAP:
        out = re.sub(pattern, repl, out)
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect refused ({code})", headers, fp)


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect)
_MAX_TTS_RESPONSE_BYTES = 16 * 1024 * 1024
_SCENE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def get_access_token() -> str:
    return subprocess.check_output(
        ["gcloud", "auth", "print-access-token"], text=True
    ).strip()


def synthesize_mp3(
    text: str,
    *,
    token: str,
    project_id: str,
    voice_name: str,
    speaking_rate: float | None = None,
) -> bytes:
    audio_cfg: dict[str, object] = {"audioEncoding": "MP3"}
    if speaking_rate is not None and "Chirp3-HD" not in voice_name:
        audio_cfg["speakingRate"] = speaking_rate

    payload = {
        "input": {"text": text},
        "voice": {"languageCode": "en-US", "name": voice_name},
        "audioConfig": audio_cfg,
    }
    req = urllib.request.Request(
        "https://texttospeech.googleapis.com/v1/text:synthesize",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "x-goog-user-project": project_id,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=30) as resp:
            raw = resp.read(_MAX_TTS_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_TTS_RESPONSE_BYTES:
                raise RuntimeError("Cloud TTS response exceeded 16 MiB limit")
            data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"Cloud TTS HTTP {exc.code}: {body[:400]}") from exc
    return base64.b64decode(data["audioContent"])


def measure_duration_sec(mp3_path: Path) -> float:
    out = subprocess.check_output(["/usr/bin/afinfo", str(mp3_path)], text=True)
    m = re.search(r"estimated duration:\s*([0-9.]+)\s*sec", out)
    if not m:
        raise RuntimeError(f"Could not parse duration from afinfo for {mp3_path}:\n{out}")
    return float(m.group(1))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("episode_dir", help="Path to episode dir containing storyboard.json")
    ap.add_argument(
        "--project",
        default=os.environ.get("GCP_TTS_PROJECT", ""),
        help="GCP billing project ID for Cloud TTS (or set GCP_TTS_PROJECT).",
    )
    ap.add_argument("--voice", default="en-US-Chirp3-HD-Charon")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--pad-frames", type=int, default=24)
    ap.add_argument("--rate", type=float, default=None)
    args = ap.parse_args()

    ep_dir = Path(args.episode_dir).resolve()
    sb_path = ep_dir / "storyboard.json"
    if not sb_path.is_file():
        print(f"Missing {sb_path}", file=sys.stderr)
        return 1

    if not args.project.strip():
        print("Missing --project (or GCP_TTS_PROJECT environment variable).", file=sys.stderr)
        return 2

    storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
    seen_ids: set[str] = set()
    for scene in storyboard.get("scenes", []):
        sid = str(scene.get("id") or "")
        if not _SCENE_ID_RE.match(sid) or ".." in sid or sid in seen_ids:
            print(f"Invalid or duplicate scene id: {sid!r}", file=sys.stderr)
            return 2
        seen_ids.add(sid)
    series_root = ep_dir.parent
    ep_slug = ep_dir.name
    audio_dir = series_root / "audio" / ep_slug
    public_audio_dir = series_root / "studio" / "public" / "audio" / ep_slug
    audio_dir.mkdir(parents=True, exist_ok=True)
    public_audio_dir.mkdir(parents=True, exist_ok=True)

    token = get_access_token()
    manifest_scenes = []
    total_frames = 0

    for idx, scene in enumerate(storyboard["scenes"], start=1):
        sid = scene["id"]
        spoken = normalize_for_tts(scene["narration"])
        mp3_bytes = synthesize_mp3(
            spoken,
            token=token,
            project_id=args.project,
            voice_name=args.voice,
            speaking_rate=args.rate,
        )
        mp3_path = audio_dir / f"{sid}.mp3"
        mp3_path.write_bytes(mp3_bytes)
        public_mp3 = public_audio_dir / f"{sid}.mp3"
        shutil.copy2(mp3_path, public_mp3)

        dur_sec = measure_duration_sec(mp3_path)
        frames = max(args.fps * 3, int(round(dur_sec * args.fps)) + args.pad_frames)
        total_frames += frames

        manifest_scenes.append(
            {
                "id": sid,
                "chapter": scene["chapter"],
                "type": scene["type"],
                "heading": scene["heading"],
                "subheading": scene.get("subheading", ""),
                "narration": scene["narration"],
                "audioFile": f"audio/{ep_slug}/{sid}.mp3",
                "durationSec": round(dur_sec, 3),
                "durationInFrames": frames,
                "visual": scene["visual"],
            }
        )
        print(f"[{idx}/{len(storyboard['scenes'])}] {sid}: {dur_sec:.2f}s ({frames} frames)")

    manifest = {
        "episodeNumber": storyboard["episodeNumber"],
        "title": storyboard["title"],
        "subtitle": storyboard["subtitle"],
        "seriesName": storyboard["seriesName"],
        "repoUrl": storyboard["repoUrl"],
        "fps": args.fps,
        "width": 1920,
        "height": 1080,
        "totalDurationInFrames": total_frames,
        "scenes": manifest_scenes,
    }
    manifest_path = ep_dir / "render_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {manifest_path} — total {total_frames / args.fps:.2f}s ({total_frames} frames @ {args.fps}fps)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
