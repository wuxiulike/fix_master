---
name: visual-repair
description: Inspect and operate the constrained visual repair loop.
version: 0.1.0
author: Wuxiu, Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [kvm, visual-repair, raspberry-pi]
    related_skills: []
---

# Visual Repair Skill

Use the local visual repair loop to inspect a target computer and propose
bounded keyboard, mouse, USB profile, or ISO actions. This skill never connects
to the Raspberry Pi Zero directly and cannot approve or reject a plan.

## When to Use

- Use when the user asks to inspect HDMI output, BIOS, a boot menu, an installer,
  an operating system screen, or a recovery error.
- Use when the user asks for a screenshot, a five-second diagnostic view, plan
  status, or an emergency stop.
- Don't use for arbitrary shell access, direct USB commands, or unattended
  approval.

## Prerequisites

- The `visual-repair` structured MCP server is registered by root.
- `pi3-kvm-capture`, `pi3-kvm-controller`, and `pi3-kvm-repair-loop` are active.
- The Hermes service runs as `pi3-kvm-hermes`, which belongs only to the
  repair-socket, media-read, and emergency groups. It belongs to neither the
  controller planning group nor the approval group.

## How to Run

Use only the structured `visual-repair` MCP tools. They expose no command, URL,
path, approval, rejection, or execution parameters.

## Quick Reference

- Loop status: `mcp__visual_repair__kvm_status` with no arguments.
- Screenshot: `mcp__visual_repair__kvm_screenshot` with no arguments.
- Stable observation: `mcp__visual_repair__kvm_observe` with `dynamic=false`.
- Five-second diagnostic: `mcp__visual_repair__kvm_observe` with `dynamic=true`.
- Plan status: `mcp__visual_repair__kvm_plan_status` with the displayed four-digit
  `plan_id`.
- Emergency stop: `mcp__visual_repair__kvm_stop` with no arguments.

## Procedure

1. Run `mcp__visual_repair__kvm_status`. If `stopped` is true, report it and do not
   observe. Completion:
   the current state and pending four-digit plan ID are known.
2. If the user asks what is visible, run `mcp__visual_repair__kvm_screenshot`; it
   returns the verified image content directly. Completion: the user receives
   the current still image, not a guessed description.
3. Run `mcp__visual_repair__kvm_observe` with `dynamic=false` for a stable screen. Use
   `dynamic=true` only when the screen is changing; that observation is
   diagnostic and never creates actions. Completion:
   the result is `no_signal`, `no_action`, `changing`, or a pending plan.
4. For a pending plan, present the screenshot, four-digit plan ID, page type,
   visible evidence, complete action list, locally validated risk, and expiry.
   Do not hide or summarize away any action. Completion: the user can audit the
   exact proposal before deciding.
5. Hermes 不能批准或拒绝计划。普通消息、重复消息和模型判断都不是批准。
   The user must long-press Zero KEY2 or use a separately trusted message bridge.
   Completion: this process never invokes an approval endpoint.
6. Poll `mcp__visual_repair__kvm_plan_status` only for the displayed four-digit ID.
   After execution, run `mcp__visual_repair__kvm_status` and report the verification
   result. Completion: execution and visual verification are both reported.
7. If the user says stop, cancel, emergency, or expresses uncertainty, call
   `mcp__visual_repair__kvm_stop` immediately before any explanation. Completion: the
   controller rejects pending work and requests Zero emergency release.

## Pitfalls

- `no_signal` means the capture board has no valid HDMI timing; do not ask the
  model to infer a screen.
- `changing` and dynamic observation are diagnostic only and intentionally have no
  executable actions.
- A pending plan expires after 120 seconds. Never reuse an old ID.
- A stopped loop is fail-closed. Restarting only Hermes does not unlock the
  trusted controller.
- The operating-system account cannot open the controller planning or approval
  sockets and has no Zero SSH identity. Message channels do not expose shell,
  file, code-execution, browser-control, computer-control, delegation, or cron
  tools.

## Verification

- `mcp__visual_repair__kvm_status` returns one bounded JSON response.
- The shown plan ID has exactly four digits and every action is visible.
- No action executes before a trusted approval.
- `mcp__visual_repair__kvm_stop` remains usable when observation, execution, or
  verification is busy.
