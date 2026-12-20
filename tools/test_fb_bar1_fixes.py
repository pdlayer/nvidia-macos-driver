#!/usr/bin/env python3
"""Verify NVRMFB scanout BAR1 mapping leak and vramGrant display-gate fixes.

Checks that:
1. NVKMS_KAPI_MAPPING_TYPE_USER is mapped only lazily after verifyAperture(kernelPhys) fails,
   and fUserPhys is unmapped in NVRMNVDAFramebuffer::stop().
2. vramGrant() drops NVRMDisplayGate before nvu_zero_wide() and re-acquires it before publishing,
   and cleans up gVramHoles on probe/insert failure.

Negative controls mutate copies of the source to match the pre-fix patterns and assert failure.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "kexts/NVRMFB/fb/nvrm-fb.cpp").read_text()


def check_fb_bar1(text: str) -> list[str]:
    errs = []

    # 1. Lazy fUserPhys mapping in kapiInit
    kstart = text.index("bool NVRMNVDAFramebuffer::kapiInit()")
    kend = text.index("\n}\n", kstart)
    kbody = text[kstart:kend]

    user_map_pos = kbody.find("mapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_USER, &fUserPhys)")
    verify_k_pos = kbody.find('verifyAperture(kernelPhys, "kernelPhys")')
    if user_map_pos < 0:
        errs.append("kapiInit missing lazy USER mapping fallback")
    elif verify_k_pos < 0 or user_map_pos < verify_k_pos:
        errs.append("kapiInit maps NVKMS_KAPI_MAPPING_TYPE_USER before verifyAperture(kernelPhys) fails")

    # 2. fUserPhys unmapped in stop()
    sstart = text.index("void NVRMNVDAFramebuffer::stop(")
    send = text.index("\n}\n", sstart)
    sbody = text[sstart:send]
    if "fKms->unmapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_USER, fUserPhys)" not in sbody:
        errs.append("stop() does not unmap fUserPhys")
    if sbody.count("fKms->unmapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_USER, fUserPhys)") != 1:
        errs.append("stop() unmaps fUserPhys more than once")

    # 3. vramGrant drops NVRMDisplayGate around nvu_zero_wide
    vstart = text.index("bool NVRMNVDAFramebuffer::vramGrant(")
    vend = text.index("\nbool NVRMNVDAFramebuffer::vramRelease(", vstart)
    vbody = text[vstart:vend]

    zero_pos = vbody.find("nvu_zero_wide(kva, (size_t)want);")
    if zero_pos < 0:
        errs.append("vramGrant missing nvu_zero_wide")
    else:
        before = vbody[:zero_pos]
        after = vbody[zero_pos:]
        before_code = "\n".join(ln for ln in before.splitlines() if not ln.lstrip().startswith("//"))
        if before.count("NVRMDisplayGate gate;") != 1 or not before_code.rstrip().endswith("}"):
            errs.append("vramGrant does not exit the first NVRMDisplayGate scope before nvu_zero_wide")
        if "NVRMDisplayGate gate;" not in after:
            errs.append("vramGrant does not re-acquire NVRMDisplayGate after nvu_zero_wide")
        if after.count("nvrmHolesRemove(&gVramHoles, phys - fBar1Base, want);") < 2:
            errs.append("vramGrant does not remove BAR1 hole on both probe and insert failure")

    return errs


def main() -> int:
    errs = check_fb_bar1(SRC)
    if errs:
        for e in errs:
            print("FAIL:", e)
        return 1
    print("ok   NVRMFB lazy fUserPhys, stop() cleanup, and unlocked vramGrant zeroing")

    # Negative control 1: eager USER map before verifyAperture(kernelPhys)
    bad_eager = SRC.replace(
        'NvU64 userPhys   = 0;',
        'NvU64 userPhys   = 0;\n        if (fKms->mapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_USER, &fUserPhys)) userPhys = 1;',
        1,
    )
    if not check_fb_bar1(bad_eager):
        print("FAIL: negative control 1 (eager fUserPhys) passed")
        return 1
    print("ok   negative control: eager fUserPhys mapping is caught")

    # Negative control 2: missing unmap in stop()
    bad_stop = SRC.replace(
        "fKms->unmapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_USER, fUserPhys);",
        "/* leaked */",
    )
    if not check_fb_bar1(bad_stop):
        print("FAIL: negative control 2 (leaked fUserPhys in stop) passed")
        return 1
    print("ok   negative control: leaked fUserPhys in stop() is caught")

    # Negative control 3: single unbroken gate across nvu_zero_wide
    bad_gate = SRC.replace("NVRMDisplayGate gate;\n    if (!gate.valid() || !fKms || !fDev)", "/* no re-lock */", 1)
    if not check_fb_bar1(bad_gate):
        print("FAIL: negative control 3 (missing re-acquired gate) passed")
        return 1
    print("ok   negative control: missing vramGrant gate re-acquire is caught")

    return 0


if __name__ == "__main__":
    sys.exit(main())
