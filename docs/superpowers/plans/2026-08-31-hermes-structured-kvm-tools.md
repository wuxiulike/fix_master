# Hermes Structured KVM Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace message-channel terminal access with five fixed structured KVM tools while preserving chat, web lookup, memory, session search, and clarification without local-path vision or skill-write tools.

**Architecture:** A local stdio MCP server wraps the root-owned `repair-tool` with fixed argv and strict result validation. A deterministic root-only configuration editor registers that MCP in `/etc/pi3-kvm/hermes-config.yaml` and replaces only the Feishu and Weixin toolset lists with a reviewed allowlist. Systemd bind-mounts that file read-only onto the Hermes home path.

**Tech Stack:** Python 3.11, MCP Python SDK 2.0, YAML, systemd, unittest.

---

### Task 1: Fixed MCP tool broker

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/hermes_tool_server.py`
- Create: `work/pi3-kvm/tests/test_hermes_tool_server.py`

- [ ] **Step 1: Write failing tests**

Test that status, screenshot, observe, plan status and stop use only these argv values:

```python
[
    ["/usr/local/bin/repair-tool", "status"],
    ["/usr/local/bin/repair-tool", "screenshot"],
    ["/usr/local/bin/repair-tool", "observe"],
    ["/usr/local/bin/repair-tool", "observe-5s"],
    ["/usr/local/bin/repair-tool", "plan-status", "4821"],
    ["/usr/local/bin/repair-tool", "stop"],
]
```

Also reject non-four-digit plan IDs, response lines over 64 KiB, extra envelope fields, screenshot paths outside `/var/lib/pi3-kvm-capture/captures`, non-regular files and files over 4 MiB.

- [ ] **Step 2: Verify RED**

Run:

```bash
PYTHONPATH=work/pi3-kvm/src python -m unittest work/pi3-kvm/tests/test_hermes_tool_server.py -v
```

Expected: import failure because `pi3_kvm.hermes_tool_server` does not exist.

- [ ] **Step 3: Implement the broker**

Create `RepairTools` with six fixed methods (`observe` accepts only a boolean dynamic flag), strict single-line JSON validation, four-digit plan validation, and bounded screenshot validation. Build `MCPServer("visual-repair")` lazily so ordinary unit tests do not require the MCP SDK.

- [ ] **Step 4: Verify GREEN**

Run the Task 1 command again. Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add work/pi3-kvm/src/pi3_kvm/hermes_tool_server.py work/pi3-kvm/tests/test_hermes_tool_server.py
git commit -m "feat: expose fixed Hermes KVM tools"
```

### Task 2: Deterministic Hermes tool allowlist

**Files:**
- Create: `work/pi3-kvm/bin/configure-hermes-kvm-tools`
- Create: `work/pi3-kvm/tests/test_hermes_config.py`
- Modify: `work/pi3-kvm/hermes/skills/visual-repair/SKILL.md`
- Modify: `work/pi3-kvm/tests/test_hermes_assets.py`

- [ ] **Step 1: Write failing tests**

Test that the editor preserves model/platform credentials, registers `visual-repair` as a fixed stdio MCP, and sets both message platforms to exactly:

```python
["web", "vision", "skills", "memory", "session_search", "clarify", "visual-repair"]
```

Test that the skill references only `visual-repair:kvm_*` calls and contains no `terminal(command=...)` instructions.

- [ ] **Step 2: Verify RED**

Run:

```bash
PYTHONPATH=work/pi3-kvm/src python -m unittest work/pi3-kvm/tests/test_hermes_config.py work/pi3-kvm/tests/test_hermes_assets.py -v
```

Expected: missing configuration editor and obsolete terminal instructions.

- [ ] **Step 3: Implement the editor and update the skill**

The editor accepts exactly one config path, parses YAML, replaces only the two reviewed sections, writes mode `0600` through a same-directory temporary file, then uses `os.replace`. The skill maps each workflow step to one named MCP tool.

- [ ] **Step 4: Verify GREEN and full regression**

Run:

```bash
PYTHONPATH=work/pi3-kvm/src python -m unittest discover -s work/pi3-kvm/tests -p 'test_*.py'
python -m compileall -q work/pi3-kvm/src
git diff --check -- work/pi3-kvm
```

Expected: all tests pass and no syntax or whitespace errors are reported.

- [ ] **Step 5: Commit**

```bash
git add work/pi3-kvm/bin/configure-hermes-kvm-tools work/pi3-kvm/hermes/skills/visual-repair/SKILL.md work/pi3-kvm/tests/test_hermes_config.py work/pi3-kvm/tests/test_hermes_assets.py
git commit -m "fix: remove shell tools from Hermes KVM channels"
```

### Task 3: Linux integration and security review

**Files:**
- Modify: `work/pi3-kvm/install-secure-control.sh`
- Modify: `work/pi3-kvm/tests/test_install_assets.py`

- [ ] **Step 1: Install assets under fixed root-owned paths**

Install the MCP server as mode `0644`, the configuration editor as mode `0755`, and keep the gateway unit on the `pi3-kvm-hermes` identity without planner or approver groups.

- [ ] **Step 2: Verify on Pi 3**

Run the MCP SDK against the stdio server, call all five tool names, inspect `hermes tools list --platform feishu` and `--platform weixin`, and verify the service account cannot open planner/approver sockets or read `/var/lib/pi3-kvm/keys/zero_executor`.

- [ ] **Step 3: Independent review**

Review for arbitrary argv, arbitrary path/URL, hidden approval/execute access, credential-readable toolsets, response bounds and image path traversal. Task 6 may start only with zero Critical and zero Important findings.
