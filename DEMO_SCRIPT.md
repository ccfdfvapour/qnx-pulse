# QNX-Pulse: five-minute demo

## Before recording

Use the installation instructions in README.md. Run the production server on a free loopback port (for example 8879) and open it at a 1440×1000 or larger viewport. Keep a second terminal at the repository root. Run `scripts/verify.py` before the presentation. No API key or QNX guest is needed for this host-based demonstration.

Prepare `inversion.json` with `python qnx-target/emit_trace.py --scenario inversion --output inversion.json`, and `fixed.csv` with the corresponding `--scenario fixed --format csv --output fixed.csv` command. Keep the window labelled **Synthetic fixture** visible; do not describe it as a recorded QNX benchmark.

## 0:00–0:35 · The problem

Say: “A high-priority control task misses every deadline. Increasing its priority cannot help if it is blocked behind a server. QNX-Pulse connects scheduling, message waits and boot dependencies so we can follow the cause.”

Show the four inversion spans, four deadline misses, p99 9.60 ms response and 9.30 ms longest IPC wait. Point out the **QNX 8.0** target and **Synthetic fixture** provenance.

## 0:35–1:35 · Follow the chain

Click the first shaded inversion span. The causal card identifies control-loop → sensor-server → storage-worker, with telemetry-compute interfering on core 0. Focus the selected span, hover READY and RUNNING states, and toggle IPC arrows. Filter for `storage`, then clear the filter.

Say: “The client is priority 30, but it cannot run. Its server waits for priority-5 storage. Priority-20 telemetry consumes the same core for 6.8 ms. This is observed lower-priority interference along a three-thread dependency chain.”

Point out SEND versus REPLY and the deadline marker. The sensor request has not received a reply until the storage dependency completes.

## 1:35–2:10 · A useful counterexample

Point to p99 jitter **0 µs** beside four missed deadlines.

Say: “Every response is equally late. Jitter is absolute deviation from the thread's median response, so it is zero. Deadline lateness is 5.6 ms. We report both instead of treating a flat distribution as a healthy system.”

## 2:10–2:55 · Inspect boot before booting

Open **IFS boot inspector**. Click the early `waitfor`, the foreground server and the missing library finding. Expand the dependency manifest.

Say: “The script waits for a device before its provider starts, launches a persistent server in the foreground, and omits a declared shared library. The tool uses explicit ELF/service metadata. Without that metadata it reports unknown coverage instead of guessing libraries.”

Select **Corrected baseline**. Show ordered providers/waits, background services and `libm.so`. Boot diagnostics are clear. Return to the scheduling tab: zero inversions, zero misses, 2.00 ms p99 response and 1.90 ms longest wait. Priority diamonds show propagated urgency.

Say: “QNX message inheritance is normally automatic. The broken C path explicitly opts out; the correction restores inheritance and uses a priority-inheritance mutex. The synthetic correction also moves independent telemetry to the second core. These are controlled lab timings; production fixes need a fresh target capture.”

## 2:55–3:50 · Make the improvement repeatable

In the terminal (activate the virtualenv first, or use its Python with `-m qnx_pulse`):

```sh
qnx-pulse check inversion.json --require-job-markers --output inversion-check.json
```

Show exit **1** and `check.failures`. Then:

```sh
qnx-pulse check fixed.csv --require-job-markers --fail-on warning --max-ipc-us 2000 --max-p99-jitter-us 100 --max-cpu-imbalance 0.5 --output fixed-check.json
```

Show exit **0**. PowerShell: inspect `$LASTEXITCODE` immediately after each command. POSIX: use `echo $?`. Tighten the IPC budget to 1000 µs to demonstrate that the same corrected trace can fail a stricter requirement.

## 3:50–4:25 · Recommendations without a cloud dependency

Switch back to the broken fixture, open **Fix recommendations**, and show rule-to-finding links. Open provider fields without entering a key.

Say: “Rules run offline. Bring your own compatible provider if you want an explanation. Only a bounded summary is sent, the key is held in memory, and a model cannot alter diagnostics or execute fixes.”

Do not expose a real key during recording. A live AI provider request is optional and was not used for deterministic acceptance tests.

## 4:25–5:00 · Real QNX path and tutorial

Show `qnx-target/pulse.c`: the QNX branch calls ChannelCreate, ConnectAttach, MsgSend, MsgReceive, MsgReply, and TraceEvent. Show qcc/CMake build instructions and `qnx-pulse import-kev pulse.kev --output native-trace.json`.

Say: “The host app supports QNX 8.0 development. It imports real kernel captures through the licensed SDP traceprinter utility. JSON and CSV are interchange formats, not fake binary kev files. This workspace validates host execution; native qcc compilation and QNX capture remain a separate SDK/guest step.”

Finish on **CODELAB.md**: learning outcomes, checkpoints, a deliberate zero-jitter trap, boot repair and CI assertions. Show the recorded test/build evidence in **VALIDATION.md**. Invite the viewer to import their own trace.

## Offline and failure fallback

If no compiler is installed, use `emit_trace.py`. If the backend is stopped, restart the foreground server and reload the exact localhost URL. If a provider is unavailable, retain offline recommendations. If a QNX guest is unavailable, present the labelled fixture and source/import path without claiming a target measurement. Never hide unknown-capture warnings to make a result look green.
