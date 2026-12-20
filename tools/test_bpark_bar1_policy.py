#!/usr/bin/env python3
"""Verify BAR1 buffer-park cap, drain hooks, vpool keep limit, and idle expiry sweep.

Negative controls revert each invariant individually and confirm the check fails.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "plugin/nvmtl_vk.c").read_text()


def check_bpark_bar1(text: str) -> list[str]:
    errs = []
    if "#define NVMTL_BUFPARK_BAR1_BYTES (32ull << 20)" not in text:
        errs.append("missing NVMTL_BUFPARK_BAR1_BYTES (32 MiB) cap")
    if "#define NVMTL_BUFPARK_BAR1_MAX1  (16ull << 20)" not in text:
        errs.append("missing NVMTL_BUFPARK_BAR1_MAX1 (16 MiB) single-buffer cap")
    if "#define NVMTL_VPOOL_KEEP 1" not in text:
        errs.append("missing NVMTL_VPOOL_KEEP 1")

    rstart = text.index("void nvmtl_vk_buffer_retire(")
    rend = text.index("\nvoid nvmtl_vk_image_destroy(", rstart)
    rbody = text[rstart:rend]
    if "b->bar1 && b->alloc > NVMTL_BUFPARK_BAR1_MAX1" not in rbody:
        errs.append("nvmtl_vk_buffer_retire does not cap single BAR1 buffer size")
    if "b->bar1 && g_bpark_bar1_bytes + b->alloc > NVMTL_BUFPARK_BAR1_BYTES" not in rbody:
        errs.append("nvmtl_vk_buffer_retire does not enforce total BAR1 park cap")
    if "if (b->bar1) g_bpark_bar1_bytes += b->alloc;" not in rbody:
        errs.append("nvmtl_vk_buffer_retire does not account parked BAR1 bytes")

    if "static void bpark_drain_bar1(void)" not in text:
        errs.append("missing bpark_drain_bar1()")
    if "static void vpool_drain_empty_locked(void)" not in text or "static void vpool_drain_empty(void)" not in text:
        errs.append("missing vpool_drain_empty[_locked]()")
    if "bpark_evict_expired();" not in text:
        errs.append("bpark_evict_expired() is not wired into submit completion reap")

    pstart = text.index("static int pool_buffer_create_in(")
    pend = text.index("static int pool_buffer_create(", pstart)
    pbody = text[pstart:pend]
    if "vpool_drain_empty_locked();" not in pbody or "bpark_drain_bar1();" not in pbody:
        errs.append("pool_buffer_create_in does not drain vpool and BAR1 park on failure before retry")

    cstart = text.index("static int nvmtl_vk_buffer_create_body(size_t size, int host_visible, nvk_buffer *out)\n{")
    cend = text.index("VkMemoryAllocateFlagsInfo mafi", cstart)
    cbody = text[cstart:cend]
    if "bpark_drain_bar1();" not in cbody or "vpool_drain_empty();" not in cbody:
        errs.append("nvmtl_vk_buffer_create_body does not drain BAR1 park and empty vpool on failure")

    relstart = text.index("static void pool_buffer_release(")
    relend = text.index("\n/* NVMTL_PRIVATE_POOL=1", relstart)
    relbody = text[relstart:relend]
    if "blk->vram == 1 ? NVMTL_VPOOL_KEEP : NVMTL_POOL_KEEP" not in relbody:
        errs.append("pool_buffer_release does not use NVMTL_VPOOL_KEEP for BAR1 blocks")

    return errs


def main() -> int:
    errs = check_bpark_bar1(SRC)
    if errs:
        for e in errs:
            print("FAIL:", e)
        return 1
    print("ok   BAR1 buffer park cap, drain hooks, vpool keep=1, and expiry sweep wired")

    controls = [
        ("missing BAR1 cap", "#define NVMTL_BUFPARK_BAR1_BYTES (32ull << 20)", "#define NVMTL_BUFPARK_BAR1_BYTES (1024ull << 20)"),
        ("missing expiry sweep call", "bpark_evict_expired();", "/* disabled */"),
        ("vpool keep=2", "blk->vram == 1 ? NVMTL_VPOOL_KEEP : NVMTL_POOL_KEEP", "NVMTL_POOL_KEEP"),
    ]
    for name, old, new in controls:
        mut = SRC.replace(old, new, 1)
        if not check_bpark_bar1(mut):
            print(f"FAIL: negative control ({name}) passed")
            return 1
        print(f"ok   negative control: {name} is caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
