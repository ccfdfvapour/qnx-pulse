# Competition: QNX Global Hackathon ($50,000 Prize Pool, Deadline: Dec 15, 2026)
URL: https://qnx.devpost.com/
Rule Highlight: Explicitly allows a host-based tool (Windows/macOS/Linux) that builds, tests, analyzes, or supports software targeting QNX 8.0 (QNX Everywhere), OR runs on QNX 8.0/QEMU (NO physical hardware required!).

## Product Blueprint: QNX-Pulse — Real-Time Priority-Inversion, IPC Latency & Boot-Image Analyzer for QNX Neutrino 8.0
Build a production-grade host-based developer tool + interactive web diagnostic suite targeting QNX 8.0 (QNX Everywhere) + C/POSIX sample QNX 8.0 real-time target app:
1. **QNX 8.0 C Target & Trace Generator (`qnx-target/`)**: Clean POSIX/QNX 8.0 C source (`Makefile` / `CMakeLists.txt` targeting `qcc` + standard `gcc` host simulation mode) demonstrating real-time multi-priority threads, MsgSend/MsgReceive IPC channels, and reproducible priority-inversion + deadline-miss scenarios, emitting realistic QNX `tracelogger` / `.kev`-compatible JSON/CSV kernel event traces.
2. **Host Analysis Engine (`analyzer/` — Python FastAPI + CLI `qnx-pulse`)**:
   - Parses QNX kernel traces & `.build` IFS (Image File System) scripts;
   - Detects real-time hazards: Priority Inversion chains, MsgSend blocking bottlenecks, CPU core imbalance, deadline misses (p50/p95/p99 jitter), and IFS boot dependency / missing shared-library checks;
   - Exports deterministic regression assertions (CI-ready `qnx-pulse check` returning exit code 0/1) + AI-assisted fix suggestions (BYOK OpenAI-compatible + deterministic rule engine).
3. **Interactive Timeline & IFS Inspector UI (`frontend/` — React + TS + Vite + Tailwind)**:
   - Interactive Gantt/thread-state timeline showing CPU scheduling, priority boosts, IPC arrows, highlighted priority-inversion spans, and IFS boot-image analyzer.
4. **Tests & Codelab Bonus**: Full `pytest` + `npm run build` PASSING + `CODELAB.md` (targets the Bonus Prize: Best Codelab/Tutorial!) + `README.md` + `DEMO_SCRIPT.md` + MIT `LICENSE`.
