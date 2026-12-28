> **[Open the full guide to review code](../workflows/review-code.md)**

# Breaking Debugging Loops · UC04

**Prerequisites** — Google Antigravity, Python 3.10+, the installed bridge and a funded key and sanitized failure.txt.

**Canonical Command**

```bash
agy-bridge council --template debug-hypotheses --evidence failure.txt "Explain this failure"
```

Remove environment variables and absolute paths before sending evidence to paid reviewers. Compare competing explanations by looking for predictions that differ on one small input.

**Try Inside Antigravity** — Share only the relevant public example or sanitized result in a fresh chat and ask “Propose a test that distinguishes the first two hypotheses.” Check the answer against the original input before acting on it.

**[Video Walkthrough](https://youtu.be/DHP19IOBkQs)**
