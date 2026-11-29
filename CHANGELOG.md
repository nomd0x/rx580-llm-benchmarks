# Changelog

All benchmark results in this repository are append-only. Corrections are recorded here with
the reason, and invalidated measurements are kept rather than deleted.

## v0.3 — 2026-11-29

### Added — 64K agent context (VERIFIED)

* **64K result:** 5 measured repetitions after 1 warm-up, 65 407 populated tokens, 128 generated.
  Prefill median **79.14 t/s** (78.92–80.00, sd 0.42), decode median **26.77 t/s**
  (26.75–26.91, sd 0.07), TTFT **826 516 ms**, peak VRAM **7 601 MiB**, peak RSS
  **2 510 MiB**, **157.5 W**, **86 °C**. Raw evidence:
  `results/raw/ctx65536-stock-official64-20261128-213656.json` and its server log.
* **Working 64K configuration:** `-ncmoe 8` with `-ub 64`. A single-repetition probe with the
  same flags completed first (`results/raw/ctx65536-stock-probe3-20261128-212146.json`), and the
  official five-repetition run then reproduced it within 1.4 %.
* The 64K row enters `results/benchmark_results.csv` (now 10 verified rows: 5 × 4K, 5 × 64K),
  and `results/summaries/` was regenerated — the chart no longer draws an empty 64K slot.

### Changed

* README 64K section rebuilt around the verified result: metric table, exact configuration, what
  it means in practice, and the three hangs kept beneath it as the reason `-ub 64` is
  load-bearing. Headline, status line and scope notes updated; version bumped to v0.3.
* `scripts/run_official.sh` now runs the 64K pass with `--ncmoe 8 -- -ub 64`. It previously used
  the 4K flags, which hang this card — anyone reproducing from the old script would have wedged
  their GPU.
* `scripts/rebuild_csv.py` now excludes `*-probe*.json` from the published table unless `--all`
  is passed: single-repetition stability probes are exploratory by definition and stay in
  `raw/` as evidence.
* Methodology: the batch/offload row now reads 512 / **64** with `-ncmoe` 8 for 64K, plus a
  section explaining the deviation, why it was necessary and what it costs.

### Notes

* The v0.2 failure entries stand as recorded. Those configurations did hang the card; they were
  superseded by `-ub 64`, not mistaken.

## v0.2 — 2026-11-29

### Failed — 64K agent context, attempts 2 and 3

The v0.1 retry plan was executed twice after host reboots. Both attempts hung the GPU and
needed a power cycle; no 64K result exists.

* **Attempt 2** — `-ncmoe 6 -ub 256`, 7 790 MiB at load: prefill reached **40 448 / 65 407
  tokens (62 %)** at 292.8 → 180.0 t/s over 224.8 s, then `ring sdma0 timeout` →
  `device lost from bus!` → `GPU Recovery Failed: -19` at 20:44:42. Evidence:
  `results/raw/ctx65536-stock-probe-20261128-204045-server.log`,
  `results/raw/gpu-crash-20261128-2044.log`.
* **Attempt 3** — `-ncmoe 8 -ub 128`, 7 396 MiB at load: prefill reached **60 928 / 65 407
  tokens (93 %)** at 177.8 → 111.8 t/s after 9 min 12 s, then `ring gfx timeout`
  (`seq=533495`) with an amdgpu coredump, same `-19` reset failure at 20:57:16. Evidence:
  `results/raw/ctx65536-stock-probe2-20261128-204756-server.log`,
  `results/raw/gpu-crash-20261128-2057.log`.
* Trend across all three attempts: 29 % → 62 % → 93 % as VRAM headroom rose (~300 → ~800 MiB
  free) and the batch size fell (512 → 256 → 128), while starting prefill throughput fell
  419 → 293 → 178 t/s. No allocation or Vulkan error in any log: each hang is a kernel ring
  timeout during otherwise normal prefill progress.

### Added

* `LICENSE` — MIT, covers `scripts/`. `LICENSE-RESULTS` — CC BY 4.0, covers results and
  documentation. The README now has a licence section explaining the split.
* Per-attempt 64K evidence: two additional server logs and two additional kernel logs in
  `results/raw/`.

### Changed

* README 64K section rewritten around three failed attempts: per-attempt table (flags, VRAM at
  load, prefill progress, rate, hang), what the three attempts establish, and untested next
  steps. Headline, status line, failed-configuration table and scope notes now say "three
  attempts, no 64K number" rather than "blocked on a reboot". Version bumped to v0.2.

## v0.1 — 2026-11-28 / 2026-11-29 — preliminary

First measured release. One card, one model, one backend, two context sizes.

### Added

* Benchmark harness: `scripts/benchmark.sh` (one server, one context, N repetitions),
  `scripts/bench_client.py` (tokenizer-verified populated context, full prefill every
  repetition, prefill/decode from the server's own `timings`, 2 Hz VRAM/RSS/power/temperature
  sampling), `scripts/run_official.sh` (4K then 64K, sequential).
* `scripts/rebuild_csv.py` — rebuilds the published table from the raw JSON, which is the
  source of truth.
* `scripts/analyze_results.py` — medians, spread, `summary.md`, `run-variation.csv`,
  `context-comparison.svg`.
* `scripts/collect_hardware.sh` — hardware/software inventory plus raw probe dump.
* **4K chatbot result (VERIFIED):** 5 measured repetitions after 1 warm-up, 3 967 populated
  tokens, 128 generated, prefill median **374.04 t/s**, decode median **38.29 t/s**, TTFT
  **10 611 ms**, peak VRAM **7 846 MiB**, peak RSS **1 206 MiB**, **164 W**, **75 °C**.
* Raw evidence: every server log, every per-repetition JSON, the hardware probe dump and both
  kernel reset sequences (`results/raw/`).
* Backend investigation with executed probes: llama.cpp Vulkan (stock), the wackMall fork,
  ROCm/HIP, Strata, CPU+GPU hybrid, MTP speculation, n-gram speculation.

### Failed

* **64K agent configuration (FAILED).** Context verified at 65 536, prompt tokenized to
  65 407, prefill reached 18 944 tokens (29 %) at 293.3 t/s, then
  `ring sdma1 timeout` → `device lost from bus` → `GPU Recovery Failed: -19`. Killing the
  wedged process caused a second round of resets (`sdma0`, `gfx`, `comp_1.1.0`, `sdma1`).
  The card never recovered; it still holds 7 881 MiB and blocks Vulkan enumeration in
  uninterruptible sleep. No 64K number is published, and the context was not reduced to obtain
  one. Retry (`-ncmoe 6`, `-ub 256`) is blocked on a host reboot.
* **ROCm/HIP (UNSUPPORTED).** No HSA agent (`rocminfo` → `HSA_STATUS_ERROR`), `hip-runtime-amd`
  not installed. `gfx803` device code still compiles with an explicit `--offload-arch`, which
  is not the same as a working runtime.
* **Strata (UNSUPPORTED).** Polaris is outside its `AMD_ARCHS` allow-list; 12 GB VRAM floor.

### Corrected

* **CSV column shift.** The first writer emitted the GPU string
  `AMD Radeon RX 580 8GB (Polaris 20, RADV)` unquoted, so every column after it moved by one.
  Fixed by writing through Python's `csv` module; `results/benchmark_results.csv` was rebuilt
  from the raw JSON (the raw files were never edited). 5 rows, quoting verified.
* **Hardware document — ROCm rows.** `hardware/rx580.md` said `ROCm: not installed` and
  `rocm-smi not available`. Both were wrong: `rocm-core 7.1.1`, `rocminfo 7.1.0` and
  `rocm-smi 7.1.1` are installed, and `rocm-smi` *does* enumerate the card. The failing layer
  is the HSA compute runtime, and `hip-runtime-amd` is the missing package. The generator's
  version detection (`/opt/rocm/.info/version`, which distro packages do not ship) was fixed to
  fall back to `rpm`, and the probe section now records both layers separately.
* **Hardware document — lspci line.** The inventory listed the Intel iGPU instead of the card
  under test; replaced with `01:00.0 ... Ellesmere ... (rev e7)`, PCI id `0000:01:00.0`.
* **Context accounting.** The methodology claimed the run fills the whole context
  (`4096` / `65536` tokens). Measured totals are 4 095 and 65 535: the prompt binary-search
  lands one token below the 3 968 / 65 408 target because the tokenizer cannot always hit an
  exact count. The methodology now states target, achieved and actual total separately.
* **Variation figures.** The README quoted "0.3 % / 0.4 %" without saying which statistic.
  Those are relative standard deviations; the peak-to-peak spreads are 0.78 % and 1.02 %.
  Both are now stated, labelled, and defined in the methodology.
* **Chart.** `context-comparison.svg` drew a 4K-only panel under a "4K vs 64K" heading, with no
  indication that 64K was missing. Missing configurations are now drawn as an explicit dashed
  "no data" slot, and the README embeds the chart with that explanation.

### Notes

* Speculative decoding is excluded from official runs (`--spec-type none`): n-gram speculation
  feeds on repetitive filler and would inflate decode. Figures measured with it are labelled as
  exploratory in `backends/backend-configurations.md`.
* `-ncmoe`, wackMall and MTP numbers quoted in the backend document are exploratory
  single-workload measurements, not official repetitions, and are marked as such.
* GPU offload path: `-ngl 99` with `-ncmoe 3`, f16 KV cache. Flash attention is unavailable on
  this device (RADV reports it unsupported for K/V rows), so it is not a missing flag.
