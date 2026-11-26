# Source of the native Oodle decoder

This folder holds the source of `../tkaoodle.dll` and `../libtkaoodle.so`: a small C entry point (`src/lib.rs`)
around the crate [oozextract](https://crates.io/crates/oozextract). The libraries are treated as GPL-3.0-or-later (see
`../../LICENSES.md` and `../LICENSE-GPL-3.0.txt`).

`vendor/oozextract-0.5.7/` is the unchanged source of oozextract 0.5.7 as published on crates.io, included
because the libraries are distributed under the GPL. It is there to be read: the build below does not use it. The
build fetches oozextract and the remaining crates from crates.io, in the versions pinned by `Cargo.lock`.

Build, with a Rust toolchain:

    # Linux: libtkaoodle.so
    cargo build --release --locked

    # Windows: tkaoodle.dll, with a mingw-w64 linker
    cargo build --release --locked --target x86_64-pc-windows-gnu

The shipped binaries were built with `--remap-path-prefix` so that they carry no paths of the build machine.
Copy the result (`target/release/libtkaoodle.so`, or `target/x86_64-pc-windows-gnu/release/tkaoodle.dll`) to `tkaread/native/`.
