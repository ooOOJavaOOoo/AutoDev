---
description: Automated setup of autodev on a Windows PC. Install all prereqs, autodev, Ollama, models, and CLI tools.
mode: primary
---

# Autodev Setup Agent

**Copy and paste this prompt into OpenCode or Claude Code to set up autodev on a new Windows PC.**

---

Your task: Install and configure autodev on this Windows machine, handling all missing prerequisites.

**What you need to do:**

1. **Check and install Python 3.9+.**
   - Run: `python --version`
   - If Python is not installed or version is too old:
     - Download the latest Python installer from https://www.python.org/downloads/windows/
     - Run the installer with these options:
       - Check "Add Python to PATH"
       - Check "Install pip"
     - Verify after: `python --version` and `pip --version`

2. **Check and install Claude Desktop (if needed).**
   - Run: `claude --version`
   - If not found, download from https://claude.ai/download and install it.
   - Verify after: `claude --version`

3. **Check and install OpenCode Desktop (if needed).**
   - Run: `opencode --version`
   - If not found, download from https://www.opencode.dev and install it.
   - During/after install, ensure the OpenCode CLI is accessible from PowerShell.
   - Verify after: `opencode --version`

4. **Install Ollama (if not already running).**
   - Run: `ollama --version`
   - If not found:
     - Download from https://ollama.ai/download/windows
     - Run the installer
     - After install, start Ollama: `ollama serve` (in background) or restart the Ollama service
   - Verify: `ollama list` should show available models

5. **Install autodev from PyPI.**
   - Run: `pip install autodev`
   - Verify: `autodev --version`

6. **Run autodev setup.**
   - Run: `autodev setup`
   - This will:
     - Check Ollama is running (or start it)
     - Download the `qwen3.5:9b` model (this takes a while and needs several GB)
     - Create `qwen3.5:9b-fast` model with 49,152 token context
     - Configure OpenCode's ollama agent
     - Install the autodev agent file to OpenCode
   - Wait for it to complete and watch for errors.
   - If Ollama was restarted during setup, you may need to run `autodev setup` again.

7. **Verify opencode.cmd is on PATH.**
   - Run: `where opencode.cmd` (should return a path)
   - If not found, autodev will look for it at:  
     `%LOCALAPPDATA%\Programs\ai.opencode.desktop\resources\opencode-cli.exe`
   - You can optionally create a wrapper or set `AUTODEV_OPENCODE` to override.

8. **Install the planning command.**
   - Create the directory: 
     ```powershell
     $cmddir = "$env:USERPROFILE\.claude\commands"
     New-Item -ItemType Directory -Force -Path $cmddir
     ```
   - If you installed autodev from pip, download the planning command:
     - URL: https://raw.githubusercontent.com/anthropics/autodev/main/claude/commands/autodev-plan.md
     - Save to: `$env:USERPROFILE\.claude\commands\autodev-plan.md`
   - If you have a local checkout of autodev, copy it:
     - From: `<autodev-repo>\claude\commands\autodev-plan.md`
     - To: `$env:USERPROFILE\.claude\commands\autodev-plan.md`

9. **Verify the full installation.**
   - Run: `autodev --help` (should show CLI commands)
   - Run: `ollama ps` (should show no models loaded, or qwen3.5 loaded)
   - Run: `claude --version` (should work)
   - Run: `opencode --version` (should work)

10. **Report results.**
    - If everything succeeds, reply with:  
      ```
      DONE: autodev is fully installed and ready to use.
      Next step: cd <your-project> && autodev init
      ```
    - If anything fails, reply with:  
      ```
      STUCK: <what failed and why>
      ```

**Files you can change:** Any system-level config, environment, PATH, or downloaded installers needed.

**What you cannot do:**
- Do not ask questions or wait for user input (except confirmation of success/failure).
- Do not use web search (you can fetch the specific URLs above).
- Do not create subagents.

**Key details:**
- Ollama model download is ~5–8 GB and takes 10–30 minutes depending on network speed.
- The planning command file must be a `.md` file in `$env:USERPROFILE\.claude\commands\` exactly.
- If anything fails, include the error output in your STUCK message.
- If setup gets interrupted, it's safe to run `autodev setup` again.
