# Codelab: find the thread that stole your deadline

**A 35-minute hands-on tutorial for QNX-Pulse.** Target platform: QNX OS 8.0. Lab runtime: Windows, Linux or macOS host; QNX Everywhere/QEMU is an optional final exercise. No hardware or API key is needed for the core lab.

## What you will learn

By the end you will be able to explain a nested priority inversion, separate SEND/REPLY blocking from CPU execution, interpret deadline and jitter percentiles, repair declared IFS dependencies, and turn the result into a repeatable CI gate. You will also know which conclusions a kernel-only or incomplete capture cannot support.

### Prerequisites and success criteria

Install Python 3.10+, Node.js 20.19+ or 22.12+, npm, and a browser. A C compiler and the QNX SDK are optional. Work entirely in this repository. Commands below use ordinary-user PowerShell; on Linux/macOS replace `.venv/Scripts/python.exe` with `.venv/bin/python` and `python` with `python3` as needed. Each block is a separate command.

You succeed when the broken fixture returns exit 1, the corrected fixture returns exit 0, the UI explains the three-thread chain, and you can identify why a zero-jitter task can still miss every deadline.

## 1. Start your lab (5 minutes)

Create a dedicated environment:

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

Open **http://127.0.0.1:8879** and leave that terminal running. Use a second terminal for the remaining commands. No background services are installed. The page should say **Analyzer connected** and **Synthetic fixture**.

**Checkpoint:** the dashboard shows four priority inversions, four missed deadlines, p99 response 9.60 ms and longest IPC wait 9.30 ms. If it does not, reload the **Inversion + boot hazards** scenario.

## 2. Follow the wait instead of blaming the client (6 minutes)

The experiment contains five synthetic threads:

| Thread | Base priority | Role |
| --- | ---: | --- |
| control-loop | 30 | High-priority periodic client; 4 ms relative deadline |
| sensor-server | 10 | Server that calls storage synchronously |
| storage-worker | 5 | Low-priority leaf that must finish before the server can reply |
| telemetry-compute | 20 | Independent medium-priority CPU work |
| health-monitor | 8 | Brief background work on core 1 |

In each 12 ms period, sensor-server starts a storage request at 0.2 ms. The control job releases at 1.0 ms, calls sensor-server at 1.1 ms and waits until the response. At 1.2 ms, telemetry-compute starts running on core 0 while storage-worker remains READY.

1. Click the first hatched inversion span.
2. Read **Causal analysis**. The chain is `42:1 → 42:2 → 42:3`; `42:4` is the interferer.
3. Click the focus button beside the zoom controls. Zoom in further and pan with the slider.
4. Hover the storage READY bar and the telemetry RUNNING bar. They overlap on core 0.
5. Toggle **IPC arrows** and filter the thread list with `storage`.
6. Clear the filter and reset the view by selecting no timed finding or zooming out.

**Reasoning checkpoint:** why can the priority-30 client not preempt priority-20 telemetry? Because the client is blocked. Only the priority-5 leaf can make its dependency chain progress, and telemetry outranks that leaf. Increasing the client's configured priority alone cannot resolve the wait.

QNX normally supplies message-driven priority inheritance. The broken example models explicitly fixed-priority channels and missing mutex inheritance. The corrected example propagates effective priority through the chain. See the [QNX inheritance documentation](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/ipc_Priority_inheritance_messages.html).

## 3. Predict the fix, then compare it (4 minutes)

Before changing the scenario, predict the effect of these changes:

* Remove `_NTO_CHF_FIXED_PRIORITY` from synchronous server channels.
* Use `PTHREAD_PRIO_INHERIT` for the shared storage mutex.
* Move independent telemetry work to the other core when affinity permits.

Choose **Corrected baseline**. Priority-change diamonds mark boosts; the storage leaf runs early and the client completes at 3.0 ms, before its 5.0 ms absolute deadline.

**Checkpoint:** zero inversion spans, zero misses, 2.00 ms p99 response, 1.90 ms longest IPC wait, and no findings with the provided manifest. This is a controlled virtual schedule. It demonstrates what changed; it does not establish that an unmeasured QNX workload will achieve those timings.

## 4. Catch the zero-jitter trap (3 minutes)

Switch back to the broken scenario. Its p99 jitter is **0 µs**, while every job is late by **5,600 µs**. These values are compatible:

* Every control job has response time 9,600 µs.
* Median response is 9,600 µs, so each absolute deviation from that median is zero.
* The relative deadline is 4,000 µs, so each job is 5,600 µs late.

Export the report, then inspect `metrics.response`, `metrics.jitter`, `metrics.lateness`, and `metrics.jobs`. Percentiles show the distribution, while deadline misses test the contract.

**Try it:** edit a generated trace so one completion is 100 µs later and another 100 µs earlier, keeping events ordered and before the next period. Reanalyze and compare response jitter. Keep this experiment in a new file so the canonical fixture stays reproducible.

## 5. Repair a boot image before it boots (6 minutes)

In the broken scenario open **IFS boot inspector**. The manifest declares device/service dependencies and actual library names; the tool never guesses a binary's ELF dependencies.

There are four findings:

1. `waitfor /dev/sensor` occurs before its declared provider starts.
2. `sensor-server` requires `/dev/ser1` without an earlier wait.
3. `sensor-server` is a persistent service launched in the foreground.
4. `control-loop` needs `libm.so`, which is absent from the image.

Change the script portion to this order:

```text
devc-ser8250 &
waitfor /dev/ser1 5
sensor-server &
waitfor /dev/sensor 5
control-loop &
```

Add `libm.so` to the file list after the closing brace, then click **Inspect image**. Do not put the file declaration inside the boot script; there it would be interpreted as a command.

**Checkpoint:** boot diagnostics show zero findings. The trace hazards remain because editing a boot script does not retroactively change a recorded schedule. Switch to **Scheduling timeline** to verify this distinction.

Open **Edit dependency manifest** and inspect `needed`, `requires`, `provides` and `daemon`. In your own project, derive `needed` from target ELF DT_NEEDED data and declare the resource-manager contracts. Removing metadata reduces coverage; it is not a fix.

The demo uses illustrative sensor/control services. Adapt driver commands and addresses to a real QNX BSP before building an image. Use `mkifs` to validate the actual image build. [QNX boot script syntax](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/nto_script.html) explains foreground/background processes and waits.

## 6. Turn the diagnosis into a CI contract (5 minutes)

Emit a broken trace with the compiler-free fallback:

```powershell
python qnx-target/emit_trace.py --scenario inversion --output inversion.json
```

```powershell
.venv/Scripts/python.exe -m qnx_pulse check inversion.json --require-job-markers --output inversion-check.json
```

Inspect the process exit code immediately:

```powershell
$LASTEXITCODE
```

Expected: **1**. The JSON contains `check.passed: false` and the observed failures. On POSIX shells use `echo $?` immediately after the check command.

Emit the corrected trace:

```powershell
python qnx-target/emit_trace.py --scenario fixed --format csv --output fixed.csv
```

```powershell
.venv/Scripts/python.exe -m qnx_pulse check fixed.csv --require-job-markers --fail-on warning --max-p99-jitter-us 100 --max-ipc-us 2000 --max-cpu-imbalance 0.5 --output fixed-check.json
```

```powershell
$LASTEXITCODE
```

Expected: **0**. Now change `--max-ipc-us` to **1000** and rerun: expected **1**, since the corrected longest IPC wait is 1,900 µs. A fix can remove priority inversion while still violating a tighter application budget.

For a real project, capture the workload under the same stimulus, preserve the capture and job metadata, and set budgets derived from its requirements. A green synthetic lab does not replace workload-specific evidence.

## 7. Run the real C threads (optional, 5–10 minutes)

With a POSIX GCC toolchain, from the repository root:

```sh
make -C qnx-target CC=gcc
```

```sh
./qnx-target/qnx-pulse-target --live --scenario inversion --output measured.json
```

```sh
qnx-pulse analyze measured.json --output measured-report.json
```

The host uses real pthreads and a mutex/condition-variable channel. Unprivileged SCHED_FIFO requests may fail; this is disclosed, and results are scheduler-dependent. Userspace markers measure elapsed IPC/job timing and ownership, not exact CPU scheduling. That is why the native QNX kernel capture is valuable.

On QNX, build with `qcc` and the SDK toolchain described in the README, then begin a short `tracelogger` capture and run the binary with `--live --kernel-events`. The QNX path uses actual message channels and MsgSend/MsgReceive/MsgReply. After the logger finishes, transfer the `.kev` to your SDK host:

```sh
qnx-pulse import-kev pulse.kev --output native-trace.json
```

```sh
qnx-pulse check native-trace.json --require-job-markers --output native-check.json
```

Preserve trace headers and rollover records. A kernel-only capture without job markers cannot prove deadlines; unknown owner/priority data cannot prove inversion. The importer reports limitations instead of filling gaps with guessed events. QNX compilation and native capture need your licensed SDK/guest and are not part of the host-only validation evidence.

## 8. Explain the fix without sending your capture (optional)

Open **Fix recommendations**. Deterministic rules already work offline. If you choose to use a model, enter your provider base URL, model and API key, then click **Explain findings**. This sends a bounded summary, not raw traces or boot scripts. Keys are not persisted; the UI clears the key after the request. Summary names may still be sensitive, so use a suitable provider.

Do not paste a key into a report, a command-line argument or a committed file. A provider failure retains the offline rules. AI output cannot change a finding or apply code automatically.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| UI says analyzer unavailable | Start the server with `--frontend frontend/dist` and open its exact URL; check the chosen port is free |
| Vite dev UI cannot connect | API default is 8765; adjust `frontend/vite.config.ts` if you change that port |
| `qnx-pulse` not found | Use the full virtualenv Python with `-m qnx_pulse`, or activate that environment |
| pytest crashes in an unrelated plugin | Use the dedicated `.venv`; avoid a shared Conda environment with shell plugins |
| Binary `.kev` rejected by upload | Run `import-kev` with licensed SDP `traceprinter`, then import JSON |
| Cycle frequency missing | Keep the printer header or provide `--cycles-per-sec` |
| Missing-library checks show unknown coverage | Add the explicit dependency manifest; the tool does not run ELF binaries |
| RT priorities unavailable on host | Use the deterministic lab or an appropriately configured QNX target; no privilege changes are required for the lab |
| Corrected result still fails | Read `check.failures`; application budgets may be stricter than the demonstration defaults |

## Final exercise and cleanup

Run `.venv/Scripts/python.exe scripts/verify.py` (or the POSIX virtualenv equivalent). It runs tests, builds the UI, and verifies both expected CI outcomes. Compare your conclusions with [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

Explain these three statements to a teammate: a blocked high-priority client cannot preempt anything; zero jitter does not imply met deadlines; and missing dependency metadata is not evidence of a complete boot image.

Stop the server with Ctrl+C when finished. Generated lab captures/reports can be removed individually. No system services, network settings, target images or global proxy settings are changed by the lab. See [LICENSE](LICENSE) for reuse terms and [docs/TRACE_FORMAT.md](docs/TRACE_FORMAT.md) for the exact model boundaries.
