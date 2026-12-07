# Idea 3: Embodied AI & Coding-Agent Desk Buddy via MCP

> **Status**: Experiment proposal (ready to resume in a new session)
> **Goal**: Turn StackChan into a physical MCP-controlled desk companion ("giving your AI a body") for coding agents (Claude Code, Cursor, Antigravity) and homelab/CI alerts (`n8n`, `nbot`, ArgoCD/monitoring), using community MCP bridges at **0 USD incremental AI cost**.

---

## Core Concept

Instead of treating StackChan purely as a smart-home voice speaker, flip the MCP direction: expose StackChan's **display expressions, pan/tilt servos, speaker, microphone, touchscreen, and camera** as an **MCP server** ("giving your AI a body") or status webhook target.

Coding agents on your workstation — or homelab workflows in `nlab` (`n8n`, `nbot`, monitoring alerts) — drive StackChan physically in real time. Community patterns include:
- **Visual Agent State (`toki`)**: StackChan's eyes and expressions mirror what your coding agent is doing (reading files, browsing, running tests, blushing happily when tests pass, spiral/dizzy eyes when a build breaks).
- **Physical Human-in-the-Loop Approvals**: When an agent pauses for permission to execute a dangerous command or deploy, StackChan lifts its head and glows its 12-LED light bar amber until you tap **Allow** or **Deny** on the 2.0-inch touchscreen.
- **Embodied MCP Tools (`stackchan-mcp` / `yorishiro`)**: Agents invoke tools like `speak()`, `move_servo()`, `set_emotion()`, `capture_photo()` (inspecting your desk or hardware via the GC0308 camera), and `listen()`, plus optional proactive heartbeats/reflexes.

```mermaid
flowchart LR
    Clients["AI Clients & Homelab Hooks (Claude Code, Cursor, n8n, nbot)"] -- "MCP / HTTP" --> Gateway["StackChan MCP Gateway (Workstation or nlab k8s)"]
    Gateway <-- "WebSocket / Serial / HTTP" --> Device["StackChan CoreS3 (Face, Servos, Light Bar, Touch, Speaker, Camera)"]
```

---

## Shared Hardware & Cluster Context

- **Hardware**: M5Stack StackChan (CoreS3 / ESP32-S3, 240 MHz dual-core, 16 MB flash, 8 MB PSRAM, 2.0-inch ILI9342C touchscreen with FT63x6 touch, GC0308 camera, Feetech SCS9009 pan/tilt servos, 12-LED RGB light bar via M5IOE1, Si12T capacitive head touch, ES7210 dual mic ADC, AW88298 speaker amp).
- **USB Device Info (observed on host)**:
  - USB Bus/Device: `Bus 001 Device 003` — `303a:1001` (`Espressif USB JTAG/serial debug unit`)
  - Serial / MAC: `44:1B:F6:E2:79:08`
  - Serial Device: `/dev/ttyACM0`
  - Persistent Path: `/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_44:1B:F6:E2:79:08-if00`
- **Cluster Constraint**: The `nlab` Kubernetes cluster does **not** have enough compute/VRAM to host a local LLM. That fits this idea naturally — StackChan's intelligence piggybacks on your existing AI coding clients or lightweight webhook/MCP triggers, while the gateway itself is a tiny Python/Node process.
- **GitOps Conventions (`AGENTS.md`)**:
  - If deploying the gateway or homelab alert relay in-cluster, use `k8s/10_apps/<app>/` with `bjw-s/app-template`, SOPS secrets (`*.values.secret.yaml`), and an ArgoCD `Application` in `k8s/05_cluster-features/05_argo-cd/applications/`.
  - **Never** run `helmfile apply` or `./k8s/update-all.sh`; commit and push to Git instead.
- **Rollback to ESPHome**: Current ESPHome manifests live at [`k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml`](../../k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml) and [`k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan-bsp.factory.yaml`](../../k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan-bsp.factory.yaml).

---

## Community Sub-Variants & Cost Profile

| Sub-Variant | Reference Project(s) | Primary Focus | Incremental Cost |
| :--- | :--- | :--- | :--- |
| **Coding Agent Desk Buddy** | [`g1d30nB/toki`](https://github.com/g1d30nB/toki) | Agent state face animations, test pass/fail expressions, amber light bar + tap-to-approve on screen | **0 USD** (piggybacks on Claude Code / Cursor / etc.) |
| **Embodied Companion MCP** | [`tqk1/stackchan-mcp-yorishiro`](https://github.com/tqk1/stackchan-mcp-yorishiro), [`kisaragi-mochi/stackchan-mcp`](https://github.com/kisaragi-mochi/stackchan-mcp), [`migratorywhale/stackchan-mcp`](https://github.com/migratorywhale/stackchan-mcp) | Full MCP tool suite (`speak`, `move_servo`, `set_emotion`, `capture_photo`, `listen`), mobile web dashboard, optional reflexes | **0 USD** (uses client LLM + optional `EdgeTTS` / CPU Piper) |
| **Xiaozhi + Claude Code Bridge** | [`heavenchenggong/stackchan-xiaozhi-firmware`](https://github.com/heavenchenggong/stackchan-xiaozhi-firmware) | Combines XiaoZhi voice + servo MCP tools + hooks to local coding agents | **0 USD** (with free-tier ASR/LLM/TTS) |

**Cluster / Workstation Footprint**: Minimal Python or Node.js gateway process; can run directly on the developer workstation (especially for `toki` / local Claude Code hooks) or as a lightweight pod in `nlab` (e.g., bridged to `k8s/10_apps/06_n8n/` and `k8s/10_apps/10_nbot/`).

---

## Step-by-Step Resumption Checklist

When resuming this experiment in a new session, follow these steps in order:

1. **Pick a Sub-Variant**
   - Choose **`g1d30nB/toki`** if you want immediate desk feedback for coding agents (status faces + tap-to-approve).
   - Choose **`tqk1/stackchan-mcp-yorishiro`** or **`migratorywhale/stackchan-mcp`** if you want a general-purpose embodied MCP server (`speak`, `move_servo`, `capture_photo`, `set_emotion`) callable from AI clients and `n8n`.

2. **Inspect Firmware & Gateway Requirements**
   - Check the chosen repository's README for firmware build/flash instructions (precompiled binary vs ESP-IDF build) and whether the gateway expects Wi-Fi WebSocket/HTTP or USB serial communication.
   - Decide whether the gateway runs locally on your workstation (lowest friction for local IDE/CLI agent hooks) or inside `nlab` under `k8s/10_apps/` (best for `n8n`, `nbot`, or VictoriaMetrics/ArgoCD alerts).

3. **Flash Firmware over USB**
   - Connect StackChan at `/dev/ttyACM0` (or `/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_44:1B:F6:E2:79:08-if00`).
   - Flash the target firmware and configure Wi-Fi / gateway address.

4. **Wire Up MCP Clients & Hooks**
   - Register the StackChan MCP server in your AI client (e.g., Claude Code, Cursor, or Antigravity MCP config) and/or configure lifecycle hooks (`PreToolUse`, `Notification`, `Stop`) for coding-agent state updates.
   - Optionally connect an `n8n` webhook or `nbot` notification to trigger StackChan alerts (e.g., failed deployment or completed long-running task).

5. **Verify End-to-End**
   - Trigger an emotion/expression change via MCP (`set_emotion`).
   - Trigger a servo gesture (`move_servo`) and TTS announcement (`speak`).
   - Capture a desk photo with `capture_photo` and verify the image returns cleanly over MCP.
   - Test a touchscreen tap-to-approve callback (if using `toki` or touch-enabled firmware).

---

## Pros, Trade-offs & Rollback

### Pros
- **Distinctly fun & practical for dev work**: Turns StackChan into an ambient status indicator and physical approval button while you code.
- **Zero extra LLM spend**: Reuses whatever AI client, IDE, or automation pipeline you already run.
- **Composable**: Can later be paired with Idea 1 or Idea 2 so StackChan serves both as a smart-home voice companion and an MCP-addressable desk alert target.

### Trade-offs
- **Not a turnkey family voice satellite**: Optimized for developer/agent companionship and proactive alerts rather than general household voice Q&A out of the box.
- **Leaves ESPHome**: Loses native ESPHome Home Assistant entities while running third-party MCP firmware.

### Rollback
- Re-flash the ESPHome firmware from `k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml` over `/dev/ttyACM0` to return to the original ESPHome setup.
