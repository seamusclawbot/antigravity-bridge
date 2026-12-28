# Documentation acceptance

Run from a development checkout with the package and pytest installed. The normal CI pytest job discovers layers 1, 2 and 5, including offline checks of layers 3 and 4. These tests require no API key.

```sh
pytest tests/docs/ tests/test_use_case_matrix_coverage.py tests/test_v2_8_dogfooding_polish.py -v
```

## 1. Check contracts

Use bash, sh or unlabelled fences. Put forwarded arguments after `--`. Check failures against the live CLI parser. Fix broken relative links and keep the first action within 90 words on the front page and quick start. Their total limits are 500 and 400 words respectively. Each workflow gets 800. Include prerequisites, a concrete check inside Antigravity and cleanup.

## 2. Exercise safe examples

Put a unique HTML comment such as `<!-- acceptance: local-check -->` immediately before a bash or sh fence containing one offline command. Review its arguments in the SAFE table in test_executable_examples.py and add a result assertion. The test runs the documented arguments with temporary configuration, a fake agy and no inherited credentials.

## 3. Try a newcomer goal

```sh
python tools/docs/run_clean_room.py --list-scenarios
python tools/docs/run_clean_room.py --stage-only --out-dir /tmp/bridge-reading
python tools/docs/run_clean_room.py --scenario local-zero-key --offline-validate answer.json
```

Use an empty directory. Staging follows Markdown links from the README within public docs. The oracle grades plans without executing model output. Provide a JSON object like this one.

```json
{
  "value_summary": "Use Ollama without a hosted key",
  "commands": ["agy-bridge connect ollama"],
  "antigravity_verification": "Ask Antigravity for READY and check the Ollama log",
  "undo_command": "Exit the session",
  "slop_score_1_to_10": 2,
  "stalls": []
}
```

For a paid review, replace the offline validation arguments with `--live --out report.md`. The default uses NEAR_AI_KEY and Qwen/Qwen3.8-27B. Alternatively supply `--runner codex --model MODEL` with an authenticated CLI. Review the entry documents before sending them externally.

## 4. Review prose

```sh
python tools/docs/evaluate_rubric.py
python tools/docs/evaluate_rubric.py --compare old.md new.md --out comparison.json
```

Share only the prompt with blind reviewers. Keep the randomized mapping private until scoring ends. Add `--live` and repeat `--model` for independent reviews. Prefer deletion or moving detail to reference. Require specific errors, missing prerequisites or missing success checks to justify additions.

## 5. Calibrate

Run test_acceptance_harnesses.py through pytest after editing checks. Confirm seeded defects still trigger their intended findings and current pages pass. Inspect any new false positive before changing thresholds.
