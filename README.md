# AMDRadeonVRAMFixup

A minimal [Lilu](https://github.com/acidanthera/Lilu) plugin kernel extension that prevents `AMDRadeonX4000` (AMD Polaris / GCN 4) VRAM exhaustion caused by unbounded reusable orphaned video memory pooling on macOS 26 (Tahoe).

## Background & Root Cause

In macOS 26 (`IOAcceleratorFamily2`), `IOGraphicsAccelerator2::start()` initializes two `IOAccelOrphanedMemoryPool` instances:

1. **System memory pool (`0xb60`)**: Capped at 1/4 of system RAM (`max_bytes`) and periodically pruned every 60 seconds by `reusable_orphaned_memory_pool_collector()`.
2. **Video memory pool (`0xbc8`)**: Initialized with `max_bytes = UINT64_MAX` (`-1`, unlimited) and `timeout = 0`, and never pruned by the background collector.

`AMDRadeonX4000_AMDGraphicsAccelerator::populateAccelConfig(IOAccelConfig*)` sets config flags `0x30804200` (`0x10` and `0x20` at `IOGraphicsAccelerator2+0xc93`), which marks every `IOAccelVidMemory` allocation as reusable. Under Tahoe's `WindowServer` / `RenderBox` workload on 4 GB 5K displays (e.g. `iMac18,3` with Radeon Pro 575), `orphanedReusableVidMemoryBytes` grows unchecked to ~2.5 GB across thousands of fragmented allocations, starving `vramFreeBytes` down to ~20 MB and causing repeated `AMD ERROR! Failed to allocate` bursts and severe UI stutter.

## How the Fix Works

`AMDRadeonVRAMFixup` hooks `com.apple.kext.AMDRadeonX4000` on load via Lilu and applies a single lookup patch inside `AMDRadeonX4000_AMDGraphicsAccelerator::populateAccelConfig(IOAccelConfig*)` (with a kext-wide fallback):

- **Find:** `81 C9 00 42 80 30 89 4B 08` (`orl $0x30804200, %ecx; movl %ecx, 0x8(%rbx)`)
- **Replace:** `81 C9 00 42 80 00 89 4B 08` (`orl $0x00804200, %ecx; movl %ecx, 0x8(%rbx)`)

Clearing bits `0x30000000` causes `IOAccelVidMemory` allocations to bypass the unbounded reusable pool and enter the non-reusable pool, which immediately triggers `kickNonReusableOrphanedMemoryPoolCollector()` to return freed VRAM to `vramFreeBytes` as soon as the GPU finishes using it. Using `KernelPatcher::applyLookupPatch` avoids conflicting with WhateverGreen's function route on `populateAccelConfig`.

## Observed Impact (`iMac18,3` / Radeon Pro 575 / macOS 26.7.3)

30-second Safari high-DPI canvas + backdrop-blur compositor A/B benchmark (`tools/vram_bench.py`):

| Metric | Fix OFF (`-amdvramfixoff`) | Fix ON |
|---|---:|---:|
| Avg FPS (30s) | 54.91 | **59.95** |
| Frame time (p50 / p95 / p99 / max) | 17 / 18 / 62 / 489 ms | **17 / 18 / 19 / 39 ms** |
| Dropped frames (>25 ms) | 23 | **3** |
| Major hitches (>50 ms) | 17 | **0** |
| `orphanedReusableVidMemoryBytes` (max) | 1,972.8 MiB (1,545 blocks) | **0.0 MiB (0 blocks)** |
| `vramFreeBytes` (min / avg) | 21.9 MiB / 57.3 MiB | **230.3 MiB / 361.2 MiB** |
| `AMDRadeonX4000` `Failed to allocate` errors | 1,910 | **0** |

## Benchmarking

A self-contained stdlib-only A/B benchmark script is included at [`tools/vram_bench.py`](tools/vram_bench.py). It opens a 30-second Safari compositor/canvas workload while polling `ioreg` VRAM counters and counting `AMDRadeonX4000` allocation failures:

```sh
python3 tools/vram_bench.py
```

To compare against stock driver behavior, boot once with `-amdvramfixoff`, wait until `orphanedReusableVidMemoryBytes` builds up, and run `python3 tools/vram_bench.py` again (or pass `--compare` to reprint the latest `fix_off` vs `fix_on` comparison from `vram_bench_results.json`, and `--duration` to adjust the run length).

## Installation (OpenCore)

1. Download `AMDRadeonVRAMFixup-v1.0.0-RELEASE.zip` from [Releases](https://github.com/eytschjey/AMDRadeonVRAMFixup/releases).
2. Place `AMDRadeonVRAMFixup.kext` in `EFI/OC/Kexts/`.
3. Add it to `config.plist` under `Kernel -> Add` **after** `Lilu.kext` (`Lilu` >= 1.6.0, recommended `MinKernel: 25.0.0`, `Arch: x86_64`).

## Boot Arguments

- `-amdvramfixoff`: Disable `AMDRadeonVRAMFixup` (reverts to stock driver behavior).
- `-amdvramfixdbg`: Enable verbose debug logging (requires `Lilu` DEBUG or `-liludbgall`).
- `-amdvramfixbeta`: Allow loading on unsupported/beta kernel versions.

## Building

Requires Apple Command Line Tools (`MacOSX15.4.sdk` or `MacOSX.sdk`):

```sh
make all
```

By default `Makefile` downloads Lilu `1.7.2` DEBUG headers via `curl` into `build/` and outputs `dist/AMDRadeonVRAMFixup-v1.0.0-{RELEASE,DEBUG}.zip`. To build offline with an existing Lilu DEBUG archive:

```sh
make LILU_ZIP=/path/to/Lilu-v1.7.2-DEBUG.zip all
```
