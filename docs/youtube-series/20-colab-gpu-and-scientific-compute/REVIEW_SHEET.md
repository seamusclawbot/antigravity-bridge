# Episode 20 Review Sheet — Use Colab GPUs for AI, PyTorch & Scientific Computing

> **Subtitle:** Set up Colab once and offload CUDA or Monte Carlo jobs in one prompt  
> **Scenes:** 6 · **Spoken Words:** ~387 · **Est. Runtime:** ~2.6 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Why Colab GPUs Inside Antigravity?)

**Heading:** Tap Monthly Colab GPUs from Antigravity  
**Subheading:** Run PyTorch, CUDA workloads, and Monte Carlo simulations without local GPU hardware.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 20 · COLAB GPU SETUP & COMPUTE`
- **Highlight:** Monthly Colab GPU compute units
- **Highlight:** One-step MCP & CLI setup
- **Highlight:** PyTorch & Monte Carlo on CUDA

**Spoken Narration:**
> Your laptop does not have a discrete CUDA GPU, yet you want to run PyTorch experiments or a Monte Carlo simulation right from your Antigravity workflow. If you subscribe to Google AI Pro or Ultra, your plan already includes a monthly budget of free Colab GPU compute units. With Antigravity Bridge, you configure the Colab connection once and launch GPU jobs with a single plain-English prompt.

---

## Scene 2 · `02-status-and-setup` (`terminal` — Check & Configure Once)

**Heading:** Check & Configure Colab Once  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Check my Colab tools and set up the missing pieces.”
- **Command:** `agy-bridge colab status`
- **Terminal Output:**
  ```text
  Colab GPU & Hugging Face Lab Status
    uv / uvx         : installed
    colab-mcp        : registered in ~/.gemini/config/mcp_config.json
    google-colab-cli : installed (Version: 0.8.1)
    colab-hf plugin  : installed (~/.gemini/config/plugins/colab-hf)
                       agents=colab-gpu, colab-hf  skills=4  rules=yes
  ```
- **Callout:** Preview changes first with --dry-run; see docs/use-cases/02-colab-hugging-face-lab.md for full flags.

**Spoken Narration:**
> Start by asking Antigravity to check your Colab tools and configure anything missing. Antigravity Bridge inspects your browser MCP setup, the separate Colab CLI, and the colab-hf plugin. You can preview every change safely with a dry run before applying it. Once configured, Antigravity knows when to pick a fast T4 runtime or reserve larger GPUs for heavier jobs.

---

## Scene 3 · `03-scientific-prompt` (`prompt_vs_tool` — One Prompt for GPU Compute)

**Heading:** One Prompt Offloads CUDA Compute  
**Subheading:** Describe the simulation you need—the Colab agent handles the script and runtime.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Run a seeded Monte Carlo simulation on synthetic returns in PyTorch on a Colab T4 and report the GPU used.”
- **Automated Step:** ✓ Checks the Colab bridge and selects a T4 GPU runtime
- **Automated Step:** ✓ Writes a seeded PyTorch script using synthetic input data
- **Automated Step:** ✓ Submits the run via colab-mcp or google-colab-cli with a timeout
- **Automated Step:** ✓ Reports the exact CUDA device name alongside simulation results
- **Automated Step:** ✓ Guides clean runtime teardown so idle GPUs stop billing units

**Spoken Narration:**
> Once setup is ready, you do not need to open Colab notebooks by hand. Just type, Run a seeded Monte Carlo simulation on synthetic returns in PyTorch on a Colab T4 and report the GPU used. Behind the scenes, the bridge plugin prepares a clean PyTorch script on synthetic data, submits it with an explicit timeout, prints the CUDA device name alongside your results, and guides a clean shutdown.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** Your workspace stays local while compute runs remotely in Colab.

**On-Screen Copy & Visuals:**
- **Flow:** **Antigravity** (CLI · IDE · Desktop App) → **Antigravity Bridge** (colab-hf plugin · MCP & CLI setup) → **Google Colab GPU** (T4 · L4 · A100 CUDA runtime)
- **Caption:** Runs through browser-based colab-mcp or shell google-colab-cli with zero notebook copy-pasting.

**Spoken Narration:**
> Here is how the pieces fit together if you want a quick peek under the hood. Your prompt stays inside Antigravity on your machine. Antigravity Bridge wires up the colab-hf plugin and MCP config, while either browser-based colab-mcp or the shell google-colab-cli sends your reviewed script to a Colab T4, L4, or A100 runtime and brings the output back.

---

## Scene 5 · `05-trust-and-hygiene` (`trust_boundary` — Privacy & Compute Habits)

**Heading:** Isolated GPUs & Smart Compute Habits  
**Subheading:** Enjoy dedicated single-tenant GPU isolation while keeping ultra-sensitive secrets local.

**On-Screen Copy & Visuals:**
- **✓ Dedicated, isolated ephemeral GPU:** Your own dedicated GPU runs your own model—no shared vendor LLM API sees your prompts, and the VM is wiped and disposed of on teardown.
- **⚠ Keep ultra-sensitive secrets local:** Because Google Cloud still hosts the VM (unlike a hardware-attested TEE), keep private keys and regulated secrets off Colab.
- **✓ Verify & right-size your GPU:** Confirm the reported CUDA device, start on T4 for quick runs, and save L4 or A100 for heavier workloads.
- **⚠ Shut down when done:** Close and disconnect the Colab runtime so idle VMs stop consuming monthly compute units.

**Spoken Narration:**
> Colab gives you a real privacy advantage over sending prompts to a shared vendor-hosted LLM API: you get your own dedicated, isolated GPU running your own script, and the VM is wiped and disposed of before anyone else uses that hardware. Even so, because Google Cloud hosts the VM, keep private keys and regulated secrets local. Also check the reported CUDA device, start on T4 for light jobs, and shut down the runtime when finished.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** CUDA Compute Without Buying a GPU  
**Subheading:** Configure Colab once and run PyTorch or scientific jobs on demand.

**On-Screen Copy & Visuals:**
- **Takeaway:** Configure colab-mcp, CLI guidance, and the colab-hf plugin once
- **Takeaway:** Run PyTorch and Monte Carlo jobs with one plain-English prompt
- **Takeaway:** Verify the CUDA device and disconnect runtimes to save compute units
- **Next Episode:** Episode 21 · Outbound MCP Server (Codex, Claude Code, Cursor & Zed)
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> That is all it takes to put your monthly Colab GPU units to work right from Antigravity. Check status once, keep inputs synthetic, right-size your GPU, and close the runtime when your results return. Next time, we will look at the outbound MCP server so other tools like Codex, Claude Code, Cursor, and Zed can use Antigravity Bridge too.

---
