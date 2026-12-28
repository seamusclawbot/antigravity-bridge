> **[Open the full guide to use a gpu](../workflows/use-a-gpu.md)**

# Empirical Cross-Provider Benchmarking & Model/Team Evals · UC18

**Prerequisites** — Google Antigravity, Python 3.10+, the installed bridge and a repeatable test suite and credentials for remote models.

**Canonical Command**

```bash
agy-bridge eval --help
```

Freeze the prompt set and scoring rules before comparing candidates. Track failed calls alongside latency so a fast timeout cannot look like an improvement over a complete response.

**Try Inside Antigravity** — Share only the relevant public example or sanitized result in a fresh chat and ask “Suggest one adversarial case for this benchmark.” Check the answer against the original input before acting on it.

**[Video Walkthrough](https://youtu.be/_LYVEO-14q8)**
