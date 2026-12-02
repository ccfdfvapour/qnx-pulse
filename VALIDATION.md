# Observed validation

Validated in this workspace on **2026-12-02**, Windows host, Python **3.10.9** in `.venv`, Node **24.20.0**, npm **11.19.0**. Generated reports and locally downloaded build tools are inside the workspace and ignored by Git. No QNX SDK, guest, or paid AI provider was used.

## Results

| Check | Observed result |
| --- | --- |
| `python -m pytest -q -W error --cov=qnx_pulse` using `.venv` | **110 passed**, zero failures, zero warnings; **97%** statement coverage |
| `npm run build` in `frontend/` | TypeScript and Vite **pass**, zero errors |
| CLI broken trace + broken bootfile + explicit manifest | Exit **1**, as required for hazards |
| CLI corrected trace + corrected bootfile + explicit manifest | Exit **0** |
| Strict corrected budgets: IPC 2,000 µs, p99 jitter 100 µs, imbalance 0.5, no misses | Exit **0** |
| Tightened corrected IPC budget of 1,000 µs | Exit **1** |
| Built C executable versus Python emitter | **8 exact normalized trace comparisons** pass (both scenarios × 1/4 cycles × JSON/CSV) |
| Built C invalid-argument cases | **4** reject with exit **2** |
| Measured C host threads/IPC, inversion and fixed modes | **2** runs complete with four threads, one paired job and a completed synchronous request/reply each |
| CMake build | **Pass** using the local Clang/Zig cross compiler targeting Linux musl |
| CTest | **2/2 pass**, Linux executables run through a local WSL emulator wrapper |
| Wheel packaging | **Pass**; the wheel contains the CLI and all three demo data resources |
| `.venv` dependency consistency | `pip check`: no broken requirements |
| Browser production UI | Desktop **1440×1120**, narrow screen **390×844** checked |
| Browser console on the final built UI | **0 errors, 0 warnings** observed |
| Narrow-screen document width | Viewport **390 px**, document scroll width **390 px** (the timeline has its own horizontal scroll region) |

The C build uses **Zig 0.13.0 / Clang 18.1.6**, `-std=c11 -Wall -Wextra -Wpedantic -Werror -O2 -pthread`, and a Linux musl target. The executable runs in the existing WSL distribution. CMake **3.31.6** and Ninja **1.11.1** were downloaded under `artifacts/tools/`; the CMake tests use a local wrapper to translate Windows paths to WSL paths. This validates the POSIX C source and CMake build on the available environment. It does **not** claim a local GCC, MinGW, or qcc run. The supplied CI workflow defines GCC/Make/CMake acceptance on Linux, but no remote CI run is claimed.

The measured unprivileged WSL runs reported that SCHED_FIFO requests were denied. This is expected host fallback behavior and was retained in the trace warnings. Their timings are not used as QNX performance results, and a multicore normal scheduler need not reproduce the intended inversion. Deterministic scenarios are virtual-time fixtures, clearly marked `synthetic-*`.

## Browser workflow exercised

* Loaded the broken demo and verified four inversion spans, four misses, 9.60 ms p99 response and the nested causal chain.
* Switched to the corrected demo and verified zero findings, 2.00 ms p99 response and 1.90 ms longest IPC wait.
* Opened the IFS inspector, inspected script order/image entries, and reran inspection on the corrected file.
* Opened offline recommendations and the BYOK form without sending a key or making a paid request.
* Used timeline zoom, thread filtering, a clickable inversion highlight and the focus control.
* Imported `artifacts/verification/fixed.json` using the real browser file chooser, analyzed it through the API, and exported a valid `qnx-pulse.report/v1` JSON with zero findings.
* Inspected desktop and narrow-screen screenshots. Browser artifacts are under `output/playwright/`; the downloaded report and transient snapshots are under `.playwright-cli/`.

## Reproduce the acceptance checks

Ordinary-user PowerShell, repository root:

```powershell
.venv/Scripts/python.exe scripts/verify.py
```

For coverage and machine-readable reports:

```powershell
.venv/Scripts/python.exe -m pytest -q -W error --cov=qnx_pulse --cov-report=term-missing --cov-report=xml:artifacts/verification/coverage.xml --junitxml=artifacts/verification/pytest.xml
```

With a locally built host C target, run `python scripts/verify_target.py --command PATH_TO_TARGET`. The script prints an explicit pass summary after exercising parity, invalid input and measured threads. On this Windows host, the command prefix was `wsl -d ResearchKB-20261014 --exec /mnt/f/code/remote_server_control/competitions/05_qnx_pulse/artifacts/cmake-linux/qnx-pulse-target`.

## Verification boundaries

**QNX 8.0/qcc build, MinGW build, native QNX execution and binary `.kev` decoding have not been run here**, because their toolchains/guest are unavailable. The QNX API paths follow primary documentation linked from README.md. The native text adapter is covered by generated representative fixtures, including actual `USREVENT:EVENT:1001 STR:` spelling, thread priorities/states, multiline records, and 32-bit cycle rollover. It still needs validation against your SDK/guest capture. No `.kev` file or hardware timing result has been fabricated.

BYOK success, redaction, provider-failure fallback and invalid-provider behavior use mocked HTTP responses. Actual provider compatibility depends on its Chat Completions endpoint and selected model. The IFS inspector checks explicit metadata and a documented subset of buildfile syntax; no real image is built and no target ELF loader is executed by these tests.
