# Idea 2: XiaoZhi / StackChan-CustomFW (Face Tracking) + xiaozhi-esp32-server + MCP

> **Status**: Experiment proposal (ready to resume in a new session)
> **Goal**: Flash open-source XiaoZhi-based firmware (or `StackChan-CustomFW` with on-device `esp-dl` camera face tracking and damped servos) paired with a self-hosted `xiaozhi-esp32-server` in `nlab`, powered by a **0 USD split cloud/free pipeline** and **MCP** to control Home Assistant and `n8n`.

---

## Core Concept

This path replaces ESPHome with the open-source **XiaoZhi ESP32** ecosystem ([`78/xiaozhi-esp32`](https://github.com/78/xiaozhi-esp32)) — or better yet, the CoreS3 community fork [`7H3-CH053N/StackChan-CustomFW`](https://github.com/7H3-CH053N/StackChan-CustomFW), which layers on-device `esp-dl` face detection (~2.5 fps on the built-in GC0308 camera), critically damped servo smoothing, extra facial emotions, and proactive speech triggers.

On the backend, [`xinnan-tech/xiaozhi-esp32-server`](https://github.com/xinnan-tech/xiaozhi-esp32-server) runs inside `nlab` as a lightweight modular orchestrator connecting free external ASR/LLM/TTS providers and **MCP (Model Context Protocol)** servers — giving StackChan "hands" to dynamically discover and control Home Assistant entities and `n8n` workflows.

```mermaid
flowchart LR
    Device["StackChan CoreS3 (StackChan-CustomFW + esp-dl)"] <-- "WebSocket / MQTT" --> Server["xiaozhi-esp32-server (nlab k8s)"]
    Server --> STT["STT (Groq Whisper Free / Tiny CPU SenseVoiceSmall)"]
    Server --> LLM["LLM (Gemini Flash / Groq Free / DeepSeek)"]
    Server --> TTS["TTS (Edge-TTS Free / CPU Piper)"]
    Server <-- "MCP Client" --> HAMCP["Home Assistant MCP Server"]
    Server <-- "MCP / Webhook" --> N8N["n8n Workflows"]
```

---

## Shared Hardware & Cluster Context

- **Hardware**: M5Stack StackChan (CoreS3 / ESP32-S3, 240 MHz dual-core, 16 MB flash, 8 MB PSRAM, 2.0-inch ILI9342C touchscreen with FT63x6 touch, GC0308 camera, Feetech SCS9009 pan/tilt servos, 12-LED RGB light bar via M5IOE1, Si12T capacitive head touch, ES7210 dual mic ADC, AW88298 speaker amp).
- **USB Device Info (observed on host)**:
  - USB Bus/Device: `Bus 001 Device 003` — `303a:1001` (`Espressif USB JTAG/serial debug unit`)
  - Serial / MAC: `44:1B:F6:E2:79:08`
  - Serial Device: `/dev/ttyACM0`
  - Persistent Path: `/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_44:1B:F6:E2:79:08-if00`
- **Cluster Constraint**: The `nlab` Kubernetes cluster does **not** have enough compute/VRAM to host a local LLM. Keep `xiaozhi-esp32-server` lightweight by offloading LLM inference (and optionally STT/TTS) to free or penny-scale cloud APIs.
- **GitOps Conventions (`AGENTS.md`)**:
  - Deploy applications under `k8s/10_apps/<app>/` using `bjw-s/app-template`.
  - Encrypt sensitive credentials using SOPS (`*.values.secret.yaml`) — never commit plaintext secrets.
  - Register the application in `k8s/05_cluster-features/05_argo-cd/applications/` (and its `kustomization.yaml`) so ArgoCD deploys it automatically.
  - **Never** run `helmfile apply` or `./k8s/update-all.sh`; commit and push to Git instead.
- **Rollback to ESPHome**: Current ESPHome manifests live at [`k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml`](../../k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml) and [`k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan-bsp.factory.yaml`](../../k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan-bsp.factory.yaml).

---

## Zero-Cost / Ultra-Cheap Pipeline Breakdown

| Stage | Recommended Zero-Cost Option | Cluster / Alternative Option | Notes |
| :--- | :--- | :--- | :--- |
| **STT (ASR)** | **Groq Whisper** free tier | Tiny CPU-only `SenseVoiceSmall` (`FunASR`) or `faster-whisper-tiny` in k8s | Groq Whisper avoids any cluster CPU spike; local FunASR keeps raw voice audio on-LAN if CPU allows. |
| **LLM** | **Gemini Flash** free tier or **Groq** free tier (Llama) | Pay-as-you-go **DeepSeek** or **Gemini Flash-Lite** (pennies/month) | OpenAI-compatible interface lets you swap models in config without touching firmware. |
| **TTS** | **Edge-TTS** (`EdgeTTS`) | Lightweight CPU **Piper** container in `nlab` | `EdgeTTS` costs **0 USD** and uses zero cluster CPU, though it relies on Microsoft Edge's unofficial Read Aloud web endpoint (keep Piper as an offline fallback). |
| **Smart Home** | **Home Assistant MCP** (`mac8005/xiaozhi-mcp-ha` or native HA MCP Server) | Plus **`n8n`** MCP tools / webhooks | Dynamic entity discovery and tool calling without hand-writing Assist intent templates. |

---

## Step-by-Step Resumption Checklist

When resuming this experiment in a new session, follow these steps in order:

1. **Choose Firmware Variant**
   - **Faster start**: Prebuilt CoreS3 StackChan release from [`78/xiaozhi-esp32`](https://github.com/78/xiaozhi-esp32).
   - **Richer robotics**: Clone and compile [`7H3-CH053N/StackChan-CustomFW`](https://github.com/7H3-CH053N/StackChan-CustomFW) with ESP-IDF to unlock `esp-dl` GC0308 camera face tracking (~2.5 fps) and critically damped servo smoothing.

2. **Deploy `xiaozhi-esp32-server` in `nlab`**
   - Inspect [`xinnan-tech/xiaozhi-esp32-server`](https://github.com/xinnan-tech/xiaozhi-esp32-server) container images, config files, and required ports (WebSocket / OTA endpoint).
   - Create a GitOps app under `k8s/10_apps/` using `bjw-s/app-template`, SOPS-encrypted API keys (`*.values.secret.yaml`), and a LAN-reachable Service/Ingress so the CoreS3 can reach it over Wi-Fi.
   - Register the ArgoCD `Application` in `k8s/05_cluster-features/05_argo-cd/applications/` and `kustomization.yaml`.

3. **Configure ASR, LLM, TTS, and MCP Tools**
   - Configure `xiaozhi-esp32-server` to use Groq/FunASR for STT, Gemini Flash/Groq/DeepSeek for LLM, and `EdgeTTS` (or Piper) for TTS.
   - Enable Home Assistant's native MCP Server integration (or [`mac8005/xiaozhi-mcp-ha`](https://github.com/mac8005/xiaozhi-mcp-ha)) with a Long-Lived Access Token pointing to `http://home-assistant.home-assistant.svc.cluster.local:8123`.
   - Optionally expose `n8n` workflows (`k8s/10_apps/06_n8n/`) as MCP tools so StackChan can trigger homelab automations by voice.

4. **Flash Firmware over USB**
   - Connect StackChan via `/dev/ttyACM0` (or `/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_44:1B:F6:E2:79:08-if00`).
   - Flash the chosen `xiaozhi-esp32` / `StackChan-CustomFW` image (via `idf.py flash` or `esptool`) configured with your `nlab` server's OTA/WebSocket URL.

5. **Verify End-to-End**
   - Verify on-device `esp-dl` face tracking follows you smoothly without servo jitter or overshoot (if using `StackChan-CustomFW`).
   - Test wake word -> STT -> LLM -> `EdgeTTS` audio playback turn.
   - Ask StackChan to query a Home Assistant sensor and toggle a device via MCP tool calling.
   - Test an `n8n` MCP/webhook trigger if configured.

---

## Pros, Trade-offs & Rollback

### Pros
- **Best robotics feel**: Local camera face tracking (`esp-dl`) + damped servos make StackChan physically attentive even when nobody is speaking.
- **Modular & extensible**: Swap STT/LLM/TTS providers independently and attach arbitrary MCP servers (`Home Assistant`, `n8n`, custom homelab tools).
- **Can be made 0 USD**: Free-tier Groq/Gemini + `EdgeTTS` keeps recurring cost at zero.

### Trade-offs
- **More moving parts**: Maintaining a multi-stage STT + LLM + TTS server + MCP config is more involved than Idea 1's single Gemini Live relay.
- **Slightly higher turn latency**: Split STT -> LLM -> TTS generally adds a small beat compared to native speech-to-speech.
- **Build time**: Compiling `StackChan-CustomFW` requires an ESP-IDF toolchain locally (or in a dev container).

### Rollback
- Re-flash the ESPHome firmware from `k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml` over `/dev/ttyACM0` to return to the original ESPHome setup.
