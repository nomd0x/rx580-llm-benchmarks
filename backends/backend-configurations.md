# Backend investigation — AMD RX 580 (Polaris 20, `gfx803`)

Rule applied here: nothing is assumed supported. Each entry below records what was
actually executed on this machine and the output that decided the verdict.

---

## 1. llama.cpp — Vulkan (stock) — **primary backend**

| Field | Value |
|---|---|
| Repository | https://github.com/ggml-org/llama.cpp |
| Version | `1.1.0-dev`, build **b12823**, commit `3ab385146` |
| Distribution | official Linux x86_64 Vulkan prebuilt |
| Compiler | GCC 11.4.0 (as shipped by the prebuilt) |
| Vulkan driver | Mesa RADV 26.2.4, Vulkan API 1.4.354, `RADV POLARIS10` |
| Device pinning | `MESA_VK_DEVICE_SELECT=1002:67df` (RX 580 PCI id) |
| Required env | `GGML_VK_ALLOW_GRAPHICS_QUEUE=1` |

`llama-server --list-devices` on this machine:

```
Vulkan0: AMD Radeon RX 580 Series (RADV POLARIS10) (8192 MiB, ...)
Vulkan1: Intel(R) UHD Graphics 630 (CML GT2) (48065 MiB, ...)
```

Notes that matter for interpretation:

* **Flash attention is not available on this device.** The build logs
  `resolve_fused_ops: Flash Attention over K/V rows not supported, set to disabled`,
  so no FA numbers appear for Polaris here — it is not a flag that was forgotten.
* The RADV **graphics queue** path is required on Polaris; without
  `GGML_VK_ALLOW_GRAPHICS_QUEUE=1` the Vulkan backend fails to initialise a compute queue
  for these kernels.
* MoE expert tiering (`-ncmoe N`) is what makes a 12B-A2.5B model usable in 8 GB: the
  attention/shared tensors stay on the GPU and N layers' expert blocks live in system RAM.

Status: **works**, used for all official results.

---

## 2. llama.cpp — wackMall fork

| Field | Value |
|---|---|
| Repository | https://github.com/miltos22/llama-wackMall |
| Commit | `39d867bb676a492ed6a667a133d643315ac20474` (2026-08-06) |
| Version string | `version: 1 (39d867b)` |
| Compiler | GNU 16.2.1 |
| Build dir | `~/apps/llama.cpp-wackmall/build/bin` |

This fork changes the sampling/threading hot path. Measured on this card with the same
model (earlier session, single server, 64K, f16 KV):

| Workload | wackMall | stock b12823 |
|---|---|---|
| Decode (prose) | 40.0 t/s | 38.1 t/s |
| Tool-call JSON | 30.8 t/s | 34.5 t/s |
| Code copy | 36.9 t/s | 42.3 t/s |

Status: **works, not adopted**. It wins on plain prose generation but loses on structured
output and code copy, and its prompt processing is roughly half of stock (144 vs ~290 t/s
at the time of measurement), which dominates any agent workload.

---

## 3. ROCm / HIP — **not usable on this GPU** (verified, not assumed)

Installed: `rocm-core-7.1.1-4.fc44.x86_64`, ROCm clang 20, `amdgpu` kernel module loaded
(61 references).

Runtime probe:

```
$ rocminfo
ROCk module is loaded
hsa api call failure at: .../rocminfo.cc:1324
Call returned HSA_STATUS_ERROR: A generic error has occurred.
```

→ **No agent is enumerated.** The runtime cannot open the Polaris device at all.

Compiler probe (the one thing that *does* work):

```
$ /usr/lib64/rocm/llvm/bin/clang++ --offload-arch=gfx803 -x hip --cuda-device-only -c k.hip -o k.hsaco
$ ls -la k.hsaco
-rw-r--r--. 1 nomad nomad 7528 ... k.hsaco
```

→ Device code for `gfx803` still compiles, but with no HSA runtime agent and no
`hip-runtime-amd` package installed there is no path to execute it. ROCm 4.x was the last
release with Polaris support; the installed 7.1.x has none.

Verdict: **unsupported**. Any RX 580 ROCm guide found online that claims otherwise is
either pre-ROCm-5 or relies on an ad-hoc, non-reproducible library stack.

---

## 4. Strata (community engine, sometimes called "Stratum")

| Field | Value |
|---|---|
| Repository | https://github.com/Niko1221/Strata |
| Polaris status | **not supported** |

Its `setup.py` carries a hard allow-list — `AMD_ARCHS = ("gfx1100", "gfx1101", "gfx1200",
"gfx1201", "gfx1030", "gfx1031")` — and the documentation states other AMD architectures are
unsupported. It also targets a single model family (Qwen3.8-Flash-Next, 66–83 GB) and a
12 GB VRAM floor.

There *is* an open experimental request, issue **#2768**, asking for native RX 580 /
`gfx803` support via a project-local ROCm 6.3.4 port with a separately built gfx803
rocBLAS/Tensile library (draft PR #2765). That is build-from-source experimental work, not
a supported path, and it contradicts finding 3 (no working HSA agent for this card here).

Verdict: **not usable**. Recorded as a failed requirement rather than silently skipped.

---

## 5. CPU + GPU hybrid

Two forms were exercised:

* **`-ncmoe N`** (llama.cpp MoE expert offload): the production configuration. Keeps all
  attention/shared weights on the GPU and moves N layers' experts to system RAM. N=3 is the
  best measured compromise for this model.
* **`-ngl <n>` partial offload**: tested earlier in the session; inferior to `-ncmoe` for
  MoE models because it moves whole layers (attention included) to a 6-thread CPU.

Measured sweep at 64K (f16 KV, n-gram speculation on) shows the shape of the trade-off —
`-ncmoe` below 3 does not fit, above 3 only gets slower:

| `-ncmoe` | Decode (mean of 3 workloads) |
|---|---|
| 3 | **38.3 t/s** |
| 4 | 41.9 t/s (code-copy skewed) |
| 5 | ≤ 43 t/s peak but lower on tool calls |
| 8 | ≤ 43 t/s |
| 10 | ~30 t/s |

---

## 6. Everything else that was considered and rejected

| Option | Why not |
|---|---|
| ROCm/HIP builds of llama.cpp | See §3 — no HSA agent. |
| Vulkan on the Intel UHD 630 iGPU | Works, but 1.09 t/s decode when used as an MTP drafter over PCIe; not a viable main device. |
| MTP speculative head (`draft-mtp`) | Downloaded, quantized and measured: 84–97 % draft acceptance but decode **halved** (38.4 → 15.9 t/s), because the verify step is a multi-token batch on a compute-bound GPU. See §7. |
| EAGLE3 / small draft model | No draft model with Mellum's 98 304-token vocab exists. |
| n-gram speculation (`ngram-map-k4v`) | Works (+~8 % on real chat), but **excluded from official runs** because it exploits repetitive filler text and would inflate the numbers. |

---

## 7. Exploratory tuning measurements — not official results

These were measured in the same session with earlier ad-hoc launchers, **before** the benchmark
harness existed. Their raw logs were not retained in this repository, so no
`results/benchmark_results.csv` row exists for either of them, and they must not be compared
against the official 4K figures: different prompt, different sampling, and n-gram speculation
enabled in some of those runs.

| Configuration | Observation | Verdict |
|---|---|---|
| f16 KV vs `q4_0` KV at 64K | Peak decode **41.4 t/s in both**; prose 36.2 (q4_0) vs 38.0 (f16) | no throughput gain, quality risk → f16 kept |
| `-ncmoe 0` (all experts on GPU) | **8 098 / 8 192 MiB** used, no headroom for the desktop, slower prose | rejected → `-ncmoe 3` |

The `-ncmoe` sweep itself is in §5; MTP and iGPU numbers are in §6. Treat every figure in this
section and §5/§6 as `PARTIAL`/exploratory evidence, never as a reproducible headline number.
