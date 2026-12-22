# nvidia-macos-driver (pdlayer fork)

A community fork of [nullmoth/nvidia-macos-driver](https://github.com/nullmoth/nvidia-macos-driver) focused on **small-BAR1 GPUs (256 MB BAR1, e.g. Turing / GTX 16 series)**, **macOS 26 Tahoe** compositor smoothness, **NVK Metal WSI** performance, and **Turing hardware video decode (`libnvencvt`)**.

```text
Metal app ─► NVMTLDriver.bundle ─► translator (AIR → SPIR-V) ─► NVK (Mesa Vulkan + NAK) ─► kexts (NVAccel / NVRMFB / NVRM) ─► GPU
```

---

## Before / After

Measured on **NVIDIA GeForce GTX 1660 SUPER (TU116-B, 6 GB VRAM, 256 MB non-ReBAR BAR1)**, **AMD Ryzen 5 5600G**, **macOS 26.7.4 (25G429)**, **1920×1080 @ 180 Hz**:

| Metric | Before (upstream 3.4.1) | After (this fork) |
|---|---|---|
| BAR1 aperture usage (`256 MB` window) | `208.00 / 208.06 MB` (`99.97%`, 64 KB free) | **`~9.06 / 256 MB` (`3.5%`)** |
| Surface VRAM budget | `208 MB` (capped by BAR1) | **`1,024 MB`** (from full 6 GB GPU VRAM) |
| `debug.nvrmfb_vram_refused_budget` | `8,346 – 72,911` (up to ~50/sec) | **`0`** |
| `debug.nvrmfb_vram_refused_rm` | `10 – 153` | **`0`** |
| 1080p scanout BAR1 reserve (`display_bytes`) | `31.94 MB` (forced 4K floor) | **`9.06 MB`** (`-22.9 MB` BAR1) |
| `WindowServer` CPU (idle / active desktop) | `53 – 69%` | **`~15 – 26%`** |
| Surface VRAM alloc/free churn (small BAR1) | `~18/s` full BAR1 map + CPU memset + unmap + free | **Reused in-place (`gUnmapPool`, 0 B BAR1)** |
| System Settings pane RSS (`Sound.appex`) | `110 MB` (32 MB initial pool) | **`46.7 MB`** (4 MB initial pool) |
| `libvulkan_nouveau.dylib` `dlopen` latency* | `124 – 300 ms` (`2,964` flat-namespace weak imports) | **`4.69 ms`** (`0` flat-namespace imports) |
| Minecraft native Vulkan (1080p fullscreen) | `~110 – 120 FPS` | **`~200 FPS`** |
| Discord H.265 streams on Turing | Error `2012` (`4001 ms` decoder hang) | **Working HW NVDEC (`libnvencvt.dylib`)** |
| Electron / CEF long-session UI flickering | Black squares / half-UI flicker | **Fixed (`schedule-after-publish`)** |

*\*Measured on the matching local Mesa/NVK build with undefined weak entrypoint stubs resolved to `NULL` and linked without `-Wl,-undefined,dynamic_lookup`.*

---

## Tuning Flags & Sysctls

### Kernel sysctls (`sysctl -w ...`)

| Sysctl | Scope | Default | Description |
|---|---|---|---|
| `debug.nvrmfb_vram_unmap_bar1` | `NVRMFB` (RW) | `1` | On small BAR1 (`<= 512 MB`), unmaps surface VRAM from BAR1 immediately after zeroing instead of holding BAR1 for the surface's lifetime. Surfaces stay in full GPU VRAM (1 GB budget) while RM handle sharing (`NV04_SHARE`), Copy Engine page-off, and zero-copy display flips continue working. Set `0` for legacy BAR1-mapped behavior. |
| `debug.nvrmfb_vram_pool_on` | `NVRMFB` (RW) | `1` | Enables the bounded unmapped-VRAM reuse pool (`32` slots / `64 MiB` GPU VRAM, `0` bytes BAR1, max `16 MiB` per entry) when `unmap_bar1=1`, avoiding repeated `allocateMemory → BAR1 map → CPU memset → unmap → free` churn. Set `0` to disable and drain the pool at runtime. |
| `debug.nvrmfb_vram_pool_hits` | `NVRMFB` (RO) | — | Total allocations served from the unmapped-VRAM reuse pool. |
| `debug.nvrmfb_vram_pool_bytes` | `NVRMFB` (RO) | — | GPU VRAM bytes currently held in the unmapped-VRAM reuse pool. |
| `debug.nvaccel_vm_min_bytes` | `NVAccel` (RW) | `262144` (256 KB) | Minimum surface size allowed into `NVVidMemory::allocPhysical()`. Smaller allocations stay in system RAM. Set `0` to disable the floor. |
| `debug.nvaccel_vm_skipped_small` | `NVAccel` (RO) | — | Counter of small-surface allocations skipped by `debug.nvaccel_vm_min_bytes`. |
| `debug.nvaccel_surface_gpu_on` | `NVAccel` (RW) | `1` | Moves WindowServer swap completion waits into the kernel (`NVAccel`) instead of blocking WindowServer's main thread in `waitUntilCompleted`. |

### Boot-args (`EFI/OC/config.plist`)

| Boot-arg | Component | Description |
|---|---|---|
| `nvfbceadrop` | `NVRMFB` | Keeps full override EDID for NVKMS while exposing a CEA-stripped EDID derivative to macOS, fixing CoreDisplay TV/underscan classification. |

### Metal plugin config (`/Library/GPUBundles/nvmtl/nvrm610.conf` or env)

| Variable | Default in fork | Description |
|---|---|---|
| `NVMTL_NVENCVT` | Auto on `Turing`, `Ampere`, `Ada` | Enables `libnvencvt.dylib` (newer VideoToolbox HW NVDEC/NVENC, rating `1100`). Set `0` to disable, `1` to force on all gens, or a comma-separated process list. |
| `NVMTL_SCHEDULE_AFTER_SURFACE_WRITES` | Auto `1` for Electron / CEF / ANGLE | Enables `schedule-after-publish` (`mode=1`) to prevent UI flickering/artifacts in Chromium/Electron apps. |
| `NVMTL_SHARED_POOL_VRAM` | `1` (`0` recommended on 256 MB BAR1) | Set `0` to keep small `Shared` Metal buffer pool blocks in system RAM instead of BAR1. |
| `NVMTL_HOST_PAGES_SHARE` | `0` (`1` recommended) | Shares imported host-page leases across wrappers of the same IOSurface. |
| `NVMTL_WS_PRIVATE_NEW` | `read` (`0` on macOS 26 Tahoe) | Controls private-image backing for untagged WindowServer surfaces (`0` avoids Liquid Glass black edge artifacts on macOS 26). |
| `NVMTL_SURF_IMPORT_CACHE` | `0` | Enables family-VRAM IOSurface import cache (`1` on, `0` off). Tuned with `NVMTL_SURF_IMPORT_CACHE_MAX_MB`, `NVMTL_SURF_IMPORT_CACHE_TOTAL_MB`, `NVMTL_SURF_IMPORT_CAP_MB`, `NVMTL_SURF_IMPORT_WS_RESERVE_MB`, `NVMTL_SURF_IMPORT_CACHE_IDLE_MS`. |
| `NVMTL_NO_NVDEC_HEVC` / `NVMTL_NO_NVDEC` | Unset | Disables legacy `libnvdec_hevc.dylib` (or all legacy `libnvdec` decoders) if needed for debugging. |

---

## Summary of Fork Changes

- **`kexts/NVRMFB` & `kexts/NVRM`:**
  - Unmap surface VRAM from BAR1 after zeroing on small-BAR1 GPUs (`debug.nvrmfb_vram_unmap_bar1=1`), moving surface budget from 208 MB BAR1 to 1,024 MB GPU VRAM.
  - Add a bounded unmapped-VRAM reuse pool (`gUnmapPool`, 32 slots / 64 MiB GPU VRAM, 0 bytes BAR1) with `phys` tracking in `NVRMAllocationTable`, drained on framebuffer `stop()` and GPU standby (`debug.nvrmfb_vram_pool_on` / `_hits` / `_bytes`).
  - Trim small-BAR1 scanout floor on 1080p displays from 4K (`31.94 MB`) to `1920×1200` (`9.06 MB`).
  - Add `debug.nvaccel_vm_min_bytes` / `debug.nvaccel_vm_skipped_small` and make `nvAccelRestoreParkedForDirty()` compatible with unmapped `kva`.
  - Coalesce contiguous physical-segment runs in `nv_alloc_pages()`, lazily map/unmap USER aperture, gate verbose NVRM-xnu/quarantine diagnostics behind runtime flags, and support `nvfbceadrop` + unique EDID serials for twin displays.
- **`plugin/` (`NVMTLDriver`):**
  - Start the first system-RAM buffer pool block at **4 MB** (`NVMTL_POOL_MAX`) instead of **32 MB** (subsequent blocks remain 32 MB), cutting startup stalls and RSS in lightweight processes.
  - Enable `libnvencvt.dylib` by default on **Turing** GPUs (fixes Discord H.265 error `2012` / `4001 ms` hangs).
  - Add `VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT` to post-copy texture barriers and honor `nvmtl_surfin_ordered_on()` in region/mip uploads.
  - Auto-enable `schedule-after-publish` (`mode=1`) for Electron/CEF/ANGLE apps.
  - Add BAR1 surface-import budget gating, rounded-class import accounting, parked BAR1 buffer expiry/draining, WindowServer private-image/backing cache controls, deferred host-page uploads with lease tracking, and user-interactive QoS for WindowServer's execution queue.
- **`nvk/nvk-metal-wsi.patch`:**
  - Direct IOSurface presentation worker with late `CAMetalDrawable` acquisition, Copy Engine staging, `VK_PRESENT_MODE_MAILBOX_KHR`, non-FIFO frame dropping, IOSurface cache, and blit fallback.
- **`translator/`:**
  - Accept AIR atomics without the `volatile` flag (`air29_atomic_operands.rs`), lower vector loads through scalar-field struct pointers (`scalar_struct_vector_load.rs`), and cache env-flag lookups with `OnceLock`.

---

## Build Notes

Requires Xcode / Command Line Tools, Rust (stable), Meson/Ninja, and NVIDIA's `open-gpu-kernel-modules` at tag `620.70.06` (patched with `kexts/NVRM/patches/*.patch` for `NVRMFB`).

- `NVRMFB`: `OGKM=<patched-ogkm> bash build/fb_build.sh kexts <out>`
- `NVAccel` (macOS 26 Tahoe): `NM_TAHOE=1 OGKM=<ogkm> bash build/accel_build.sh kexts/NVRM <out>`
- `NVMTLDriver`: build `plugin/NVMTLDevice.m` + `nvmtl_dlss.c` + `dlss/elfhost.c` + `dlss/lnxlibc.c` with `/usr/bin/clang -arch x86_64 -mmacosx-version-min=15.0 -bundle -fobjc-arc -O1 -DNVMTL_RELEASE=1`

---

## Upstream & License

Forked from [nullmoth/nvidia-macos-driver](https://github.com/nullmoth/nvidia-macos-driver). Full historical changelog in [CHANGELOG.md](CHANGELOG.md).

- `plugin/`, `kexts/`, `build/`, `package/`: GNU General Public License v3.0 only (see [LICENSE](LICENSE)), © NullMoth Systems and contributors.
- `translator/`: LGPL-3.0-or-later (see `translator/LICENSE`).
- `nvk/`: Mesa changes (MIT).
- See [NOTICE](NOTICE) for third-party credits.
