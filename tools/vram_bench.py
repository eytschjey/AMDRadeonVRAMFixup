#!/usr/bin/env python3
"""
vram_bench.py: A/B GPU frame-pacing and VRAM telemetry benchmark for AMDRadeonX4000.
"""

import argparse
import datetime
import http.server
import json
import re
import socketserver
import subprocess
import threading
from pathlib import Path


ACCELERATOR_CLASSES = (
    "AMDRadeonX4000_AMDEllesmereGraphicsAccelerator",
    "AMDRadeonX4000_AMDBaffinGraphicsAccelerator",
    "AMDRadeonX4000_AMDLexaGraphicsAccelerator",
)

STAT_KEYS = (
    "vramFreeBytes",
    "inUseVidMemoryBytes",
    "orphanedReusableVidMemoryBytes",
    "orphanedReusableVidMemoryCount",
    "vramEvictionWaitTime",
    "hardwareWaitTime",
    "texturePageOutBytes",
    "ioSurfacePageOutBytes",
    "recoveryCount",
)

BENCH_HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>AMDRadeonX4000 VRAM &amp; Frame Pacing Benchmark</title>
<style>
  html, body {
    margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden;
    background: linear-gradient(135deg, #0b1020 0%, #1d2b4f 50%, #0e1726 100%);
    font-family: -apple-system, BlinkMacSystemFont, sans-serif; color: #fff;
  }
  canvas#main { position: fixed; inset: 0; width: 100%; height: 100%; }
  .layer {
    position: fixed; width: 320px; height: 180px; border-radius: 18px;
    background: rgba(255, 255, 255, 0.14);
    backdrop-filter: blur(24px) saturate(160%);
    -webkit-backdrop-filter: blur(24px) saturate(160%);
    border: 1px solid rgba(255, 255, 255, 0.25);
    box-shadow: 0 18px 48px rgba(0, 0, 0, 0.45);
    will-change: transform;
    padding: 18px; box-sizing: border-box;
  }
  #hud {
    position: fixed; top: 20px; left: 20px; z-index: 10;
    background: rgba(0, 0, 0, 0.65); padding: 14px 18px; border-radius: 12px;
    font-size: 14px; line-height: 1.5; min-width: 280px;
  }
</style>
</head>
<body>
<canvas id="main"></canvas>
<div class="layer" id="c0"><h3>Compositor Surface A</h3><p>Backdrop blur + high-DPI canvas</p></div>
<div class="layer" id="c1"><h3>Compositor Surface B</h3><p>Translucent GPU layer churn</p></div>
<div class="layer" id="c2"><h3>Compositor Surface C</h3><p>WindowServer frame pacing test</p></div>
<div class="layer" id="c3"><h3>Compositor Surface D</h3><p>Offscreen texture uploads</p></div>
<div id="hud">Starting benchmark...</div>
<script>
(() => {
  const DURATION_MS = __DURATION_MS__;
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  const hud = document.getElementById("hud");
  const cards = [0, 1, 2, 3].map(i => document.getElementById("c" + i));

  // Periodic offscreen canvas texture churn to exercise VRAM allocations
  let offCanvas = null;
  let offCtx = null;
  function rebuildOffscreenTexture(seed) {
    offCanvas = document.createElement("canvas");
    offCanvas.width = 1920;
    offCanvas.height = 1080;
    offCtx = offCanvas.getContext("2d");
    const g = offCtx.createLinearGradient(0, 0, 1920, 1080);
    g.addColorStop(0, `hsl(${(seed * 47) % 360}, 70%, 35%)`);
    g.addColorStop(1, `hsl(${(seed * 47 + 120) % 360}, 75%, 20%)`);
    offCtx.fillStyle = g;
    offCtx.fillRect(0, 0, 1920, 1080);
    offCtx.fillStyle = "rgba(255,255,255,0.12)";
    for (let i = 0; i < 60; i++) {
      offCtx.beginPath();
      offCtx.arc((i * 173 + seed * 31) % 1920, (i * 97 + seed * 19) % 1080, 40 + (i % 50), 0, Math.PI * 2);
      offCtx.fill();
    }
  }

  function resize() {
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(window.innerWidth * dpr);
    canvas.height = Math.floor(window.innerHeight * dpr);
  }
  window.addEventListener("resize", resize);
  resize();
  rebuildOffscreenTexture(0);

  const deltas = [];
  let start = 0;
  let prev = 0;
  let frame = 0;
  let warmup = 10;

  function percentile(sorted, p) {
    if (!sorted.length) return 0;
    const idx = Math.min(sorted.length - 1, Math.floor(sorted.length * p));
    return sorted[idx];
  }

  function tick(ts) {
    if (!start) { start = ts; prev = ts; }
    const dt = ts - prev;
    prev = ts;

    if (frame >= warmup && dt > 0) {
      deltas.push(dt);
    }
    frame++;

    if (frame % 20 === 0) {
      rebuildOffscreenTexture(frame);
    }

    const w = canvas.width;
    const h = canvas.height;
    ctx.drawImage(offCanvas, 0, 0, w, h);

    const t = (ts - start) * 0.001;
    for (let i = 0; i < 24; i++) {
      const x = w * (0.5 + 0.38 * Math.sin(t * 1.4 + i * 0.3));
      const y = h * (0.5 + 0.38 * Math.cos(t * 1.1 + i * 0.4));
      ctx.fillStyle = `hsla(${(i * 15 + t * 40) % 360}, 85%, 60%, 0.45)`;
      ctx.beginPath();
      ctx.arc(x, y, 48, 0, Math.PI * 2);
      ctx.fill();
    }

    const vw = window.innerWidth - 340;
    const vh = window.innerHeight - 200;
    cards.forEach((card, i) => {
      const cx = vw * (0.5 + 0.42 * Math.sin(t * (0.9 + i * 0.15) + i * 1.6));
      const cy = vh * (0.5 + 0.42 * Math.cos(t * (0.8 + i * 0.12) + i * 1.1));
      card.style.transform = `translate3d(${cx.toFixed(1)}px, ${cy.toFixed(1)}px, 0)`;
    });

    const elapsed = ts - start;
    const rem = Math.max(0, (DURATION_MS - elapsed) / 1000).toFixed(1);
    hud.textContent = `Running benchmark... ${rem}s remaining (${deltas.length} frames)`;

    if (elapsed < DURATION_MS) {
      requestAnimationFrame(tick);
      return;
    }

    const sorted = deltas.slice().sort((a, b) => a - b);
    const total = deltas.reduce((a, b) => a + b, 0);
    const dropped25 = deltas.filter(d => d > 25.0).length;
    const hitch50 = deltas.filter(d => d > 50.0).length;
    const report = {
      frame_count: deltas.length,
      avg_fps: total > 0 ? +(deltas.length / (total / 1000)).toFixed(2) : 0,
      p50_ms: +percentile(sorted, 0.50).toFixed(2),
      p95_ms: +percentile(sorted, 0.95).toFixed(2),
      p99_ms: +percentile(sorted, 0.99).toFixed(2),
      max_ms: +(sorted[sorted.length - 1] || 0).toFixed(2),
      dropped_gt25ms: dropped25,
      hitches_gt50ms: hitch50,
    };

    hud.innerHTML = `<strong>Benchmark complete — you can close this tab.</strong><br>
      Avg FPS: ${report.avg_fps} | p95: ${report.p95_ms} ms | p99: ${report.p99_ms} ms | max: ${report.max_ms} ms<br>
      Frames &gt;25ms: ${report.dropped_gt25ms} | Hitches &gt;50ms: ${report.hitches_gt50ms}`;

    fetch("/report", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(report),
    }).catch(() => {});
  }

  requestAnimationFrame(tick);
})();
</script>
</body>
</html>
"""


def run_cmd(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True)


def query_vram_stats() -> dict[str, int]:
    """Query current AMDRadeonX4000 PerformanceStatistics from IORegistry."""
    out = ""
    for cls in ACCELERATOR_CLASSES:
        text = run_cmd(["ioreg", "-r", "-c", cls, "-d", "1"])
        if "PerformanceStatistics" in text:
            out = text
            break

    m = re.search(r'"PerformanceStatistics"\s*=\s*\{([^}]+)\}', out)
    if not m:
        return {}

    body = m.group(1)
    stats: dict[str, int] = {}
    for key in STAT_KEYS:
        km = re.search(rf'"{re.escape(key)}"=(\d+)', body)
        if km:
            stats[key] = int(km.group(1))
    return stats


def query_windowserver_cpu() -> float:
    """Return WindowServer %CPU (locale-safe)."""
    out = run_cmd(["ps", "-axo", "%cpu=,comm="])
    for line in out.splitlines():
        if "WindowServer" in line:
            parts = line.strip().split()
            if parts:
                try:
                    return float(parts[0].replace(",", "."))
                except ValueError:
                    return 0.0
    return 0.0


def detect_label() -> tuple[str, dict[str, str]]:
    """Detect whether AMDRadeonVRAMFixup is loaded and active."""
    try:
        kext_out = run_cmd(["kextstat"])
        loaded = "AMDRadeonVRAMFixup" in kext_out
    except Exception:
        loaded = False

    try:
        boot_args = run_cmd(["nvram", "boot-args"]).strip()
    except Exception:
        boot_args = ""

    disabled_arg = "-amdvramfixoff" in boot_args
    stats = query_vram_stats()
    orphaned = stats.get("orphanedReusableVidMemoryBytes", 0)

    if loaded and not disabled_arg:
        label = "fix_on"
    else:
        label = "fix_off"

    meta = {
        "kext_loaded": str(loaded),
        "boot_args": boot_args,
        "initial_orphaned_bytes": str(orphaned),
    }
    return label, meta


def count_alloc_errors(start_time: datetime.datetime) -> int:
    """Count AMDRadeonX4000 allocation error log lines since start_time."""
    start_str = start_time.strftime("%Y-%m-%d %H:%M:%S")
    cmd = [
        "/usr/bin/log",
        "show",
        "--predicate",
        'sender == "AMDRadeonX4000" AND eventMessage CONTAINS "Failed to allocate"',
        "--start",
        start_str,
        "--style",
        "compact",
    ]
    out = run_cmd(cmd)
    return sum(1 for line in out.splitlines() if "Failed to allocate" in line)


def make_handler(html_bytes: bytes, report_holder: dict, done_event: threading.Event):
    class BenchHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/" or self.path.startswith("/?"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            if self.path == "/report":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                report_holder["data"] = json.loads(raw.decode("utf-8"))
                self.send_response(204)
                self.end_headers()
                done_event.set()
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args) -> None:
            return

    return BenchHandler


def format_mib(val: int | float) -> str:
    return f"{val / (1024 * 1024):.1f} MiB"


def summarize_samples(samples: list[dict], ws_cpus: list[float]) -> dict:
    if not samples:
        return {}
    first = samples[0]
    last = samples[-1]
    free_vals = [s.get("vramFreeBytes", 0) for s in samples]
    inuse_vals = [s.get("inUseVidMemoryBytes", 0) for s in samples]
    orph_vals = [s.get("orphanedReusableVidMemoryBytes", 0) for s in samples]

    evict_delta = max(0, last.get("vramEvictionWaitTime", 0) - first.get("vramEvictionWaitTime", 0))
    hw_wait_delta = max(0, last.get("hardwareWaitTime", 0) - first.get("hardwareWaitTime", 0))
    tex_out_delta = max(0, last.get("texturePageOutBytes", 0) - first.get("texturePageOutBytes", 0))
    surf_out_delta = max(0, last.get("ioSurfacePageOutBytes", 0) - first.get("ioSurfacePageOutBytes", 0))

    return {
        "vram_free_min_bytes": min(free_vals),
        "vram_free_avg_bytes": int(sum(free_vals) / len(free_vals)),
        "vram_inuse_max_bytes": max(inuse_vals),
        "orphaned_reusable_max_bytes": max(orph_vals),
        "orphaned_reusable_max_count": max(s.get("orphanedReusableVidMemoryCount", 0) for s in samples),
        "vram_eviction_wait_delta_ns": evict_delta,
        "hardware_wait_delta_ns": hw_wait_delta,
        "texture_page_out_delta_bytes": tex_out_delta,
        "iosurface_page_out_delta_bytes": surf_out_delta,
        "recovery_count_end": last.get("recoveryCount", 0),
        "windowserver_cpu_avg": round(sum(ws_cpus) / len(ws_cpus), 1) if ws_cpus else 0.0,
        "windowserver_cpu_max": round(max(ws_cpus), 1) if ws_cpus else 0.0,
    }


def print_single_run(record: dict) -> None:
    f = record["frames"]
    g = record["gpu"]
    print("\n=== Benchmark Run Summary ===")
    print(f"Label            : {record['label']} ({record['timestamp']})")
    print(f"Duration         : {record['duration_s']}s | Frames: {f['frame_count']} | Avg FPS: {f['avg_fps']}")
    print(f"Frame times (ms) : p50={f['p50_ms']}  p95={f['p95_ms']}  p99={f['p99_ms']}  max={f['max_ms']}")
    print(f"Stutter frames   : >25ms={f['dropped_gt25ms']}  >50ms={f['hitches_gt50ms']}")
    print(
        f"VRAM             : free(min)={format_mib(g['vram_free_min_bytes'])}  "
        f"free(avg)={format_mib(g['vram_free_avg_bytes'])}  "
        f"orphaned(max)={format_mib(g['orphaned_reusable_max_bytes'])}"
    )
    print(
        f"Kernel waits     : vramEvictionWaitTime+={g['vram_eviction_wait_delta_ns']:,} ns  "
        f"hardwareWaitTime+={g['hardware_wait_delta_ns']:,} ns"
    )
    print(f"WindowServer CPU : avg={g['windowserver_cpu_avg']}%  max={g['windowserver_cpu_max']}%")
    print(f"AMD alloc errors : {record['alloc_errors']}")


def print_comparison(records: list[dict]) -> None:
    by_label: dict[str, dict] = {}
    for rec in records:
        by_label[rec["label"]] = rec

    if "fix_on" not in by_label or "fix_off" not in by_label:
        present = ", ".join(sorted(by_label.keys())) or "none"
        print(f"\nComparison requires both 'fix_on' and 'fix_off' runs (currently have: {present}).")
        return

    on = by_label["fix_on"]
    off = by_label["fix_off"]

    rows = [
        ("Avg FPS", f"{off['frames']['avg_fps']}", f"{on['frames']['avg_fps']}"),
        ("Frame p95 (ms)", f"{off['frames']['p95_ms']}", f"{on['frames']['p95_ms']}"),
        ("Frame p99 (ms)", f"{off['frames']['p99_ms']}", f"{on['frames']['p99_ms']}"),
        ("Frame max (ms)", f"{off['frames']['max_ms']}", f"{on['frames']['max_ms']}"),
        ("Dropped (>25 ms)", f"{off['frames']['dropped_gt25ms']}", f"{on['frames']['dropped_gt25ms']}"),
        ("Hitches (>50 ms)", f"{off['frames']['hitches_gt50ms']}", f"{on['frames']['hitches_gt50ms']}"),
        ("Orphaned VRAM max", format_mib(off["gpu"]["orphaned_reusable_max_bytes"]), format_mib(on["gpu"]["orphaned_reusable_max_bytes"])),
        ("Free VRAM min", format_mib(off["gpu"]["vram_free_min_bytes"]), format_mib(on["gpu"]["vram_free_min_bytes"])),
        ("VRAM eviction wait +ns", f"{off['gpu']['vram_eviction_wait_delta_ns']:,}", f"{on['gpu']['vram_eviction_wait_delta_ns']:,}"),
        ("WindowServer CPU avg", f"{off['gpu']['windowserver_cpu_avg']}%", f"{on['gpu']['windowserver_cpu_avg']}%"),
        ("AMD alloc errors", f"{off['alloc_errors']}", f"{on['alloc_errors']}"),
    ]

    print("\n=== A/B Comparison (Latest fix_off vs fix_on) ===")
    print(f"{'Metric':24s} | {'Fix OFF':>14s} | {'Fix ON':>14s}")
    print("-" * 58)
    for name, v_off, v_on in rows:
        print(f"{name:24s} | {v_off:>14s} | {v_on:>14s}")


def load_results(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_results(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)


def run_benchmark(duration_s: int, label_override: str | None, results_path: Path) -> None:
    auto_label, meta = detect_label()
    label = label_override or auto_label

    html = BENCH_HTML_TEMPLATE.replace("__DURATION_MS__", str(duration_s * 1000)).encode("utf-8")
    report_holder: dict = {}
    done_event = threading.Event()
    stop_sampling = threading.Event()
    samples: list[dict] = []
    ws_cpus: list[float] = []

    def sampler() -> None:
        while not stop_sampling.is_set():
            s = query_vram_stats()
            if s:
                samples.append(s)
            ws_cpus.append(query_windowserver_cpu())
            stop_sampling.wait(1.0)

    class ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    with ReusableTCPServer(("127.0.0.1", 0), make_handler(html, report_holder, done_event)) as httpd:
        port = httpd.server_address[1]
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()

        start_dt = datetime.datetime.now()
        sample_thread = threading.Thread(target=sampler, daemon=True)
        sample_thread.start()

        url = f"http://127.0.0.1:{port}/"
        print(f"Running {duration_s}s benchmark as '{label}' (opening Safari -> {url})...")
        subprocess.run(["open", "-a", "Safari", url], check=False)

        finished = done_event.wait(timeout=duration_s + 30)
        stop_sampling.set()
        sample_thread.join(timeout=2.0)
        httpd.shutdown()

    if not finished or "data" not in report_holder:
        raise RuntimeError("Timed out waiting for Safari benchmark report (was the tab closed early?)")

    alloc_errors = count_alloc_errors(start_dt)
    record = {
        "timestamp": start_dt.isoformat(timespec="seconds"),
        "label": label,
        "duration_s": duration_s,
        "meta": meta,
        "frames": report_holder["data"],
        "gpu": summarize_samples(samples, ws_cpus),
        "alloc_errors": alloc_errors,
    }

    records = load_results(results_path)
    records.append(record)
    save_results(results_path, records)

    print_single_run(record)
    print(f"\nSaved to {results_path}")
    print_comparison(records)


def main() -> None:
    default_results = Path("vram_bench_results.json")
    parser = argparse.ArgumentParser(description="AMDRadeonX4000 A/B VRAM & frame-pacing benchmark")
    parser.add_argument("--duration", type=int, default=30, help="Benchmark duration in seconds (default: 30)")
    parser.add_argument("--label", type=str, default=None, help="Override run label (default: auto fix_on/fix_off)")
    parser.add_argument("--compare", action="store_true", help="Compare saved fix_off vs fix_on runs and exit")
    parser.add_argument("--results", type=Path, default=default_results, help="Path to results JSON file")
    args = parser.parse_args()

    if args.compare:
        print_comparison(load_results(args.results))
        return

    run_benchmark(args.duration, args.label, args.results)


if __name__ == "__main__":
    main()
