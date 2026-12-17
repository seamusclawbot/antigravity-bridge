# Episode 21 Review Sheet — Use Antigravity Bridge from Other MCP Clients

> **Subtitle:** Check a route, screen a draft, and review staged changes from your editor.  
> **Scenes:** 6 · **Spoken Words:** ~389 · **Est. Runtime:** ~2.6 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Review a Patch From Your MCP Client)

**Heading:** Review a Patch From Your MCP Client  
**Subheading:** Codex CLI · Claude Code · Cursor · Zed

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 21 · STDIO MCP`
- **Highlight:** Check the route
- **Highlight:** Screen the draft
- **Highlight:** Review the staged diff

**Spoken Narration:**
> You've staged a fix for a login bug. Your working directory also contains some debugging notes you'd like to keep to yourself. How do you get a second opinion on just the fix? If you use Codex CLI, Claude Code, Cursor, or Zed, you can register Antigravity Bridge as a Model Context Protocol server. That gives your client three tools for the review.

---

## Scene 2 · `02-setup` (`terminal` — Register the Server Once)

**Heading:** Register the Server Once  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Show me how to connect my editor to the bridge.”
- **Command:** `agy-bridge mcp-serve --print-config`
- **Terminal Output:**
  ```text
  # Claude Code / Cursor → mcpServers
  # Zed → context_servers
  # Launch command for all four clients
  agy-bridge mcp-serve
  # Optional server arguments
  # --gateway https://cloud-api.near.ai/v1
  # --local-url http://review.local:8080/v1 --allow-lan
  ```
- **Callout:** Set --gateway for a specific gateway. Use --allow-lan only for a trusted LAN endpoint.

**Spoken Narration:**
> Start by printing the configuration. Claude Code and Cursor can use the printed server entry. In Codex CLI, name the server agy-bridge and give it the command and argument shown here. In Zed, put those under context servers. Leave the print option out of the launch arguments. It prints the settings and exits. Your client needs the server to stay running so they can communicate over standard input and output.

---

## Scene 3 · `03-route` (`trust_boundary` — What Does the Route Check Prove?)

**Heading:** What Does the Route Check Prove?  
**Subheading:** tee_attestation_preflight

**On-Screen Copy & Visuals:**
- **⚠ Qwen/Qwen3.8-27B:** Inspect checks, errors and overall_trust.
- **⚠ overall: unverified:** Even ok: true does not establish hardware trust.

**Spoken Narration:**
> Before sharing code, ask for a preflight check on the Qwen model. The bridge collects evidence about the gateway and model. Read the checks and errors even if the request succeeded. A successful response tells you the check ran. Hardware attestation remains evidence only, with an overall result of unverified, until upstream verification contracts are published. If your project requires proof of enclave execution, stop here.

---

## Scene 4 · `04-draft` (`prompt_vs_tool` — Screen the Review Request)

**Heading:** Screen the Review Request  
**Subheading:** privacy_filter · mode = redact

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Scan this draft locally and show me a masked copy.”
- **Automated Step:** ✓ Read the supplied text
- **Automated Step:** ✓ Skip hosted classification by default
- **Automated Step:** ✓ Scan for sensitive patterns
- **Automated Step:** ✓ Return findings and redacted_text

**Spoken Narration:**
> For this example, let's use a public patch and a fictional login report. Ask the privacy filter to mask likely secrets in the report. Leave the optional classifier off to keep the scan local. Read the returned copy before you share it. Remember, your client already has whatever you pasted, and this tool only checks the text you give it on this call.

---

## Scene 5 · `05-panel` (`prompt_vs_tool` — Review Only the Staged Fix)

**Heading:** Review Only the Staged Fix  
**Subheading:** council_review · tee-security preset

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Have a TEE panel review only my staged changes.”
- **Automated Step:** ✓ Open the repository at cwd
- **Automated Step:** ✓ Read the Git diff with staged = true
- **Automated Step:** ✓ Apply tee-security and tee_only = true
- **Automated Step:** ✓ Collect independent reviews
- **Automated Step:** ✓ Combine the findings

**Spoken Narration:**
> Now check what's staged in Git. The council reads the diff separately, so masking your draft didn't change a single line of the patch. Point the tool at the right repository and ask for only the staged changes. The security preset selects a panel, and the TEE restriction limits which models can participate. Check the destinations before proceeding, since each hosted reviewer can incur a charge.

---

## Scene 6 · `06-outro` (`outro` — Check What Each Tool Receives)

**Heading:** Check What Each Tool Receives  
**Subheading:** Keep the report and the patch separate.

**On-Screen Copy & Visuals:**
- **Takeaway:** Read the preflight evidence
- **Takeaway:** Inspect the masked draft
- **Takeaway:** Confirm the staged diff before review
- **Next Episode:** Episode 22 · Diagnose Model Failures with Probes and Systems Tests
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Back in your editor, compare the reviewers' suggestions with the lines you actually staged. If the review comes back empty, check the repository path and the staging area first. And if a model replies in plain English when your client expects a tool call, where do you look? In episode twenty two, we'll trace that failure with probes and systems tests.

---
