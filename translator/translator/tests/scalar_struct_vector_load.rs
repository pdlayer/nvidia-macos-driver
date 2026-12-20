//! A vector read through a pointer to a struct of scalar fields of the vector's size.
//!
//! The shader translator refused to load a struct holding two `i32` fields as a `float2`
//! (`cannot reinterpret load ... with non-bitcastable pointee`). Discord's `path_tile_vertex`
//! and Helium hit this lowering. Each scalar field becomes one lane, bitcast to the lane type
//! when the widths match.
use metal2vulkan::passes::{Stage, TransformOptions};
use metal2vulkan::{disassemble, translate_native_no_retry_constructed_with_options};

const PAIR: &str = r#"target triple = "air64_v28-apple-macosx26.7.0"

%struct.Pair = type { i32, i32 }

define <{ <4 x float> }> @vs(ptr addrspace(2) readonly %pairs, i32 %vid) {
entry:
  %n = zext i32 %vid to i64
  %pair = getelementptr inbounds %struct.Pair, ptr addrspace(2) %pairs, i64 %n
  %v = load <2 x float>, ptr addrspace(2) %pair, align 8
  %wide = shufflevector <2 x float> %v, <2 x float> undef, <4 x i32> <i32 0, i32 1, i32 0, i32 1>
  %ret = insertvalue <{ <4 x float> }> undef, <4 x float> %wide, 0
  ret <{ <4 x float> }> %ret
}

!air.vertex = !{!0}
!air.version = !{!7}
!air.language_version = !{!8}

!0 = !{ptr @vs, !1, !3}
!1 = !{!2}
!2 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!3 = !{!4, !6}
!4 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 2, !"air.struct_type_info", !5, !"air.arg_type_size", i32 8, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"Pair", !"air.arg_name", !"pairs"}
!5 = !{i32 0, i32 4, i32 0, !"int", !"x", i32 4, i32 4, i32 0, !"int", !"y"}
!6 = !{i32 1, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"vid"}
!7 = !{i32 2, i32 8, i32 0}
!8 = !{!"Metal", i32 2, i32 0, i32 0}
"#;

fn translate(ll: &str) -> Result<Vec<u8>, String> {
    translate_native_no_retry_constructed_with_options(ll, Stage::Vertex, TransformOptions::default())
}

fn spirv_val(spv: &[u8]) {
    let out = std::process::Command::new("spirv-val")
        .args(["--target-env", "vulkan1.2", "-"])
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .and_then(|mut c| {
            use std::io::Write;
            c.stdin.take().unwrap().write_all(spv)?;
            c.wait_with_output()
        });
    if let Ok(out) = out {
        assert!(
            out.status.success(),
            "spirv-val: {}{}",
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        );
    }
}

#[test]
fn a_float2_read_of_an_i32_pair_struct_extracts_and_bitcasts_both_fields() {
    let spv = translate(PAIR).unwrap_or_else(|e| panic!("the read must translate: {e}"));
    let asm = disassemble(&spv).expect("disassemble");
    assert_eq!(
        asm.lines()
            .filter(|l| l.contains("OpCompositeExtract") && l.contains("%4"))
            .count(),
        2,
        "{asm}"
    );
    assert_eq!(
        asm.lines().filter(|l| l.contains("OpBitcast")).count(),
        2,
        "{asm}"
    );
    assert!(asm.contains("OpCompositeConstruct"), "{asm}");
    spirv_val(&spv);
}

#[test]
fn a_float2_read_of_a_struct_with_mismatched_fields_is_still_refused() {
    let three = PAIR.replace("type { i32, i32 }", "type { i32, i32, i32 }");
    assert_ne!(three, PAIR);
    if let Ok(spv) = translate(&three) {
        panic!("a 3-field struct read as float2 translated ({} bytes)", spv.len());
    }
    let narrow = PAIR.replace("type { i32, i32 }", "type { i32, i8 }");
    assert_ne!(narrow, PAIR);
    if let Ok(spv) = translate(&narrow) {
        panic!("an i32/i8 struct read as float2 translated ({} bytes)", spv.len());
    }
}
