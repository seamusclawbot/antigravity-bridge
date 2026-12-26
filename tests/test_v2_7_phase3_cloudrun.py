"""Offline mock-CLI and mock-HTTP tests for v2.7 Phase 3 (`agy-bridge cloudrun`)."""
from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.peers import cloudrun as cr

SYNTH_PROJECT = "example-bridge-proj"
SYNTH_MODEL = "Qwen/Qwen2.5-7B-Instruct"
SYNTH_SERVICE = "agy-vllm-qwen-test"
SYNTH_REGION = "us-central1"
SYNTH_URL = "https://agy-vllm-qwen-test-abc123-uc.a.run.app"


def _synthetic_id_token() -> str:
    # Constructed dynamically so secret-hygiene regexes never match literal JWT shapes.
    return "syn" + "_oidc_" + "idtoken_" + ("x9Y8z7" * 4)


def _synthetic_hf_token() -> str:
    return "hf" + "_" + ("AbCdEf123456" * 3)


class _RecordingCliRunner:
    def __init__(self, responses: list[tuple[int, str, str]]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[list[str], float]] = []

    def __call__(self, argv: list[str], timeout: float) -> tuple[int, str, str]:
        self.calls.append((list(argv), timeout))
        if not self.responses:
            raise AssertionError(f"Unexpected CLI invocation: {argv}")
        return self.responses.pop(0)


class _RecordingHttpTransport:
    def __init__(self, responses: list[tuple[int, dict | bytes]]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, str], bytes | None, float]] = []

    def __call__(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, bytes]:
        self.calls.append((method, url, dict(headers), body, timeout))
        if not self.responses:
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")
        status, payload = self.responses.pop(0)
        if isinstance(payload, bytes):
            return status, payload
        return status, json.dumps(payload).encode("utf-8")


class TestV27Phase3CloudRun(unittest.TestCase):
    def test_plan_offline_invariants_and_0600_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "plan.json"
            with mock.patch("subprocess.run", side_effect=AssertionError("plan must not call subprocess")):
                plan = cr.build_cloudrun_plan(
                    project=SYNTH_PROJECT,
                    model_id=SYNTH_MODEL,
                    service_name=SYNTH_SERVICE,
                    region=SYNTH_REGION,
                    hf_secret="hf-token:latest",
                    tool_call_parser="hermes",
                    out_path=out_file,
                )

            self.assertTrue(plan["dry_run"])
            self.assertEqual(plan["resources_created"], 0)
            self.assertTrue(plan["iam_auth_required"])
            self.assertTrue(plan["scale_to_zero"])
            self.assertEqual(plan["pricing_status"], "unknown")
            self.assertFalse(plan["spend_fuse_enforced"])
            self.assertEqual(plan["trust"]["execution_location"], "external")
            self.assertEqual(plan["trust"]["eligibility"], "ineligible")
            self.assertEqual(plan["trust"]["attestation"], "unchecked")
            self.assertIn("--no-allow-unauthenticated", plan["gcloud_deploy_argv"])
            self.assertIn("--no-gpu-zonal-redundancy", plan["gcloud_deploy_argv"])
            self.assertIn(
                "--startup-probe=tcpSocket.port=8000,initialDelaySeconds=15,periodSeconds=10,timeoutSeconds=5,failureThreshold=58",
                plan["gcloud_deploy_argv"],
            )
            default_args = next(a for a in plan["gcloud_deploy_argv"] if a.startswith("--args="))
            self.assertNotIn("--enforce-eager", default_args)
            self.assertIn("--quiet", plan["gcloud_deploy_argv"])
            self.assertIn("--quiet", plan["gcloud_status_argv"])
            self.assertIn("--min-instances=0", plan["gcloud_deploy_argv"])
            self.assertIn("--max-instances=1", plan["gcloud_deploy_argv"])
            self.assertIn("--set-secrets=HF_TOKEN=hf-token:latest", plan["gcloud_deploy_argv"])
            self.assertIn(cr.NON_TEE_CLOUDRUN_DISCLOSURE, plan["warnings"])
            self.assertIn(cr.MAX_INSTANCES_WARNING, plan["warnings"])
            self.assertEqual(len(plan["plan_sha256"]), 64)
            self.assertEqual(stat.S_IMODE(os.lstat(out_file).st_mode), 0o600)
            loaded = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["plan_sha256"], plan["plan_sha256"])

            # Non-zero min_instances disables scale_to_zero and adds billing warning.
            warm = cr.build_cloudrun_plan(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                min_instances=1,
                max_instances=2,
                region="northamerica-northeast2",
                gpu_zonal_redundancy=True,
                max_model_len=4096,
                startup_timeout_seconds=900,
                enforce_eager=True,
            )
            self.assertIn("--gpu-zonal-redundancy", warm["gcloud_deploy_argv"])
            self.assertIn(
                "--startup-probe=tcpSocket.port=8000,initialDelaySeconds=15,periodSeconds=10,timeoutSeconds=5,failureThreshold=88",
                warm["gcloud_deploy_argv"],
            )
            args_flag = next(a for a in warm["gcloud_deploy_argv"] if a.startswith("--args="))
            self.assertIn("--max-model-len,4096", args_flag)
            self.assertIn("--enforce-eager", args_flag)
            self.assertFalse(warm["scale_to_zero"])
            self.assertTrue(any("CONTINUOUS BILLING" in w for w in warm["warnings"]))
            self.assertTrue(any("REGION ADVISORY" in w for w in warm["warnings"]))

    def test_account_validation_and_runtime_forwarding_without_persistence(self) -> None:
        acct = "ops@example.invalid"
        self.assertEqual(cr.validate_gcp_account(acct), acct)
        for bad in ("not-an-email", "a@b", "ops@example.invalid;rm", "ops@ex ample.invalid"):
            with self.subTest(bad_account=bad):
                with self.assertRaises(ValueError):
                    cr.validate_gcp_account(bad)

        token = _synthetic_id_token()
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_dir = td / "state"
            plan_path = td / "plan.json"
            cr.build_cloudrun_plan(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                service_name=SYNTH_SERVICE,
                max_model_len=4096,
                out_path=plan_path,
            )
            self.assertNotIn(acct, plan_path.read_text(encoding="utf-8"))

            deploy_runner = _RecordingCliRunner([(0, json.dumps({"status": {"url": SYNTH_URL}}), "")])
            cr.deploy_cloudrun(
                plan_path=plan_path,
                account=acct,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=deploy_runner,
            )
            self.assertIn(f"--account={acct}", deploy_runner.calls[0][0])

            status_runner = _RecordingCliRunner([(0, json.dumps({"status": {"url": SYNTH_URL}}), "")])
            cr.status_cloudrun(service_name=SYNTH_SERVICE, account=acct, state_dir=state_dir, cli_runner=status_runner)
            self.assertIn(f"--account={acct}", status_runner.calls[0][0])
            self.assertIn("--quiet", status_runner.calls[0][0])

            probe_runner = _RecordingCliRunner([(0, token + "\n", "")])
            cr.probe_cloudrun(
                service_name=SYNTH_SERVICE,
                account=acct,
                register=True,
                state_dir=state_dir,
                cli_runner=probe_runner,
                http_transport=_RecordingHttpTransport([
                    (403, b""),
                    (200, {"data": [{"id": SYNTH_MODEL}]}),
                    (200, {"choices": [{"message": {"content": "OK"}}]}),
                    (200, {"choices": [{"message": {"tool_calls": [{"function": {"name": "get_bridge_ping"}}]}}]}),
                ]),
            )
            self.assertIn(f"--account={acct}", probe_runner.calls[0][0])
            routes_text = (state_dir / "registered_routes.json").read_text(encoding="utf-8")
            self.assertNotIn(acct, routes_text)

            retire_runner = _RecordingCliRunner([
                (0, "", ""),
                (1, "", "NOT_FOUND"),
            ])
            res = cr.retire_cloudrun(
                service_name=SYNTH_SERVICE,
                account=acct,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=retire_runner,
            )
            self.assertTrue(res["verified_deleted"])
            self.assertIn(f"--account={acct}", retire_runner.calls[0][0])
            self.assertIn(f"--account={acct}", retire_runner.calls[1][0])
            self.assertIn("--quiet", retire_runner.calls[1][0])

    def test_plan_fail_closed_validation(self) -> None:
        with self.assertRaises(ValueError) as ctx_tee:
            cr.build_cloudrun_plan(project=SYNTH_PROJECT, model_id=SYNTH_MODEL, tee_only=True)
        self.assertIn("non-TEE", str(ctx_tee.exception))

        # Invalid service name, project, region, GPU, image, memory, scaling
        bad_cases = [
            dict(service_name="Bad_Upper"),
            dict(project="BAD_PROJ"),
            dict(region="invalid"),
            dict(gpu_type="unknown-gpu"),
            dict(image="vllm/vllm-openai:latest;rm"),
            dict(memory="8Gi"),
            dict(memory="999Gi"),
            dict(min_instances=3, max_instances=1),
            dict(hf_secret=_synthetic_hf_token()),
            dict(hf_secret="plain-no-version"),
            dict(tool_call_parser="bad;parser"),
            dict(startup_timeout_seconds=30),
            dict(startup_timeout_seconds=3600),
        ]
        for kwargs in bad_cases:
            with self.subTest(kwargs=kwargs):
                params = dict(project=SYNTH_PROJECT, model_id=SYNTH_MODEL)
                params.update(kwargs)
                with self.assertRaises(ValueError):
                    cr.build_cloudrun_plan(**params)

        # Non-.run.app URL validation failures
        for bad_url in (
            "http://agy-vllm-test.a.run.app",
            "https://example.com",
            "https://127.0.0.1",
            "https://run.app",
            "https://user:pass@agy-vllm-test.a.run.app",
            "https://agy-vllm-test.a.run.app#frag",
        ):
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(ValueError):
                    cr.validate_cloudrun_url(bad_url)

    def test_deploy_confirmation_and_tamper_and_symlink_protection(self) -> None:
        runner = _RecordingCliRunner([])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            plan_path = td / "plan.json"
            cr.build_cloudrun_plan(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                service_name=SYNTH_SERVICE,
                out_path=plan_path,
            )

            # Missing / mismatched confirmation makes zero CLI calls.
            for bad_confirm in (None, "", "wrong-service"):
                with self.assertRaises(ValueError):
                    cr.deploy_cloudrun(
                        plan_path=plan_path,
                        confirm_service=bad_confirm,
                        state_dir=td / "state",
                        cli_runner=runner,
                    )
            self.assertEqual(runner.calls, [])

            # Tampered max_instances fails SHA-256 integrity check.
            tampered = json.loads(plan_path.read_text(encoding="utf-8"))
            tampered["spec"]["max_instances"] = 10
            tampered_path = td / "tampered.json"
            tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx_hash:
                cr.deploy_cloudrun(
                    plan_path=tampered_path,
                    confirm_service=SYNTH_SERVICE,
                    state_dir=td / "state",
                    cli_runner=runner,
                )
            self.assertIn("plan_sha256", str(ctx_hash.exception))

            # Tampered iam_auth_required fails immediately.
            no_iam = json.loads(plan_path.read_text(encoding="utf-8"))
            no_iam["iam_auth_required"] = False
            no_iam_path = td / "no_iam.json"
            no_iam_path.write_text(json.dumps(no_iam), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx_iam:
                cr.deploy_cloudrun(
                    plan_path=no_iam_path,
                    confirm_service=SYNTH_SERVICE,
                    state_dir=td / "state",
                    cli_runner=runner,
                )
            self.assertIn("iam_auth_required", str(ctx_iam.exception))

            # Symlinked plan JSON rejected.
            sym_path = td / "plan_link.json"
            os.symlink(plan_path, sym_path)
            with self.assertRaises(ValueError):
                cr.deploy_cloudrun(
                    plan_path=sym_path,
                    confirm_service=SYNTH_SERVICE,
                    state_dir=td / "state",
                    cli_runner=runner,
                )
            self.assertEqual(runner.calls, [])

    def test_deploy_happy_path_writes_unregistered_0600_manifest(self) -> None:
        gcloud_resp = {
            "status": {
                "url": SYNTH_URL,
                "latestReadyRevisionName": f"{SYNTH_SERVICE}-00001-abc",
            }
        }
        runner = _RecordingCliRunner([(0, json.dumps(gcloud_resp), "")])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_dir = td / "state"
            plan_path = td / "plan.json"
            cr.build_cloudrun_plan(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                service_name=SYNTH_SERVICE,
                out_path=plan_path,
            )
            res = cr.deploy_cloudrun(
                plan_path=plan_path,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=runner,
            )
            self.assertEqual(len(runner.calls), 1)
            self.assertIn("--no-allow-unauthenticated", runner.calls[0][0])
            self.assertEqual(res["status"], "deployed")
            self.assertFalse(res["registered"])
            self.assertEqual(res["service_url"], SYNTH_URL)
            manifest_path = state_dir / f"{SYNTH_SERVICE}.json"
            self.assertTrue(manifest_path.is_file())
            self.assertEqual(stat.S_IMODE(os.lstat(manifest_path).st_mode), 0o600)
            self.assertFalse((state_dir / "registered_routes.json").exists())

    def test_probe_fails_closed_on_iam_negative_auth_200(self) -> None:
        transport = _RecordingHttpTransport([(200, {"data": [{"id": SYNTH_MODEL}]})])
        runner = _RecordingCliRunner([])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_dir = td / "state"
            profile_out = td / "route.json"
            # Seed deployed manifest.
            cr.deploy_cloudrun(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                service_name=SYNTH_SERVICE,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=_RecordingCliRunner([
                    (0, json.dumps({"status": {"url": SYNTH_URL}}), ""),
                ]),
            )
            res = cr.probe_cloudrun(
                service_name=SYNTH_SERVICE,
                register=True,
                profile_out=profile_out,
                state_dir=state_dir,
                cli_runner=runner,
                http_transport=transport,
            )
            # Only the single unauthenticated call happened; zero auth calls or token fetch.
            self.assertEqual(len(transport.calls), 1)
            self.assertNotIn("Authorization", transport.calls[0][2])
            self.assertEqual(runner.calls, [])
            self.assertFalse(res["iam_negative_auth_ok"])
            self.assertFalse(res["passed"])
            self.assertFalse(res["registered"])
            self.assertFalse((state_dir / "registered_routes.json").exists())
            self.assertFalse(profile_out.exists())
            manifest = json.loads((state_dir / f"{SYNTH_SERVICE}.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "probed_failed")
            self.assertFalse(manifest["registered"])

    def test_probe_withholds_registration_on_tool_call_failure(self) -> None:
        token = _synthetic_id_token()
        transport = _RecordingHttpTransport([
            (403, b"Forbidden"),
            (200, {"data": [{"id": SYNTH_MODEL}]}),
            (200, {"choices": [{"message": {"content": "OK"}}]}),
            (200, {"choices": [{"message": {"content": "no tool call here"}}]}),
        ])
        runner = _RecordingCliRunner([(0, token + "\n", "")])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_dir = td / "state"
            profile_out = td / "route.json"
            res = cr.probe_cloudrun(
                service_name=SYNTH_SERVICE,
                service_url=SYNTH_URL,
                model_id=SYNTH_MODEL,
                register=True,
                profile_out=profile_out,
                state_dir=state_dir,
                cli_runner=runner,
                http_transport=transport,
            )
            self.assertTrue(res["iam_negative_auth_ok"])
            self.assertTrue(res["models_ok"])
            self.assertTrue(res["chat_ok"])
            self.assertFalse(res["tool_calling_ok"])
            self.assertFalse(res["passed"])
            self.assertFalse(res["registered"])
            self.assertFalse((state_dir / "registered_routes.json").exists())
            self.assertFalse(profile_out.exists())
            self.assertNotIn(token, json.dumps(res))

    def test_probe_pass_registers_0600_route_and_scrubs_token(self) -> None:
        token = _synthetic_id_token()
        transport = _RecordingHttpTransport([
            (401, b"Unauthorized"),
            (200, {"data": [{"id": SYNTH_MODEL}]}),
            (200, {"choices": [{"message": {"content": "OK"}}]}),
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {"id": "call_1", "type": "function", "function": {"name": "get_bridge_ping", "arguments": "{}"}}
                                ]
                            }
                        }
                    ]
                },
            ),
        ])
        runner = _RecordingCliRunner([(0, token + "\n", "")])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_dir = td / "state"
            profile_out = td / "route.json"
            res = cr.probe_cloudrun(
                service_name=SYNTH_SERVICE,
                service_url=SYNTH_URL,
                model_id=SYNTH_MODEL,
                project=SYNTH_PROJECT,
                region=SYNTH_REGION,
                register=True,
                profile_out=profile_out,
                state_dir=state_dir,
                cli_runner=runner,
                http_transport=transport,
            )
            self.assertTrue(res["passed"])
            self.assertTrue(res["iam_negative_auth_ok"])
            self.assertTrue(res["tool_calling_ok"])
            self.assertTrue(res["registered"])
            self.assertIsNotNone(res["cold_start_ttft_ms"])
            self.assertGreaterEqual(res["cold_start_ttft_ms"], 0.0)
            self.assertNotIn("Authorization", transport.calls[0][2])
            self.assertEqual(transport.calls[1][2].get("Authorization"), f"Bearer {token}")

            routes_path = state_dir / "registered_routes.json"
            self.assertEqual(stat.S_IMODE(os.lstat(routes_path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.lstat(profile_out).st_mode), 0o600)
            self.assertNotIn(token, json.dumps(res))
            self.assertNotIn(token, routes_path.read_text(encoding="utf-8"))
            self.assertNotIn(token, profile_out.read_text(encoding="utf-8"))

            routes_doc = json.loads(routes_path.read_text(encoding="utf-8"))
            entry = routes_doc["routes"][SYNTH_SERVICE]
            self.assertEqual(entry["openai_base_url"], f"{SYNTH_URL}/v1")
            self.assertEqual(entry["pricing_status"], "unknown")
            self.assertFalse(entry["spend_fuse_enforced"])
            self.assertEqual(entry["trust"]["execution_location"], "external")

    def test_status_offline_live_and_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            # Empty list-all offline
            empty = cr.status_cloudrun(state_dir=state_dir)
            self.assertEqual(empty["count"], 0)

            cr.deploy_cloudrun(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                service_name=SYNTH_SERVICE,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=_RecordingCliRunner([
                    (0, json.dumps({"status": {"url": SYNTH_URL}}), ""),
                ]),
            )
            listed = cr.status_cloudrun(state_dir=state_dir)
            self.assertEqual(listed["count"], 1)
            offline_one = cr.status_cloudrun(service_name=SYNTH_SERVICE, offline=True, state_dir=state_dir)
            self.assertTrue(offline_one["offline"])
            self.assertTrue(offline_one["exists"])

            live_runner = _RecordingCliRunner([
                (
                    0,
                    json.dumps({
                        "status": {
                            "url": SYNTH_URL,
                            "latestReadyRevisionName": f"{SYNTH_SERVICE}-00002-xyz",
                            "conditions": [{"type": "Ready", "status": "True", "message": ""}],
                        }
                    }),
                    "",
                ),
                (1, "", "ERROR: (gcloud.run.services.describe) Cannot find service [missing]."),
            ])
            live_ok = cr.status_cloudrun(service_name=SYNTH_SERVICE, state_dir=state_dir, cli_runner=live_runner)
            self.assertTrue(live_ok["exists"])
            self.assertTrue(live_ok["ready"])
            self.assertEqual(live_ok["latest_revision"], f"{SYNTH_SERVICE}-00002-xyz")

            missing = cr.status_cloudrun(
                service_name="missing-svc",
                project=SYNTH_PROJECT,
                region=SYNTH_REGION,
                state_dir=state_dir,
                cli_runner=live_runner,
            )
            self.assertFalse(missing["exists"])
            self.assertEqual(missing["status"], "not_found")

    def test_retire_confirmation_unverified_and_verified_delete(self) -> None:
        token = _synthetic_id_token()
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            cr.deploy_cloudrun(
                project=SYNTH_PROJECT,
                model_id=SYNTH_MODEL,
                service_name=SYNTH_SERVICE,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=_RecordingCliRunner([
                    (0, json.dumps({"status": {"url": SYNTH_URL}}), ""),
                ]),
            )
            cr.probe_cloudrun(
                service_name=SYNTH_SERVICE,
                register=True,
                state_dir=state_dir,
                cli_runner=_RecordingCliRunner([(0, token, "")]),
                http_transport=_RecordingHttpTransport([
                    (403, b""),
                    (200, {"data": [{"id": SYNTH_MODEL}]}),
                    (200, {"choices": [{"message": {"content": "OK"}}]}),
                    (200, {"choices": [{"message": {"tool_calls": [{"function": {"name": "get_bridge_ping"}}]}}]}),
                ]),
            )

            # Missing/wrong confirmation makes zero CLI calls.
            no_calls = _RecordingCliRunner([])
            with self.assertRaises(ValueError):
                cr.retire_cloudrun(
                    service_name=SYNTH_SERVICE,
                    confirm_service="wrong-name",
                    state_dir=state_dir,
                    cli_runner=no_calls,
                )
            self.assertEqual(no_calls.calls, [])

            # Post-delete describe still returning exit 0 -> delete_unverified.
            still_alive = _RecordingCliRunner([
                (0, "", ""),
                (0, json.dumps({"status": {"url": SYNTH_URL}}), ""),
            ])
            unver = cr.retire_cloudrun(
                service_name=SYNTH_SERVICE,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=still_alive,
            )
            self.assertFalse(unver["verified_deleted"])
            self.assertEqual(unver["status"], "delete_unverified")

            # Post-delete describe returning NOT_FOUND -> verified retired + route removed.
            deleted = _RecordingCliRunner([
                (0, "", ""),
                (1, "", "NOT_FOUND: service not found"),
            ])
            done = cr.retire_cloudrun(
                service_name=SYNTH_SERVICE,
                confirm_service=SYNTH_SERVICE,
                state_dir=state_dir,
                cli_runner=deleted,
            )
            self.assertTrue(done["verified_deleted"])
            self.assertEqual(done["status"], "retired")
            self.assertTrue(done["route_removed"])
            routes_doc = json.loads((state_dir / "registered_routes.json").read_text(encoding="utf-8"))
            self.assertNotIn(SYNTH_SERVICE, routes_doc["routes"])
            manifest = json.loads((state_dir / f"{SYNTH_SERVICE}.json").read_text(encoding="utf-8"))
            self.assertEqual(stat.S_IMODE(os.lstat(state_dir / f"{SYNTH_SERVICE}.json").st_mode), 0o600)
            self.assertTrue(manifest["verified_deleted"])
            self.assertFalse(manifest["registered"])

    def test_cli_integration_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_dir = td / "state"
            plan_path = td / "plan.json"

            # Help
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main.main(["cloudrun"])
            self.assertEqual(rc, 0)
            self.assertIn("plan", buf.getvalue())

            # Plan JSON
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main.main([
                    "cloudrun", "plan",
                    "--project", SYNTH_PROJECT,
                    "--model", SYNTH_MODEL,
                    "--service", SYNTH_SERVICE,
                    "--out", str(plan_path),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["resources_created"], 0)
            self.assertTrue(plan_path.is_file())

            # Deploy without confirmation -> exit 2
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main.main([
                    "cloudrun", "deploy",
                    "--plan", str(plan_path),
                    "--state-dir", str(state_dir),
                    "--json",
                ])
            self.assertEqual(rc, 2)

            # Deploy mocked via patch -> status --offline -> probe fail (1) -> probe pass (0) -> retire no confirm (2)
            with mock.patch.object(
                cr,
                "_default_cli_runner",
                side_effect=_RecordingCliRunner([(0, json.dumps({"status": {"url": SYNTH_URL}}), "")]),
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main.main([
                        "cloudrun", "deploy",
                        "--plan", str(plan_path),
                        "--confirm-service", SYNTH_SERVICE,
                        "--state-dir", str(state_dir),
                        "--json",
                    ])
                self.assertEqual(rc, 0)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main.main([
                    "cloudrun", "status",
                    "--service", SYNTH_SERVICE,
                    "--offline",
                    "--state-dir", str(state_dir),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["service_name"], SYNTH_SERVICE)

            with mock.patch.object(
                cr,
                "_default_http_transport",
                side_effect=_RecordingHttpTransport([(200, {"data": []})]),
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main.main([
                        "cloudrun", "probe",
                        "--service", SYNTH_SERVICE,
                        "--state-dir", str(state_dir),
                        "--json",
                    ])
                self.assertEqual(rc, 1)

            token = _synthetic_id_token()
            with (
                mock.patch.object(cr, "_default_cli_runner", side_effect=_RecordingCliRunner([(0, token, "")])),
                mock.patch.object(
                    cr,
                    "_default_http_transport",
                    side_effect=_RecordingHttpTransport([
                        (403, b""),
                        (200, {"data": [{"id": SYNTH_MODEL}]}),
                        (200, {"choices": [{"message": {"content": "OK"}}]}),
                        (200, {"choices": [{"message": {"tool_calls": [{"function": {"name": "get_bridge_ping"}}]}}]}),
                    ]),
                ),
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main.main([
                        "cloudrun", "probe",
                        "--service", SYNTH_SERVICE,
                        "--register",
                        "--state-dir", str(state_dir),
                        "--json",
                    ])
                self.assertEqual(rc, 0)
                self.assertTrue(json.loads(buf.getvalue())["registered"])

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = cli_main.main([
                    "cloudrun", "retire",
                    "--service", SYNTH_SERVICE,
                    "--state-dir", str(state_dir),
                ])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
