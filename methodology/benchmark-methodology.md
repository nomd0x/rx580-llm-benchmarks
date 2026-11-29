# Benchmark methodology

## Two configurations only

| | Chatbot | AI agent |
|---|---|---|
| Context capacity (`-c`) | **4096** | **65536** |
| Populated before generation (target) | 3968 tokens | 65408 tokens |
| Populated before generation (achieved) | **3967** | **65407** |
| Generated | 128 tokens | 128 tokens |
| Tokens actually used of capacity | 4095 / 4096 | 65535 / 65536 |
| Repetitions | 5 (+1 warm-up) | 5 (+1 warm-up) |
| Batch size (`-b` / `-ub`) | 512 / 512 | 512 / **64** |
| MoE experts kept on CPU (`-ncmoe`) | 3 | 8 |

Capacity is split as *capacity − 128 populated + 128 generated* so that prompt and output
together fill the context. The achieved populated count lands **one token short** of the target
(3967 vs 3968, 65407 vs 65408): the prompt is a prefix of a fixed filler word list, and the
tokenizer cannot always land exactly on the target, so `bench_client.py` binary-searches for the
longest prefix **≤ target** and stores what it actually achieved. The prompt length reported
anywhere in this repository is that measured count — never prompt + output.

No intermediate context size (8K, 16K, 32K) is part of the official results. Any such run
that appears under `results/raw/` is a diagnostic and is labelled as non-official.

### The 64K configuration differs from the 4K one, and why

The 64K column is not the 4K configuration with a bigger `-c`. Micro-batch 512 hung the GPU at
29 % of prefill, 256 at 62 %, 128 at 93 %; `-ub 64` with one more MoE layer's experts on the CPU
(`-ncmoe 8`) completed. Both settings are recorded for every run (the `gpu_layers` column carries
`-ncmoe`, the `cmd` metadata carries the full argument list) and the hangs are documented with
server and kernel logs in `results/raw/`. Nothing else differs — same model, quantization,
backend, `-c 65536`, f16 KV cache, greedy decoding at temperature 0, 128 generated tokens, no
speculative decoding.

Consequence for comparison: the 64K numbers pay for the smaller micro-batch and the extra CPU
offload. They are not the fastest this card could process a 65K prompt in the abstract; they are
the fastest that finished without hanging the GPU, and both configurations are stated side by
side so the difference is not hidden.

## Why the numbers are honest

1. **Populated, not just allocated.** `scripts/benchmark.sh` refuses to continue unless
   `/props` reports the requested `n_ctx`, and `scripts/bench_client.py` builds the prompt,
   tokenizes it with the *server's own tokenizer* (`/tokenize`), and binary-searches the
   word count until the token count equals the target. The achieved count is printed and
   stored (`prompt_tokens_verified`, `populated_context`).
2. **Prefill is never skipped.** Every request sets `"cache_prompt": false` and `n_keep: 0`,
   so each repetition pays a full prefill of the whole populated context. Warm-cache
   repeats would otherwise report absurd prompt-processing speeds.
3. **Speculation is off.** Official runs use `--spec-type none`. The tuned day-to-day
   server uses `ngram-map-k4v`, which can inflate decode on repetitive filler text and
   would make the comparison meaningless. Speculative results are reported separately as
   an experiment, clearly labelled.
4. **Prompt and decode are measured separately** using the server's own `timings` block
   (`prompt_per_second`, `predicted_per_second`), not derived from wall clock.
5. **Greedy decoding** (`temperature 0`, `top_k 1`, `ignore_eos`) so that all repetitions
   generate exactly 128 tokens and decode speed is comparable.
6. **Warm-up is discarded.** One full request runs before the five measured ones.
7. **Nothing is re-tested on a busy GPU.** The driver aborts if anything already answers on
   the benchmark port, so two servers can never share the 8 GB card.

## How spread is reported

`results/summaries/run-variation.csv` reports, per metric, `n`, median, min, max, standard
deviation and `spread_pct` (peak-to-peak: `(max − min) / median`). The README quotes the
**relative standard deviation** (`stdev / median`) and always next to the peak-to-peak figure,
so the two are never confused.

Telemetry (`peak_vram_mb`, `peak_ram_mb`, `power_w`, `temperature_c`) is sampled at 2 Hz while
a request is in flight, so those values are maxima of sensor samples, not run averages.

## What is recorded per repetition

* `pp_tokens_sec`, `tg_tokens_sec` (median/min/max/stdev computed by `analyze_results.py`)
* prefill ms and decode ms straight from the server
* time to first token (measured in the streaming client)
* peak VRAM (`mem_info_vram_used`, sampled at 2 Hz)
* peak server RSS from `/proc/<pid>/status`
* peak GPU utilisation (`gpu_busy_percent`), temperature and board power (`hwmon`)

## Environment

* Fixed desktop: the KDE session holds roughly 0.6–0.8 GB of VRAM throughout, so the
  usable budget for the model is ~7.4 GB, not 8.0 GB. This is stated rather than hidden.
* Clocks are left at the stock vBIOS curve; no overclocking, no manual power limits.
* The card is identified by PCI ID in `hardware/rx580.md` and the Vulkan device is pinned
  with `MESA_VK_DEVICE_SELECT=1002:67df` so the Intel iGPU can never be picked up by
  accident.

## Failure policy

A failing configuration is recorded as a failure in `backends/backend-configurations.md`
with the actual error text. The context is **never** silently reduced to make a test pass.
