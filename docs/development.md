# Development

## How the package is made

The input is upstream's 26.7.0 release, pinned by sha256 in `mcpp/tools/package.py`.
Upstream's own CMake decides what is compiled:

1. `configure`, on each of the five platforms, runs that CMake, builds the connector,
   installs its two header components and records the sources, the macros, `config.h`
   and the protobuf code `protoc` generated.
2. `assemble` merges the platforms into a source tree with an `mcpp.toml`. A header
   that differs between platforms ships once per platform behind a dispatcher.
3. `pack` writes a deterministic archive.

## The C++ standard

Upstream compiles with `-std=c++17`. The standard is graph-wide in mcpp and follows the
consumer, so the package pins its own sources with a per-file `-std=c++17` in `flags`,
and `src/mcpp_std_guard.cpp` fails the build if that stops taking effect.

This is not cosmetic. Compiled at C++20 or later, `cdk::foundation::operator==(T, const
error_code&)` selects itself through the reversed candidate and recurses until the stack
overflows, and `data_source.h`'s `std::set` does not compile. mcpp documents `-std=` as
something not to put in `cxxflags`, so this is behaviour it does not promise.

## Bundled code

protobuf-lite 3.19.6 and rapidjson are upstream's copies. The private protobuf is
compiled with `-Dprotobuf=mysqlx_protobuf`, so a program can link the index's
`compat.protobuf` too. zlib, lz4, zstd and OpenSSL come from the index.

## Changes to upstream

- `common/session.cc`: `get_compression_algorithm` is `static`, so it does not collide
  with `libmysqlclient`'s.
- `cdk/foundation/connection_openssl.cc`: the `#pragma comment(lib, ...)` lines naming
  `libssl` and `libcrypto` are removed. The index's OpenSSL is compiled into the program's
  dependency graph and has no library file of either name, so Windows links failed on
  them.

## Tests

The workflow generates the archive on the five platforms, then builds a consumer with
the `jdbc` feature and runs it with a real MySQL server: the X DevAPI over TLS and in
plaintext, documents, JDBC prepared statements, the headers and the module. Linux GCC,
LLVM and aarch64 (LLVM: the default GCC there targets musl), a `c++26` consumer, a consumer that also links the index's protobuf,
macOS arm64, Windows. macOS x86_64 is
packaged and not built: mcpp has no release for that host.

The `libmysqlclient` it builds with is the release of
[mcpplibs/libmysqlclient](https://github.com/mcpplibs/libmysqlclient).

## Releasing

1. Take `mysql-connector-cpp-26.7.0-mcpp.tar.gz` from a green run of the workflow.
2. Rename it `mysql-connector-cpp-26.7.0-mcpp<N>.tar.gz`, tag `v26.7.0-mcpp<N>` (never
   moved), and create the release with the archive and its `.sha256`.
3. Mirror it to GitCode `mcpp-res/mysql-connector-cpp` and register it in the index.
