#!/usr/bin/env python3
"""Verify debug-only DMA quarantine and watchpage are gated behind nv_diag_on().

Safety checks (nv_xnu_kmap_overlap and nv_q_release) must stay unconditional.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "kexts/NVRM/os-xnu2.cpp").read_text()


def check_quarantine(text: str) -> list[str]:
    errs = []

    astart = text.index("NV_STATUS NV_API_CALL nv_alloc_pages(")
    aend = text.index("NV_STATUS NV_API_CALL nv_free_pages(", astart)
    abody = text[astart:aend]
    if "if (nv_diag_on()) {\n        nv_watch_init(); nv_q_init();" not in abody:
        errs.append("nv_alloc_pages does not gate nv_watch_init/nv_q_init behind nv_diag_on()")
    if "run = (NvU32)(len / PAGE_SIZE);" not in abody:
        errs.append("nv_alloc_pages does not coalesce contiguous getPhysicalSegment runs")

    fstart = text.index("NV_STATUS NV_API_CALL nv_free_pages(")
    fend = text.index("void *NV_API_CALL nv_alloc_kernel_mapping(", fstart)
    fbody = text[fstart:fend]
    if "if (nv_xnu_kmap_overlap(p, len)) pinned = true;" not in fbody:
        errs.append("nv_free_pages dropped unconditional nv_xnu_kmap_overlap check")
    if "if (diag) nv_watch_range(" not in fbody:
        errs.append("nv_free_pages does not gate nv_watch_range behind diag")
    if "if (diag) nv_q_put(a); else nv_q_release(a);" not in fbody:
        errs.append("nv_free_pages does not bypass nv_q_put via nv_q_release when diag is off")

    dstart = text.index("extern \"C\" void nv_pm_alias_drop(")
    dend = text.index("\n}\n", dstart)
    dbody = text[dstart:dend]
    if "if (nv_diag_on()) nv_q_put(a); else nv_q_release(a);" not in dbody:
        errs.append("nv_pm_alias_drop does not gate nv_q_put behind nv_diag_on()")

    return errs


def main() -> int:
    errs = check_quarantine(SRC)
    if errs:
        for e in errs:
            print("FAIL:", e)
        return 1
    print("ok   quarantine/watchpage gated behind nv_diag_on(), safety checks preserved, segments coalesced")

    controls = [
        ("ungated nv_q_put in nv_free_pages", "if (diag) nv_q_put(a); else nv_q_release(a);", "nv_q_put(a);"),
        ("dropped nv_xnu_kmap_overlap", "if (nv_xnu_kmap_overlap(p, len)) pinned = true;", "/* removed */"),
        ("ungated nv_watch_init", "if (nv_diag_on()) {\n        nv_watch_init(); nv_q_init();", "if (true) {\n        nv_watch_init(); nv_q_init();"),
    ]
    for name, old, new in controls:
        mut = SRC.replace(old, new, 1)
        if not check_quarantine(mut):
            print(f"FAIL: negative control ({name}) passed")
            return 1
        print(f"ok   negative control: {name} is caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
