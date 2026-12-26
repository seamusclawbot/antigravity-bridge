"""Offline v2.8.2 regression tests."""
from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agy_bridge.attestation import evidence
from agy_bridge.core import ledger
from agy_bridge.core.router import compile_router_profile
from agy_bridge.peers import local


class DogfoodingTests(unittest.TestCase):
    def test_silicon(self):
        for system, device, expected in [
            ("darwin", True, False), ("linux", False, False),
            ("linux", True, True), ("win32", True, False),
        ]:
            with (
                self.subTest(system=system, device=device),
                patch.object(local.sys, "platform", system),
                patch.object(local.platform, "machine", return_value="x86_64"),
                patch.object(local.shutil, "which", return_value=None),
                patch.object(Path, "iterdir", return_value=[Path("/dev/accel/accel0")] if device else []),
            ):
                result = local.detect_local_accelerators()
                flags = {a["id"]: a["detected"] for a in result["accelerators"]}
                self.assertIs(flags["intel-npu"], expected)
                self.assertEqual(result["recommended_targets"], ["intel-npu" if expected else "m90n-edge"])
        with patch.object(Path, "iterdir", side_effect=[FileNotFoundError(), [Path("device")]]):
            self.assertTrue(local._has_linux_intel_npu_device())
        with patch.object(Path, "iterdir", side_effect=PermissionError()):
            self.assertFalse(local._has_linux_intel_npu_device())

    def ledger_output(self, **options):
        stream = io.StringIO()
        with redirect_stdout(stream):
            self.assertEqual(ledger.cmd_ledger(SimpleNamespace(**options)), 0)
        return stream.getvalue()

    def test_ledger(self):
        base = dict(model="alpha", peer="local", worktree="main", prompt_tokens=123, completion_tokens=45)
        values = [0, "10.9", 50, True, False, -0.1, "NaN", "inf", "bad", None, []]
        rows = [dict(base, ttft_ms=v) for v in values] + [dict(model="other", peer="nim")]
        with tempfile.TemporaryDirectory() as tmp, patch.object(ledger, "LEDGER_PATH", Path(tmp) / "log"):
            ledger.LEDGER_PATH.write_text("".join(json.dumps(r) + "\n" for r in rows))
            entries = ledger.load_ledger_entries()
            self.assertEqual([e["ttft_ms"] for e in entries if "ttft_ms" in e], [0, 10, 50])
            summary = ledger.summarize_ledger(entries)
            payload = json.loads(self.ledger_output(json_out=True))
            self.assertEqual(payload["entries"], entries)
            for key, value in summary.items():
                self.assertEqual(payload[key], value)
            for group in (summary, summary["by_model"]["alpha"], summary["by_peer"]["local"],
                          summary["by_worktree"]["main"]):
                self.assertEqual(group["ttft_samples"], 3)
                self.assertEqual(group["ttft_ms_mean"], 20.0)
                self.assertEqual(group["ttft_ms_p50"], 10)
                self.assertEqual(group["ttft_ms_p95"], 50)
            for group in (summary["by_model"]["other"], summary["by_peer"]["nim"],
                          summary["by_worktree"]["unattributed"]):
                self.assertEqual(group["ttft_samples"], 0)
                for suffix in ("mean", "p50", "p95"):
                    self.assertIsNone(group["ttft_ms_" + suffix])

            def color(value):
                return f"\033[1m{value}\033[0m"

            with patch.object(ledger, "bold", color), patch.object(ledger, "green", color):
                for mode in ({}, {"by_peer": True}, {"by_worktree": True}):
                    out = re.sub(r"\x1b\[\d+m", "", self.ledger_output(**mode))
                    self.assertIn("latency (TTFT)     : p50=10ms  p95=50ms  mean=20.0ms (n=3)", out)
                    lines = out.splitlines()
                    i = next(i for i, line in enumerate(lines) if "p50 TTFT" in line)
                    header, row, empty, total = lines[i], lines[i+2], lines[i+3], lines[i+5]
                    self.assertEqual(empty[header.index("p50 TTFT")], "-")
                    for title, value in [("Prompt Tok", "1353"), ("Comp Tok", "495"),
                                         ("p50 TTFT", "10ms"), ("Total Spend", "$0.000000")]:
                        for line in (row, total):
                            self.assertTrue(line.startswith(value, header.index(title)), line)
                    if mode:
                        for line in (row, total):
                            self.assertTrue(line.startswith("$", header.index("Est. Savings")))

    def test_snp(self):
        model = {"model": "m", "sev_snp_report": b"report"}
        report = {"gateway_attestation": {"snp_report": "report"}, "model_attestations": [model]}
        item = evidence.parse_model_attestations([model])["items"][0]
        self.assertEqual(item["cpu_tee_type"], "amd_sev_snp")
        self.assertEqual(item["quote"], "present")
        self.assertEqual(item["sev_snp_quote"], "present")
        for subset in (report, {"model_attestations": [model]}, {"gateway_attestation": report["gateway_attestation"]}):
            summary = evidence.build_verification_summary({"report": subset})
            self.assertEqual(summary["sev_snp_evidence"], "present_unverified")
            self.assertEqual(summary["overall"], "unverified")
            if "gateway_attestation" in subset:
                self.assertEqual(summary["gateway_cpu_tee_type"], "amd_sev_snp")
                self.assertEqual(summary["gateway_quote"], "present_unverified")
        crypto = evidence._verify_collected_crypto(report, "nonce", False)
        self.assertEqual(crypto["model_quote_verifications"][0]["model"], "m")
        for result in (crypto["gateway_quote_verification"], crypto["model_quote_verifications"][0]["result"]):
            self.assertEqual(result["status"], "unsupported_verifier")
            self.assertIs(result["verified"], False)
            self.assertEqual(result["tee_type"], "amd_sev_snp")
        summary = evidence.build_verification_summary({"report": report, **crypto})
        self.assertEqual(summary["gateway_quote"], "unsupported_verifier")
        self.assertEqual(summary["overall"], "unverified")

    def test_mixed_and_invalid(self):
        mixed_hint = {"tdx_quote": "quote", "cpu_tee": " SEV-SNP "}
        det_hint = evidence._detect_cpu_tee_evidence(mixed_hint)
        self.assertEqual(det_hint["cpu_tee_type"], "mixed")
        self.assertFalse(det_hint["amd_sev_snp"])
        self.assertTrue(det_hint["amd_sev_snp_hint"])
        mixed_quotes = {"tdx_quote": "quote", "snp_report": "report"}
        det_quotes = evidence._detect_cpu_tee_evidence(mixed_quotes)
        self.assertEqual(det_quotes["cpu_tee_type"], "mixed")
        self.assertTrue(det_quotes["intel_tdx"])
        self.assertTrue(det_quotes["amd_sev_snp"])
        hint_only = {"tee_type": "AMD_SEV_SNP"}
        det_only = evidence._detect_cpu_tee_evidence(hint_only)
        self.assertFalse(det_only["amd_sev_snp"])
        self.assertTrue(det_only["amd_sev_snp_hint"])
        self.assertEqual(det_only["cpu_tee_type"], "none")
        hint_item = evidence.parse_model_attestations([hint_only])["items"][0]
        self.assertEqual(hint_item["quote"], "absent")
        self.assertEqual(hint_item["sev_snp_quote"], "absent")
        hint_crypto = evidence._verify_collected_crypto(
            {"gateway_attestation": hint_only}, "nonce", False
        )
        self.assertNotIn("gateway_quote_verification", hint_crypto)
        for value in ("", "  ", [], ["bad"], {}, b"", True, None):
            bad = {"intel_quote": value, "sev_quote": value, "tee_type": value}
            items = evidence.parse_model_attestations([bad, "invalid"])["items"]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["cpu_tee_type"], "none")
            self.assertEqual(items[0]["quote"], "absent")
            self.assertEqual(items[0]["sev_snp_quote"], "absent")

    def test_nim(self):
        raw = (_SRC.parent / "profiles/nim.json").read_bytes()
        self.assertEqual(raw, (_SRC / "agy_bridge/data/profiles/nim.json").read_bytes())
        profile = json.loads(raw)
        self.assertEqual((profile["schema_version"], profile["kind"]), (1, "router"))
        env = {"NVIDIA_API_KEY": "dummy", "NEAR_AI_KEY": "dummy"}
        compiled = compile_router_profile(profile, offline=True, env=env)
        self.assertFalse(compiled.attestation_required)
        self.assertEqual(compiled.default_model, "nim/nemotron-super")
        table = compiled.route_table
        self.assertEqual(table.targets["nim"].api_key_env, "NVIDIA_API_KEY")
        self.assertEqual(table.targets["nim"].api_key, env["NVIDIA_API_KEY"])
        self.assertEqual(set(table.active_routes), {"nim/nemotron-super", "nim/nemotron-lightning"})
        primary = table.active_routes["nim/nemotron-super"]
        lightning = table.active_routes["nim/nemotron-lightning"]
        self.assertEqual(primary.physical_model_id, "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.assertEqual(lightning.physical_model_id, "nvidia/nemotron-3.5-lightning-30b-a3b")
        self.assertEqual(primary.fallback_models, ("nim/nemotron-lightning",))
        self.assertEqual(lightning.fallback_models, ())
        self.assertEqual(profile["tiers"], {
            "pro": "nim/nemotron-super",
            "flash": "nim/nemotron-lightning",
            "flash_lite": "nim/nemotron-lightning",
        })
        for route in table.active_routes.values():
            self.assertEqual(route.effective_trust, "external")
            self.assertEqual(route.policy, "general")
            self.assertFalse(route.e2ee)
            self.assertFalse(route.free)
        profile["upstreams"]["nearai"] = {"preset": "nearai"}
        profile["routes"].append(dict(
            profile["routes"][0], virtual_model_id="tee/qwen", upstream="nearai",
            physical_model_id="Qwen/Qwen3.8-27B", policy="tee_required",
            fallback_models=[compiled.default_model],
        ))
        with self.assertRaisesRegex(ValueError, "Disallowed fallback"):
            compile_router_profile(profile, offline=True, env=env)
