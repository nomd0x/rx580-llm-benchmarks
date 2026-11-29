#!/usr/bin/env python3
"""Rebuild results/benchmark_results.csv from results/raw/*.json.

The raw JSON files are the source of truth; the CSV is a derived view. This keeps
the table correct even if an older client wrote an unquoted field.

Only the two official context sizes are included unless --all is passed
(non-official runs, e.g. the 512-token smoke test, stay in raw/ only).
Single-repetition stability probes (`*-probe*.json`, no warm-up) are exploratory by
definition and are excluded the same way; they remain in raw/ as evidence.
"""
import argparse, csv, glob, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLS = ["date", "gpu", "model", "quantization", "backend", "backend_version",
        "context_capacity", "populated_context", "prompt_tokens",
        "generated_tokens", "repetition", "pp_tokens_sec", "tg_tokens_sec",
        "peak_vram_mb", "peak_ram_mb", "power_w", "temperature_c",
        "gpu_layers", "status"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="include non-official contexts")
    ap.add_argument("--out", default=os.path.join(ROOT, "results",
                                                  "benchmark_results.csv"))
    a = ap.parse_args()

    rows = []
    for path in sorted(glob.glob(os.path.join(ROOT, "results", "raw", "*.json"))):
        try:
            d = json.load(open(path))
        except Exception:
            continue
        meta = d.get("meta") or {}
        ctx = int(meta.get("context_capacity") or 0)
        if not a.all and ctx not in (4096, 65536):
            continue
        if not a.all and "-probe" in os.path.basename(path):
            continue
        date = os.path.basename(path).split("-ctx")[0]
        runs = [r for r in d.get("runs", []) if not r.get("warmup")]
        if not runs:
            continue
        # date from file: ctx4096-stock-YYYYMMDD-HHMMSS.json
        parts = os.path.basename(path).replace(".json", "").split("-")
        stamp = "-".join(parts[-2:])
        iso = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}"
        for r in runs:
            rows.append([
                iso, meta.get("gpu", ""), meta.get("model", ""),
                meta.get("quantization", ""), meta.get("backend", ""),
                meta.get("backend_version", ""), ctx,
                d.get("prompt_tokens_verified"),
                r.get("prompt_tokens"), r.get("generated_tokens"),
                r.get("repetition"),
                round(r.get("pp_tokens_sec") or 0, 2),
                round(r.get("tg_tokens_sec") or 0, 2),
                round(r.get("peak_vram_mb") or 0), round(r.get("peak_ram_mb") or 0),
                round(r.get("power_w") or 0, 1), round(r.get("temperature_c") or 0),
                meta.get("gpu_layers", ""), "ok",
            ])

    rows.sort(key=lambda r: (r[6], r[0]))
    with open(a.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLS)
        w.writerows(rows)
    print(f"rebuilt {a.out}: {len(rows)} rows")


if __name__ == "__main__":
    main()
