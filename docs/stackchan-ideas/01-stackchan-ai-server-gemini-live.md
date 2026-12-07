# Idea 1: Stock Firmware (NVS Redirect) + stackchan-ai-server + Gemini Live

> **Status**: Experiment proposal (ready to resume in a new session)
> **Goal**: Replace the current static ESPHome voice satellite with a responsive, expressive desktop robot powered by M5Stack's stock firmware and a lightweight self-hosted WebSocket relay (`rudyll/stackchan-ai-server`) running in the `nlab` cluster, backed by the **Google Gemini Live API (Free Tier)** and **Home Assistant**.

---

## Core Concept

Instead of compiling custom firmware or trying to run a local LLM on the cluster, keep M5Stack's stock CoreS3 StackChan firmware (which already includes smooth face rendering, audio-reactive lip-sync, and responsive pan/tilt servo motions) and redirect where it connects by overwriting its ESP32 **NVS (Non-Volatile Storage)** partition using `flash_nvs.py` from [`rudyll/stackchan-ai-server`](https://github.com/rudyll/stackchan-ai-server).

The StackChan connects over Wi-Fi to `stackchan-ai-server` deployed inside `nlab` (~100–300 MB RAM, CPU-only). The server bridges real-time audio directly to **Google Gemini Live** (`gemini-2.5-flash-native-audio`) and translates tool calls into **Home Assistant WebSocket API** actions and `set_emotion` face updates.

```mermaid
flowchart LR
    Device["StackChan CoreS3 (Stock FW + NVS Redirect)"] <-- "WebSocket / Audio (Port 12800)" --> Server["stackchan-ai-server (nlab k8s, CPU-only)"]
    Server <-- "Realtime Audio Stream" --> Gemini["Gemini Live API (Google AI Studio Free Tier)"]
    Server <-- "WebSocket API (:8123)" --> HA["Home Assistant (home-assistant namespace)"]
```

---

## Shared Hardware & Cluster Context

- **Hardware**: M5Stack StackChan (CoreS3 / ESP32-S3, 240 MHz dual-core, 16 MB flash, 8 MB PSRAM, 2.0-inch ILI9342C touchscreen with FT63x6 touch, GC0308 camera, Feetech SCS9009 pan/tilt servos, 12-LED RGB light bar via M5IOE1, Si12T capacitive head touch, ES7210 dual mic ADC, AW88298 speaker amp).
- **USB Device Info (observed on host)**:
  - USB Bus/Device: `Bus 001 Device 003` — `303a:1001` (`Espressif USB JTAG/serial debug unit`)
  - Serial / MAC: `44:1B:F6:E2:79:08`
  - Serial Device: `/dev/ttyACM0`
  - Persistent Path: `/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_44:1B:F6:E2:79:08-if00`
- **Cluster Constraint**: The `nlab` Kubernetes cluster does **not** have enough compute/VRAM to host a local LLM. Any server deployed to `nlab` must remain a lightweight relay/gateway (~100–300 MB RAM, CPU-only) calling free or ultra-low-cost external APIs.
- **GitOps Conventions (`AGENTS.md`)**:
  - Deploy applications under `k8s/10_apps/<app>/` using `bjw-s/app-template`.
  - Encrypt sensitive credentials using SOPS (`*.values.secret.yaml`) — never commit plaintext secrets.
  - Register the application in `k8s/05_cluster-features/05_argo-cd/applications/` (and its `kustomization.yaml`) so ArgoCD deploys it automatically.
  - **Never** run `helmfile apply` or `./k8s/update-all.sh`; commit and push to Git instead.
- **Rollback to ESPHome**: Current ESPHome manifests live at [`k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml`](../../k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml) and [`k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan-bsp.factory.yaml`](../../k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan-bsp.factory.yaml). Flashing ESPHome over USB restores the original setup anytime.

---

## Cost, Quotas & Resource Profile

| Component | Details | Monthly Cost |
| :--- | :--- | :--- |
| **Voice & Reasoning** | Google AI Studio Free Tier (`gemini-2.5-flash-native-audio`) — no credit card required, ~65k Tokens Per Minute (TPM) limit per project | **0 USD** |
| **EEA Privacy Note** | Personal/developer testing in the EEA is permitted on the free tier, and Google applies Paid Services non-training data-handling terms to EEA/UK/CH accounts. (Public-facing end-user apps would require billing.) | **0 USD** |
| **Paid Tier Fallback** | If free-tier TPM is ever exceeded: ~3.00 USD per 1M audio input tokens and ~12.00 USD per 1M audio output tokens (~1–2 cents per active voice minute) | Pay-as-you-go |
| **Alternative Modes** | `stackchan-ai-server` also supports OpenAI Realtime API and OpenAI-compatible split STT/LLM/TTS pipelines (e.g., Groq / OpenRouter) | Optional |
| **Cluster Footprint** | Single stateless/lightweight container in `nlab` (~100–300 MB RAM, minimal CPU, optional small PVC for JSON conversation history) | Self-hosted |

---

## Step-by-Step Resumption Checklist

When resuming this experiment in a new session, follow these steps in order:

1. **Create API Credentials**
   - Generate a **Google AI Studio API key** for Gemini Live.
   - Generate a **Home Assistant Long-Lived Access Token** from your Home Assistant user profile.
   - Confirm Home Assistant's internal cluster URL: `http://home-assistant.home-assistant.svc.cluster.local:8123`.

2. **Inspect Upstream `rudyll/stackchan-ai-server`**
   - Review the upstream repository ([`rudyll/stackchan-ai-server`](https://github.com/rudyll/stackchan-ai-server)) for:
     - Current container image or Dockerfile build instructions (`stackchan-server/docker-compose.standalone.yml` and `.env.standalone.example`).
     - Required environment variables (`STACKCHAN_LOCAL_HOST`, Gemini API key/model, Home Assistant URL and token, listening port such as `12800`).
     - Note on TLS/WebSocket vs plain WS/OTA port requirements expected by stock firmware.

3. **Create GitOps Deployment in `nlab`**
   - Add a new app folder under `k8s/10_apps/` (following `bjw-s/app-template` conventions, similar to `k8s/10_apps/10_nbot/`).
   - Provide a SOPS-encrypted secret (`*.values.secret.yaml`) containing the Gemini API key and Home Assistant token.
   - Expose a **LAN-reachable endpoint** (e.g., MetalLB `LoadBalancer` IP or Traefik route matching how the CoreS3 reaches the server on port `12800` over local Wi-Fi).
   - Add an ArgoCD `Application` manifest in `k8s/05_cluster-features/05_argo-cd/applications/` and reference it in `kustomization.yaml`.
   - Commit to a feature branch, push, open PR, merge, and let ArgoCD sync.

4. **Flash Stock Firmware & Redirect NVS over USB**
   - Verify StackChan is connected at `/dev/ttyACM0` (or `/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_44:1B:F6:E2:79:08-if00`).
   - Flash the stock M5Stack StackChan firmware (via M5Burner or `esptool`).
   - Run `flash_nvs.py` from `rudyll/stackchan-ai-server` to point the device's OTA/WebSocket URL to your k8s LAN endpoint.
   - **Important**: Overwriting the NVS partition clears saved Wi-Fi credentials on the ESP32 — re-provision Wi-Fi after flashing NVS.

5. **Verify End-to-End**
   - Confirm StackChan connects to `stackchan-ai-server` logs in Kubernetes.
   - Measure end-to-end voice turn latency (expected ~0.5–1.5s) and test **barge-in** (interrupting mid-sentence).
   - Verify `set_emotion` triggers visible expression changes on the screen.
   - Test Home Assistant smart-home voice commands (e.g., toggle a light or read a sensor) and confirm multi-turn memory persists across follow-up questions.

---

## Pros, Trade-offs & Rollback

### Pros
- **Fastest path to a modern UX**: No custom ESP-IDF firmware compilation required.
- **Lowest latency**: Single native audio-to-audio stream with server-side VAD and barge-in.
- **Zero cluster GPU needed**: Everything heavy runs on Google's Free Tier; `nlab` only runs a tiny relay.

### Trade-offs
- **Leaves ESPHome**: Native ESPHome entities defined in `stackchan-bsp.factory.yaml` (such as the IR proxy `ir_tx`/`ir_rx`, `INA226` power sensors, `ltr_als_ps` ambient/proximity entities, and raw `servo_x_angle`/`servo_y_angle` sliders) are no longer exposed directly to Home Assistant while running stock firmware.
- **Cloud audio dependency**: Voice audio streams to Google Gemini Live API rather than staying 100% on-LAN.

### Rollback
- Re-flash the ESPHome firmware built from `k8s/10_apps/01_home-assistant/base/esphome/stackchan/stackchan.yaml` over `/dev/ttyACM0` (or ESPHome Dashboard) to return immediately to the original ESPHome setup.
