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

| Metric | Before | After |
|---|---|---|
| `orphanedReusableVidMemoryBytes` | ~2.51 GB (2,371 allocs) | **0 bytes (0 allocs)** |
| `vramFreeBytes` (typical) | ~22–68 MB | **~400 MB – 2.27 GB** |
| `vramEvictionWaitTime` | — | **0** |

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
