#!/usr/bin/env python3
"""Measure one configured llama-server instance at an exact populated context.

Sends N tokens of filler prompt (verified with the server's own tokenizer),
generates 128 tokens, and records prefill/decode separately plus GPU telemetry.

The prompt is *not* cached between repetitions: every repetition pays a full
prefill, which is what makes prompt-processing numbers honest. Speculative
decoding must be OFF for official runs (see methodology), because n-gram
speculation inflates decode on repetitive filler.
"""
import argparse, csv, json, os, random, statistics, sys, threading, time
import urllib.request

WORDS = """amber anchor basin beacon bramble cable canyon cedar chamber cinder
clover cobalt copper coral crater crimson crystal dagger delta dune ember falcon
fathom fern flint forge fossil foyer garnet gasket glacier granite gravel grove
harbor hazel heather hollow indigo inlet ivory jasper juniper kettle lagoon
lantern lattice ledger lichen lilac linen lucent lumen marble meadow mesa
meteor mica midnight mineral mirror mist mosaic moss nectar nickel nomad north
oak onyx orchard osprey outcrop oxide paddle parlor pebble pelvis pepper peridot
petal pewter pier pine pivot plateau plume pollen prairie prism quartz quill
raven reef ridge rivet rubble saffron sage sallow satin scarlet sediment shale
sierra slate socket sorrel spire spruce steel stucco summit swallow tamarind
tangle taper thicket thistle timber topaz torrent trellis tundra umber valley
vapor velvet verdant vesper vessel vintner violet wagon walnut wattle willow
windlass winter wren yarrow zephyr zinc zinnia""".split()


class Sampler(threading.Thread):
    """Polls amdgpu sysfs + server RSS while a request is in flight."""

    def __init__(self, card_dev, hwmon, pid, interval=0.5):
        super().__init__(daemon=True)
        self.card_dev, self.hwmon, self.pid = card_dev, hwmon, pid
        self.interval = interval
        self.stop_flag = threading.Event()
        self.vram, self.busy, self.temp, self.power, self.rss = [], [], [], [], []

    def _read(self, path, scale=1):
        try:
            with open(path) as fh:
                return int(fh.read().strip()) / scale
        except Exception:
            return None

    def run(self):
        while not self.stop_flag.is_set():
            v = self._read(f"{self.card_dev}/mem_info_vram_used", 2**20)
            if v is not None:
                self.vram.append(v)
            b = self._read(f"{self.card_dev}/gpu_busy_percent")
            if b is not None:
                self.busy.append(b)
            if self.hwmon:
                t = self._read(f"{self.hwmon}/temp1_input", 1000)
                if t is not None:
                    self.temp.append(t)
                p = self._read(f"{self.hwmon}/power1_average", 1e6) or self._read(
                    f"{self.hwmon}/power1_input", 1e6)
                if p is not None:
                    self.power.append(p)
            try:
                with open(f"/proc/{self.pid}/status") as fh:
                    for line in fh:
                        if line.startswith("VmRSS:"):
                            self.rss.append(int(line.split()[1]) / 1024)
                            break
            except Exception:
                pass
            time.sleep(self.interval)

    def stop(self):
        self.stop_flag.set()
        self.join(timeout=3)

    def peak(self):
        return dict(
            peak_vram_mb=max(self.vram) if self.vram else None,
            peak_ram_mb=max(self.rss) if self.rss else None,
            power_w=max(self.power) if self.power else None,
            temperature_c=max(self.temp) if self.temp else None,
            gpu_busy_pct=max(self.busy) if self.busy else None,
        )


def post(url, payload, timeout=7200):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def token_count(port, text):
    return len(post(f"http://127.0.0.1:{port}/tokenize",
                    {"content": text, "add_special": True})["tokens"])


def build_prompt(port, target):
    """Deterministic filler trimmed to exactly `target` tokens via binary search."""
    rnd = random.Random(20261128)

    def paragraph(nsent):
        out = []
        for _ in range(nsent):
            n = rnd.randint(9, 21)
            out.append(" ".join(rnd.choice(WORDS) for _ in range(n)) + ".")
        return " ".join(out)

    words = paragraph(max(1, target // 14)).split()
    lo, hi, best = 0, len(words), None
    while lo <= hi:
        mid = (lo + hi) // 2
        n = token_count(port, " ".join(words[:mid]))
        if n <= target:
            best = (mid, n)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None or best[1] < target - 32:
        raise SystemExit(f"prompt builder failed to reach {target} tokens")
    return " ".join(words[:best[0]]), best[1]


def one_rep(port, prompt, gen, sampling):
    body = {"prompt": prompt, "n_predict": gen, "temperature": 0.0,
            "top_k": 1, "cache_prompt": False, "stream": True,
            "n_keep": 0, "ignore_eos": True}
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/completion",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    t0 = time.time()
    first = None
    final = None
    with urllib.request.urlopen(req, timeout=7200) as resp:
        for raw in resp:
            line = raw.strip()
            if not line.startswith(b"data: "):
                continue
            try:
                p = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            if first is None and p.get("content"):
                first = time.time()
            if "timings" in p:
                final = p
    elapsed = time.time() - t0
    if final is None:
        raise SystemExit("server returned no timings")
    tm = final["timings"]
    return dict(
        pp_tokens_sec=tm.get("prompt_per_second"),
        tg_tokens_sec=tm.get("predicted_per_second"),
        prompt_tokens=tm.get("prompt_n"),
        generated_tokens=tm.get("predicted_n"),
        prefill_ms=tm.get("prompt_ms"),
        decode_ms=tm.get("predicted_ms"),
        ttft_ms=(first - t0) * 1000 if first else None,
        wall_s=elapsed,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8097)
    ap.add_argument("--server-pid", type=int, required=True)
    ap.add_argument("--target", type=int, required=True, help="populated prompt tokens")
    ap.add_argument("--gen", type=int, default=128)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--card-dev", default="/sys/class/drm/card1/device")
    ap.add_argument("--hwmon", default="")
    ap.add_argument("--out", required=True, help="raw json path")
    ap.add_argument("--csv", default="results/benchmark_results.csv")
    ap.add_argument("--meta", action="append", default=[], help="k=v metadata")
    a = ap.parse_args()

    meta = dict(x.split("=", 1) for x in a.meta)
    prompt, n_prompt = build_prompt(a.port, a.target)
    print(f"prompt verified at {n_prompt} tokens (target {a.target})", flush=True)

    runs = []
    for i in range(a.warmup + a.reps):
        s = Sampler(a.card_dev, a.hwmon, a.server_pid)
        s.start()
        try:
            r = one_rep(a.port, prompt, a.gen, s)
        finally:
            s.stop()
        r.update(s.peak())
        r["repetition"] = i - a.warmup
        r["warmup"] = i < a.warmup
        runs.append(r)
        tag = "warmup" if r["warmup"] else f"rep {r['repetition'] + 1}/{a.reps}"
        print(f"{tag}: pp={r['pp_tokens_sec']:.2f} t/s  "
              f"tg={r['tg_tokens_sec']:.2f} t/s  "
              f"prefill={r['prompt_tokens']}tok/{r['prefill_ms']/1000:.1f}s  "
              f"vram={r['peak_vram_mb']:.0f}MiB ram={r['peak_ram_mb']:.0f}MiB "
              f"gpu={r['gpu_busy_pct']}% {r['temperature_c']}C {r['power_w']}W",
              flush=True)

    measured = [r for r in runs if not r["warmup"]]
    summary = {}
    if measured:
        for key in ("pp_tokens_sec", "tg_tokens_sec", "ttft_ms", "peak_vram_mb",
                    "peak_ram_mb", "power_w", "temperature_c"):
            vals = [r[key] for r in measured if r.get(key) is not None]
            if vals:
                summary[key] = dict(median=statistics.median(vals),
                                    min=min(vals), max=max(vals),
                                    n=len(vals))
        print("\n== median / min / max ==")
        for k, v in summary.items():
            print(f"{k:14s} {v['median']:10.2f} {v['min']:10.2f} {v['max']:10.2f}")

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as fh:
        json.dump(dict(meta=meta, target=a.target, gen=a.gen, reps=a.reps,
                       prompt_tokens_verified=n_prompt, runs=runs,
                       summary=summary), fh, indent=2)
    print(f"raw -> {a.out}")

    csv_cols = ["date", "gpu", "model", "quantization", "backend",
                "backend_version", "context_capacity", "populated_context",
                "prompt_tokens", "generated_tokens", "repetition",
                "pp_tokens_sec", "tg_tokens_sec", "peak_vram_mb", "peak_ram_mb",
                "power_w", "temperature_c", "gpu_layers", "status"]
    new = not os.path.exists(a.csv)
    with open(a.csv, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(csv_cols)
        for r in measured:
            w.writerow([
                time.strftime("%Y-%m-%dT%H:%M:%S"),
                meta.get("gpu", "RX 580 8GB"), meta.get("model", ""),
                meta.get("quantization", ""), meta.get("backend", ""),
                meta.get("backend_version", ""),
                meta.get("context_capacity", a.target), n_prompt,
                r["prompt_tokens"], r["generated_tokens"],
                r["repetition"],
                round(r["pp_tokens_sec"], 2), round(r["tg_tokens_sec"], 2),
                round(r["peak_vram_mb"] or 0), round(r["peak_ram_mb"] or 0),
                round(r["power_w"] or 0, 1), round(r["temperature_c"] or 0),
                meta.get("gpu_layers", ""), "ok"])
    print(f"csv  -> {a.csv} (+{len(measured)} rows)")


if __name__ == "__main__":
    main()
