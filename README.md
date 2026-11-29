# RX 580 8GB — LLM inference benchmarks

Reproducible measurements of how fast an **AMD Radeon RX 580 8GB** (Polaris 20, `gfx803`)
actually runs a modern 12B mixture-of-experts model with **llama.cpp on Vulkan**, at the two
context sizes that matter: a **4K chatbot** and a **64K agent**.

Everything here was measured on one machine, with the model populated to the stated size and
the token counts verified by the server's own tokenizer. Raw output, the exact commands and
the failures are all included.

**Model under test:** `Mellum2.1-12B-A2.5B-Thinking` — Q4_K_M, 7.6 GB, 28 layers,
64 experts / 8 active, 98 304-token vocabulary, sliding-window attention, native context
131 072.

---

## Headline

| Workload | Prompt processing | Generation | Verdict |
|---|---|---|---|
| **4K chatbot** (3 967 populated) | **374.0 t/s** | **38.3 t/s** | Works well. ~10.6 s to first token. |
| **64K agent** (65 407 populated) | 293 t/s while it lasted | — | ❌ **GPU hung at 29 % of prefill.** Documented in [Failures](#failed-configurations). |

The 64K result is a **failure, not a number**. The card fell off the bus during prompt
processing and needed a reboot; no generation speed at 64K is claimed.

---

## Chatbot Performance — 4K Context

**Context capacity 4 096** · populated **3 967** tokens · generated **128** · 1 warm-up +
**5 measured repetitions** · greedy decoding · full prefill on every repetition
(`cache_prompt: false`) · no speculative decoding · batch 512.

| Metric | Median | Min | Max | Std dev |
|---|---|---|---|---|
| Prompt processing | **374.04 t/s** | 372.21 | 375.14 | 1.21 |
| Token generation | **38.29 t/s** | 38.15 | 38.54 | 0.14 |
| Time to first token | **10 611 ms** | 10 580 | 10 664 | 33 |
| Peak VRAM | **7 846 MiB** / 8 192 | 7 843 | 7 938 | 45 |
| Peak server RSS | 1 206 MiB | 1 206 | 1 206 | 0 |
| Board power | 164 W | 164 | 164 | 0 |
| GPU temperature | 75 °C | 72 | 79 | 2.7 |

Run-to-run variation is **0.3 % on prefill and 0.4 % on decode** — the 4K figures are stable
enough to compare against.

Configuration:

```bash
llama-server -m Mellum2.1-12B-A2.5B-Thinking-Q4_K_M.gguf \
  -ngl 99 -c 4096 --device Vulkan0 --jinja --parallel 1 \
  -b 512 -ub 512 -t 6 -ncmoe 3 -ctk f16 -ctv f16 \
  --host 127.0.0.1 --port 8097
```

What this means in practice: a ~500-token answer arrives in roughly 13 s after a 10.6 s
wait for a 4K prompt — usable for chat, not for interactive autocomplete.

---

## AI Agent Performance — 64K Context

**Context capacity 65 536** · populated **65 407** tokens · generated **128** ·
1 warm-up + 5 repetitions requested.

The runtime accepted the full context (verified: `/props` reported `n_ctx = 65536`, the
prompt tokenized to **65 407** tokens, and the model was prefilling real tokens).

It did not finish. During the **first** (warm-up) prefill:

```
progress = 0.29  (18 944 / 65 407 tokens) at 293.3 t/s
amdgpu 0000:01:00.0: ring sdma1 timeout, signaled seq=224047, emitted seq=224049
amdgpu 0000:01:00.0: GPU reset begin!. Source: 1
amdgpu 0000:01:00.0: device lost from bus!
amdgpu 0000:01:00.0: GPU reset end with ret = -19
amdgpu 0000:01:00.0: GPU Recovery Failed: -19
amdgpu 0000:01:00.0: ring comp_1.1.0 timeout, signaled seq=133214, emitted seq=133216
```

Full log: [`results/raw/gpu-crash-20261128-1914.log`](results/raw/gpu-crash-20261128-1914.log),
server log: [`results/raw/ctx65536-stock-20261128-190404-server.log`](results/raw/ctx65536-stock-20261128-190404-server.log).

State at the moment of the hang: **7 880 MiB VRAM used of 8 192** (96 %), 100 % GPU
utilisation, ~164 W, 75 °C — i.e. the card was both memory-full and compute-saturated.
Recovery failed, so the device required a host reboot before any further Vulkan work.

**No 64K generation number is reported, and the context was not reduced to make the test
pass.** Whether this is a hard limit, a VRAM-headroom problem (only ~300 MiB left for the
desktop compositor) or a Polaris driver bug is unresolved; the retry plan is in
[Failures](#failed-configurations).

---

## Failed configurations

| Configuration | Outcome | Evidence |
|---|---|---|
| 64K prefill, `-ncmoe 3`, 7.88 GB VRAM | **GPU hang**, `device lost from bus`, recovery failed | `results/raw/gpu-crash-20261128-1914.log` |
| ROCm / HIP backend | No HSA agent: `rocminfo` → `HSA_STATUS_ERROR` | [backends](backends/backend-configurations.md) §3 |
| Strata engine | Polaris not in its `AMD_ARCHS` allow-list; 12 GB floor | backends §4 |
| MTP speculative head | Works (84–97 % acceptance) but **halves** decode: 38.4 → 15.9 t/s | backends §6 |
| MTP head on Intel iGPU | 1.09 t/s — PCIe-bound | backends §6 |
| KV cache `q4_0` (64K) | No speed gain, worse quality: 41.4 vs 41.4 t/s peak, prose 36.2 vs 38.0 | backends §6 |
| All-on-GPU `-ncmoe 0` | 8 098/8 192 MiB — no headroom for the desktop, prose slower | backends §6 |

Retry plan for 64K (needs a reboot first): `-ncmoe 6` to free ~0.5 GB of VRAM headroom,
`-ub 256` for smaller transfer batches, then a single-repetition stability probe before any
full five-repetition run.

---

## Backends

Only **llama.cpp Vulkan** produced results. Full investigation, versions, build flags and
rejection reasons: [`backends/backend-configurations.md`](backends/backend-configurations.md).

| Backend | Status |
|---|---|
| llama.cpp Vulkan b12823 (stock) | ✅ used for all results |
| llama.cpp wackMall fork `39d867b` | ⚠️ works; faster prose, ~half the prefill, worse structured output |
| ROCm / HIP | ❌ no runtime support for `gfx803` |
| Strata | ❌ architecture allow-list excludes Polaris |
| CPU+GPU hybrid (`-ncmoe`) | ✅ required to fit 12B in 8 GB |

---

## Hardware

AMD Radeon RX 580 8GB (Polaris 20, `gfx803`, device id `0x67df`), Mesa RADV 26.2.4,
Vulkan 1.4.354, Fedora 44, kernel 7.2.11, i5-10600K, 62 GiB RAM. Full inventory with probe
output: [`hardware/rx580.md`](hardware/rx580.md).

---

## Reproduction

```bash
# hardware inventory
./scripts/collect_hardware.sh

# official runs (each starts its own server, refuses to share the port)
./scripts/run_official.sh stock

# or individually
./scripts/benchmark.sh --ctx 4096  --reps 5 --warmup 1 --backend stock
./scripts/benchmark.sh --ctx 65536 --reps 5 --warmup 1 --backend stock

# rebuild the derived table and regenerate summaries + chart
python3 scripts/rebuild_csv.py
python3 scripts/analyze_results.py
```

Requirements: a llama.cpp Vulkan build at `../llama-vulkan/llama-b12823` (path set in
`scripts/benchmark.sh`), `GGML_VK_ALLOW_GRAPHICS_QUEUE=1`, and the GGUF in the path declared
at the top of that script. Methodology: [`methodology/benchmark-methodology.md`](methodology/benchmark-methodology.md).

## Repository layout

```
rx580-llm-benchmarks/
├── README.md
├── hardware/rx580.md
├── results/
│   ├── benchmark_results.csv        derived from raw JSON
│   ├── raw/                         every server log + per-run JSON (never overwritten)
│   └── summaries/                   summary.md, run-variation.csv, context-comparison.svg
├── scripts/
│   ├── benchmark.sh                 driver: one server, one context, N reps
│   ├── bench_client.py              tokenizer-verified prompt, timing + telemetry
│   ├── collect_hardware.sh
│   ├── rebuild_csv.py               raw JSON → CSV (quoting-safe)
│   ├── analyze_results.py           medians, spread, chart
│   └── run_official.sh              4K then 64K, sequentially
├── backends/backend-configurations.md
└── methodology/benchmark-methodology.md
```

## Scope and honesty notes

* **Not tested:** contexts other than 4 096 / 65 536 as official results; multi-slot serving;
  other models; Windows.
* **Not claimed:** any 64K generation speed. The prefill rate of 293 t/s is a *partial*
  measurement of a run that crashed, not a completed prefill result.
* The desktop session holds 0.6–0.8 GB of VRAM throughout, so the model's usable budget is
  ~7.4 GB, not 8.0 GB. This is the reason `-ncmoe 3` is used at all.
* Speculative decoding is excluded from official numbers because n-gram speculation feeds on
  repetitive filler text and would inflate decode artificially.
