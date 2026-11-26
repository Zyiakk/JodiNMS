//! One C entry point for tkaread/oodle_native.py: an Oodle block (Kraken and the other formats oozextract reads)
//! into a buffer of its uncompressed size. oozextract is pure Rust, so a broken or hostile pak gives an error, not memory
//! corruption; a panic is caught here and never crosses into Python.

use std::panic::{catch_unwind, AssertUnwindSafe};

/// Bytes written (== dst_len on success), or -1 when the data is not a valid block of that size.
///
/// # Safety
/// src must point to src_len readable bytes and dst to dst_len writable bytes (ctypes buffers of those sizes).
#[no_mangle]
pub unsafe extern "C" fn tka_oodle_decompress(src: *const u8, src_len: usize, dst: *mut u8, dst_len: usize) -> i64 {
    if src.is_null() || dst.is_null() {
        return -1;
    }
    let input = std::slice::from_raw_parts(src, src_len);
    let output = std::slice::from_raw_parts_mut(dst, dst_len);
    match catch_unwind(AssertUnwindSafe(|| oozextract::Extractor::new().read_from_slice(input, output))) {
        Ok(Ok(n)) => n as i64,
        _ => -1,
    }
}

/// Version of this library, so a stale build next to newer Python code is noticed (oodle_native.ABI).
#[no_mangle]
pub extern "C" fn tka_oodle_abi() -> i32 {
    1
}
