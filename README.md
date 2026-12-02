# QNX-Pulse

**Every microsecond tells a story.** QNX-Pulse is a host-based diagnostic workbench for software targeting **QNX OS 8.0**. Follow priority-inversion chains, identify synchronous IPC waits, inspect deadline behavior, and catch IFS boot hazards before they reach your target.

Built for the QNX Global Hackathon described in [SPEC.md](SPEC.md), with a tutorial in [CODELAB.md](CODELAB.md) and a presenter walkthrough in [DEMO_SCRIPT.md](DEMO_SCRIPT.md). No hardware, cloud account, or API key is needed for the complete synthetic lab. This repository is a project implementation, not an assertion of contest eligibility or a submitted entry.

## Run the workbench

Prerequisites: **Python 3.10+**, **Node.js 20.19+ or 22.12+**, npm, and a browser. Use a dedicated virtual environment so unrelated Python plugins cannot affect tests. All commands below run from the repository root unless a working directory is shown.

Windows PowerShell, ordinary user:

```powershell
python -m venv .venv
```

```powershell
.venv/Scripts/python.exe -m pip install -e ".[test]"
```

```powershell
npm --prefix frontend ci
```

```powershell
npm --prefix frontend run build
```

```powershell
.venv/Scripts/python.exe -m qnx_pulse serve --frontend frontend/dist --port 8879
```

Open **http://127.0.0.1:8879**. The UI loads a labelled synthetic inversion capture and bootfile. Choose **Corrected baseline** to compare the fix. Stop the foreground server with Ctrl+C. If the port is occupied, choose another port and use that URL.

Linux/macOS: create `.venv` with `python3 -m venv .venv`, then use `.venv/bin/python` in place of `.venv/Scripts/python.exe`. The npm commands are identical. After activating your virtualenv, the installed `qnx-pulse` command is equivalent to `python -m qnx_pulse`.

For UI development, run `qnx-pulse serve` in one terminal (default **8765**) and `npm --prefix frontend run dev` in another. Vite proxies `/api` to port 8765. A production build served by FastAPI uses the same origin and can run on any port.

## What is included

| Component | Implementation |
| --- | --- |
| `qnx-target/` | C11 target, qcc/GCC/MinGW Makefile, CMake, QNX 8 toolchain, stdlib Python fallback |
| `analyzer/qnx_pulse/` | FastAPI service, installed `qnx-pulse` CLI, strict trace schema, analysis, boot inspection, recommendation engine |
| `frontend/` | React + TypeScript + Vite + Tailwind, local SVG Gantt, causal spans, priority changes, IPC arrows, boot inspector |
| `tests/` | Parser, state machine, graph, quantile, boot, API, provider isolation and CLI regression tests |
| `scripts/` | Acceptance runner and executable C/Python parity verification |
| `docs/TRACE_FORMAT.md` | Interchange contract, native capture adapter and analysis semantics |

```mermaid
flowchart LR
    Q[QNX 8 instrumented kernel] --> K[tracelogger .kev]
    K --> T[Licensed SDP traceprinter]
    T --> P[Trace normalizer]
    C[C or Python virtual emitter] --> P
    B[.build + explicit dependency manifest] --> I[IFS static inspector]
    P --> A[Wait graph + interval sweep]
    I --> R[Versioned report]
    A --> R
    R --> U[React timeline + boot inspector]
    R --> CI[CLI CI exit codes]
    R --> F[Offline deterministic fixes]
    F -. explicit BYOK .-> L[User-selected compatible provider]
```

## Reproduce the red/green trace

The Python fallback needs only the standard library to emit traces. Analysis needs the Python package installed above.

```powershell
python qnx-target/emit_trace.py --scenario inversion --output inversion.json
```

```powershell
.venv/Scripts/python.exe -m qnx_pulse analyze inversion.json --output inversion-report.json
```

```powershell
.venv/Scripts/python.exe -m qnx_pulse check inversion.json --require-job-markers --output inversion-check.json
```

The final command returns **1** because the trace has real-time hazards. The fixture's virtual schedule has four periods of 12 ms, not a measured QNX result:

| Metric | Inversion fixture | Corrected fixture |
| --- | ---: | ---: |
| Priority-inversion spans | 4 | 0 |
| Interference per span | 6,800 µs | none |
| Deadline misses | 4 / 4 jobs | 0 / 4 jobs |
| p50 / p95 / p99 response | 9,600 µs | 2,000 µs |
| p99 response jitter | 0 µs | 0 µs |
| Longest complete IPC transaction | 9,300 µs | 1,900 µs |
| CPU utilization, cores 0 / 1 | 86.25% / 5.83% | 22.92% / 70.83% |
| Boot findings with demo manifest | 4 | 0 |

Jitter is the **absolute deviation from each thread's median response time**. A consistently late job has zero response jitter. Signed deadline lateness and deadline misses are reported independently. Percentiles use linear interpolation; no samples means `null`, never a fabricated zero.

```powershell
python qnx-target/emit_trace.py --scenario fixed --format csv --output fixed.csv
```

```powershell
.venv/Scripts/python.exe -m qnx_pulse check fixed.csv --require-job-markers --fail-on warning --max-p99-jitter-us 100 --max-ipc-us 2000 --max-cpu-imbalance 0.5 --output fixed-check.json
```

Expected exit: **0**. `analyze` reports hazards without failing the command; `check` gates them. Exit codes are **0 success/pass**, **1 regression**, **2 invalid input/tool failure**. `--fail-on warning` includes warnings. `--max-deadline-misses` controls the miss budget independently (default 0). A requested percentile/CPU budget fails when coverage is unavailable. `--require-job-markers` requires at least one completed job, but cannot establish that every periodic task in an arbitrary capture was instrumented.

## Build and run the C target

POSIX GCC host, from `qnx-target/`:

```sh
make CC=gcc
```

```sh
./qnx-pulse-target --scenario inversion --output inversion.json
```

```sh
./qnx-pulse-target --scenario fixed --format csv --output fixed.csv
```

Windows MinGW-w64 with **winpthreads**, from `qnx-target/`: `mingw32-make CC=gcc`. A bare MSVC compiler is not a POSIX pthread toolchain. If no compiler is installed, use `emit_trace.py` above.

CMake host build, from the repository root:

```sh
cmake -S qnx-target -B build/host -DCMAKE_C_COMPILER=gcc
```

```sh
cmake --build build/host
```

```sh
ctest --test-dir build/host --output-on-failure
```

On a **QNX SDP 8.0 development host**, source the SDK environment first; then:

```sh
make -C qnx-target CC=qcc QNX_VARIANT=gcc_ntox86_64
```

Or use the CMake toolchain:

```sh
cmake -S qnx-target -B build/qnx8 -DCMAKE_TOOLCHAIN_FILE=cmake/qnx8.cmake -DQNX_ARCH=gcc_ntox86_64
```

```sh
cmake --build build/qnx8
```

Use `gcc_ntoaarch64le` for AArch64. Transfer the binary to your existing QNX Everywhere/QEMU target using your usual SDK workflow. A BSP/image is deliberately not downloaded or redistributed.

The target has two modes:

* **Default virtual-time mode** uses the same model as the Python emitter. It demonstrates nested IPC, multi-priority scheduling and deterministic deadlines; it does not invoke the scheduler to claim measured results.
* **`--live`** starts four real pthreads. A low-priority storage worker owns a mutex, a high-priority client synchronously calls a server, and medium-priority work competes for CPU. QNX uses actual `ChannelCreate`, `ConnectAttach`, `MsgSend`, `MsgReceive`, `MsgReply`, and channel cleanup. The broken case uses `_NTO_CHF_FIXED_PRIORITY` and `PTHREAD_PRIO_NONE`; the fixed case restores message inheritance and `PTHREAD_PRIO_INHERIT`. Each QNX thread requests a CPU0 runmask. A POSIX host uses a condition-variable request/reply channel. Failed RT policy/affinity requests are disclosed. Host live results need not exhibit inversion on a multicore, unprivileged scheduler.

```sh
./qnx-pulse-target --live --scenario inversion --output measured.json
```

Live userspace JSON records ownership, IPC and job timing. It **does not invent RUNNING/READY events or effective boosts**; CPU scheduling needs a real kernel capture. Requested FIFO priorities require appropriate target permissions. The experiment is bounded to roughly 12 ms storage CPU work, 2 ms server work and 80 ms competing CPU work; the client/server kernel IPC calls have 2-second timeouts. Workload values are educational and should not be used as a production timing guarantee.

### Native `.kev` path

Native `.kev` is a binary format, not JSON or CSV. QNX-Pulse **does not rename synthetic data to `.kev`**. It reads the QNX SDP `traceprinter` text export, handles cycle frequency/rollover, thread states, and QPULSE user strings. Import requires the **licensed QNX SDP utility**.

On an instrumented QNX target (`procnto-smp-instr`), in a shell with tracing permission, begin a short capture before the experiment:

```sh
tracelogger -n 10 -f /dev/shmem/pulse.kev &
```

```sh
./qnx-pulse-target --live --kernel-events --scenario inversion --output /dev/shmem/measured.json
```

Wait for `tracelogger` to finish before copying the `.kev` to the development host. Buffer count limits the capture, not a fixed time duration; adjust it to avoid ending before the experiment. Check event-loss/capture completeness in the SDK. The target inserts `QPULSE {...}` strings with `TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 1001, ...)` when `--kernel-events` is requested; a trace-ability failure is printed to stderr.

```sh
qnx-pulse import-kev pulse.kev --output native-trace.json
```

```sh
qnx-pulse analyze native-trace.json --output native-report.json
```

Alternatively: `traceprinter -f pulse.kev -o native.txt`, then `qnx-pulse analyze native.txt`. Keep the header and `CONTROL:TIME` records. Custom `traceprinter -p` layouts are not supported. `--cycles-per-sec` supplies a missing frequency and `--cpu-count` can retain unobserved idle cores. No SDK utilities are executed by a web upload; decoding is a separate local CLI operation.

Kernel-only captures often lack effective priorities, lock ownership, IPC peers and job deadlines. The analyzer reports those gaps and declines to infer inversion or deadline success from missing facts. SEND/REPLY state waits can still be measured; an observed READY transition proves unblocking, not necessarily successful reply. Read [trace semantics](docs/TRACE_FORMAT.md) before interpreting a partial capture.

## Inspect an IFS bootfile

```powershell
.venv/Scripts/python.exe -m qnx_pulse boot analyzer/qnx_pulse/data/broken.build --manifest analyzer/qnx_pulse/data/dependencies.json --check --output boot-report.json
```

Expected exit: **1**. Replace `broken.build` with `fixed.build` for exit **0**. The files are illustrative service contracts and must be adapted to a real BSP; the fictional sensor/control binaries are not packaged QNX drivers.

Checks cover script launch order, `waitfor`/`reopen`, foreground persistent services, missing executables, optional files, symlink resolution, PATH/LD_LIBRARY_PATH, and transitive shared-library dependencies. The explicit manifest maps a binary or SONAME to `needed`, `requires`, `provides`, and `daemon`. Obtain `needed` from the target ELF's DT_NEEDED table using your SDK's ELF tools; service device contracts are supplied by the author. A buildfile alone cannot reveal either.

```json
{
  "sensor-server": {
    "needed": ["libc.so", "libsensor.so.1"],
    "requires": ["/dev/ser1"],
    "provides": ["/dev/sensor"],
    "daemon": true
  },
  "libsensor.so.1": {"needed": ["libc.so"]}
}
```

This is a bounded static inspector, not a replacement for `mkifs` or a runtime loader. External scripts/includes, variable expansion, directory contents, dynamic mounts and target-specific device naming need independent verification. Missing manifest coverage is displayed explicitly. The web UI lets you edit both the script and manifest and rerun inspection without changing any local source file.

## Fix recommendations and BYOK

```powershell
.venv/Scripts/python.exe -m qnx_pulse recommend inversion-report.json
```

Rules run offline and are linked to finding IDs. The optional **Ask your model** panel sends a bounded findings/metrics summary to your specified OpenAI-compatible `/chat/completions` provider. It sends no raw trace or build script; summaries can still contain thread/resource names, so choose an appropriate provider. The key stays in memory and is cleared after the UI request. It is never saved in browser storage or reports. Provider failures fall back to deterministic recommendations; AI text cannot modify findings or execute a fix.

For CLI BYOK, set `QNX_PULSE_API_KEY` in your shell without committing it, then:

```sh
qnx-pulse recommend inversion-report.json --byok --base-url https://your-provider.example/v1 --model your-model
```

HTTPS is required except for a loopback provider. No API call happens without an explicit key/request. BYOK behavior is tested with mocked providers; no paid provider call is part of the acceptance suite.

## Validation and CI

```powershell
.venv/Scripts/python.exe scripts/verify.py
```

This runs pytest with warnings treated as errors, the TypeScript/Vite production build, and broken/corrected CLI gates. It writes reports to `artifacts/verification/`. Full coverage:

```powershell
.venv/Scripts/python.exe -m pytest --cov=qnx_pulse --cov-report=term-missing -W error
```

After building the C target:

```sh
python scripts/verify_target.py --command ./qnx-target/qnx-pulse-target
```

This checks eight exact C/Python JSON/CSV event comparisons, invalid arguments, and two measured thread/IPC runs. `.github/workflows/ci.yml` provides clean Linux acceptance with GCC/Make/CMake, plus Windows Python/frontend checks.

See [VALIDATION.md](VALIDATION.md) for the actually observed environment, browser checks and limitations. **A QNX SDK/guest is not installed in the build workspace: qcc compilation and native QNX capture are not claimed as tested.** Host C execution and synthetic trace validation do not substitute for target verification.

## API and local data

`GET /api/health`, `GET /api/demo?mode=broken|fixed`, `POST /api/analyze`, `POST /api/boot`, and `POST /api/recommend` are documented at `/docs` while the service runs. Requests use JSON (file contents as text), avoiding multipart dependencies. Trace limits are 16 MiB / 100,000 events; buildfiles are limited to 1 MiB; total requests to 20 MiB. Input errors return HTTP 422, oversize requests 413. UI imports, analysis, report export and offline fixes require no internet after installation.

The default service binds to loopback, stores uploads only in memory, and never executes uploaded scripts. Keep it local; there is no multi-user authentication layer. CORS development origins are localhost/127.0.0.1:5173. The application does not log API keys or uploaded bodies.

## QNX references

The native behavior follows QNX's primary documentation:

* [Message-driven priority inheritance](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/ipc_Priority_inheritance_messages.html): channel inheritance is the default; `_NTO_CHF_FIXED_PRIORITY` disables it. Inherited priority does not automatically revert on `MsgReply`.
* [Synchronous messaging states](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/ipc_Sync_messaging.html): SEND and REPLY are distinct phases of blocking.
* [traceprinter](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/traceprinter.html): licensed binary decoding, default event format, cycle headers.
* [TraceEvent](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/traceevent.html): user string markers.
* [TimerTimeout](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timertimeout.html): timeout must immediately precede the blocking kernel operation.
* [mkifs](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html) and [boot script syntax](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/nto_script.html): script order, background launch and IFS mappings.

MIT licensed. QNX is a trademark of its owner; QNX-Pulse is an independent project.
