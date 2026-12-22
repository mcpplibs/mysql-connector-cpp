#!/usr/bin/env python3
"""Build tooling for mcpplibs/mysql-connector-cpp.

The package is MySQL Connector/C++ (X DevAPI, and JDBC behind the `jdbc`
feature), built by mcpp from source. The input is upstream's release (pinned
below by sha256); its own CMake decides what is compiled, with which macros, and
which headers are public. Four subcommands:

  fetch      download the release, check it against the pinned sha256, unpack it
  configure  on one platform: run upstream's CMake, build and install it, and
             record the sources, the macros, the generated files and the headers
  assemble   merge the platforms into a source tree with an `mcpp.toml`
  pack       write the release archive from that tree

Python 3 standard library only; run with `python3 -I`.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import urllib.request

VERSION = "26.7.0"
INPUT_URL = f"https://github.com/mysql/mysql-connector-cpp/archive/refs/tags/{VERSION}.tar.gz"
INPUT_SHA256 = "b2299862eefc33fd71c0aac68328305671805fc955e6bd2578ef205c10f98550"
TOP = f"mysql-connector-cpp-{VERSION}"
HERE = os.path.dirname(os.path.abspath(__file__))

PLATFORMS = {
    "linux-x86_64": "linux",
    "linux-aarch64": "linux",
    "macos-arm64": "macos",
    "macos-x86_64": "macos",
    "windows-x86_64": "windows",
}
# CMake targets whose translation units make up the connector. zlib, lz4 and zstd
# are CMake targets too; the package takes those from the index instead.
TARGETS = ("cdk", "cdk_foundation", "cdk_mysqlx", "cdk_parser", "cdk_proto_mysqlx",
           "common", "devapi", "xapi", "libprotobuf-lite")
PROTOBUF = "cdk/extra/protobuf/protobuf-3.19.6/src"
# Upstream compiles with -std=c++17. The standard is graph-wide in mcpp and follows
# the consumer, so the package pins its own sources to this one (see the README).
STANDARD = "c++17"
STANDARD_VALUE = "201703L"
# A consumer may also link the index's protobuf; the private copy must not collide.
RENAME = "-Dprotobuf=mysqlx_protobuf"
SYSTEM_LIBRARIES = {
    "linux": ["resolv", "dl", "pthread"],
    "macos": ["resolv"],
    "windows": ["dnsapi", "ws2_32"],
}
DEPENDENCIES = {"openssl": "3.5.9", "zlib": "1.3.2", "zstd": "1.5.7", "lz4": "1.10.0"}
JDBC_DEFINES = ["CPPCONN_LIB_BUILD", "MYSQLCLIENT_STATIC_BINDING", "NOGDI", "NOMINMAX",
                "WIN32_LEAN_AND_MEAN"]
# mysql_client_api.cpp includes the selected proxy itself.
JDBC_SOURCES = ["include/jdbc/*.cpp", "include/jdbc/nativeapi/mysql_*.cpp",
                "include/jdbc/nativeapi/library_loader.cpp"]

# Appended to upstream's configure step: write the JDBC headers and copy the driver
# sources into include/jdbc, where the `jdbc` feature compiles them.
JDBC_HEADERS = r"""
# Prepare JDBC headers and sources for mcpp's optional jdbc feature.
configure_file(jdbc/VersionInfo.cmake.in jdbc/VersionInfo.cmake @ONLY)
include("${CMAKE_CURRENT_BINARY_DIR}/jdbc/VersionInfo.cmake")
set(MYSQL_VERSION "8.4.6")
set(MYSQL_NUM_VERSION 80406)
set(MYSQLCLIENT_STATIC_BINDING ON)
set(INSTALL_INCLUDE_DIR include/jdbc)
add_subdirectory(jdbc/cppconn)
configure_file(jdbc/driver/version_info.h.cmake jdbc/version_info.h @ONLY)
configure_file(jdbc/driver/nativeapi/binding_config.h.cm jdbc/binding_config.h)
install(FILES include/mysql/jdbc.h DESTINATION include/mysql COMPONENT JDBCDev)
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/jdbc/version_info.h"
  DESTINATION include/jdbc COMPONENT JDBCDev)
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/jdbc/binding_config.h"
  DESTINATION include/jdbc/nativeapi COMPONENT JDBCDev)
install(DIRECTORY jdbc/driver/ DESTINATION include/jdbc COMPONENT JDBCDev
  FILES_MATCHING PATTERN "*.h" PATTERN "*.cpp" PATTERN "mysql_telemetry.cpp" EXCLUDE)
"""

# Windows: CMake passes the known archives directly to lib.exe or llvm-lib.
MERGE = r"""
  if(WIN32 AND TYPE STREQUAL "STATIC")
    set(inputs)
    foreach(part xapi devapi common cdk cdk_parser cdk_mysqlx cdk_proto_mysqlx
                 cdk_foundation pb_libprotobuf-lite ext_zlib ext_lz4 ext_zstd)
      list(APPEND inputs "$<TARGET_FILE:${part}>")
    endforeach()
    add_custom_command(TARGET ${TARGET} POST_BUILD
      COMMAND "${CMAKE_AR}" /NOLOGO "/OUT:$<TARGET_FILE:${TARGET}>" ${inputs}
      VERBATIM)
    return()
  endif()
"""


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd, env=None):
    print("+", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, env=env)
    if r.returncode:
        die(f"command failed ({r.returncode}): {' '.join(cmd)}")


def read(path):
    with open(path, "rb") as f:
        return f.read().replace(b"\r\n", b"\n")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def replace_once(path, before, after):
    text = read(path).decode("utf-8")
    if text.count(before) != 1:
        die(f"patch anchor not found exactly once in {path}: {before!r} ({text.count(before)})")
    write(path, text.replace(before, after))


def files_under(root):
    out = []
    for d, dirs, files in os.walk(root):
        dirs.sort()
        out += [os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for f in files]
    return sorted(out)


# ----------------------------------------------------------------------- fetch
def cmd_fetch(a):
    os.makedirs(a.dest, exist_ok=True)
    tgz = os.path.join(a.dest, TOP + ".tar.gz")
    if not os.path.exists(tgz):
        print(f"fetch {INPUT_URL}")
        with urllib.request.urlopen(INPUT_URL) as r, open(tgz, "wb") as f:
            shutil.copyfileobj(r, f)
    with open(tgz, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != INPUT_SHA256:
        die(f"sha256 mismatch for {tgz}: expected {INPUT_SHA256}, downloaded {got}")
    tree = os.path.join(a.dest, TOP)
    if not os.path.isdir(tree):
        with tarfile.open(tgz) as t:
            t.extractall(a.dest, filter="data") if sys.version_info >= (3, 12) else t.extractall(a.dest)
    print(tree)


# ------------------------------------------------------------------- configure
def source_patches(src):
    """Changes to upstream's sources that ship in the package."""
    # Avoid the static client exporting the same compression helper as libmysqlclient.
    signature = "TCPIP_options::compression_algorithm_t get_compression_algorithm(std::string alg)"
    replace_once(os.path.join(src, "common/session.cc"), signature, "static " + signature)


def package_patches(tree):
    """Changes to upstream's sources that only the package needs, not the CMake
    run that precedes it; applied to the assembled tree."""
    # OpenSSL is a dependency of the package, which mcpp compiles and links: it is
    # not a library file named libssl.lib that the linker could be asked to find.
    replace_once(os.path.join(tree, "cdk/foundation/connection_openssl.cc"),
                 """  #if defined(WITH_SSL)
    #if OPENSSL_VERSION_NUMBER < 0x10100000L
      #pragma comment(lib,"ssleay32")
      #pragma comment(lib,"libeay32")
    #else
      #pragma comment(lib,"libssl")
      #pragma comment(lib,"libcrypto")
    #endif
  #endif
""", "")


def build_patches(src, windows):
    """Changes that only let upstream's own CMake run here."""
    replace_once(os.path.join(src, "CMakeLists.txt"), "show_config_options()\n",
                 "show_config_options()\n" + JDBC_HEADERS)
    # The external build drops the count after --parallel.
    replace_once(os.path.join(src, "cdk/cmake/dependency.cmake"), "-DOPTS=${build_opt}", "-DOPTS=")
    if not windows:
        return
    # Generate the lite schemas before Ninja resolves protoc's input paths.
    lite = 'file(MAKE_DIRECTORY "${LITE}")'
    replace_once(os.path.join(src, "cdk/protocol/mysqlx/CMakeLists.txt"), lite, lite + """

  set(src "${CMAKE_CURRENT_SOURCE_DIR}/${PROTOCOL}")
  set(tgt "${LITE}")
  include("${CMAKE_CURRENT_SOURCE_DIR}/make_lite_pb.cmake")
""")
    link = "target_link_libraries(${TARGET} PRIVATE ${ARGN})"
    replace_once(os.path.join(src, "cmake/libutils.cmake"), link, link + "\n" + MERGE)
    imported = "add_library(ext::${name} INTERFACE IMPORTED GLOBAL)"
    replace_once(os.path.join(src, "cdk/cmake/dependency.cmake"), imported,
                 imported + "\n        set_property(TARGET ${tgt} PROPERTY IMPORTED_GLOBAL TRUE)")


def words(command, windows):
    if not windows:
        return shlex.split(command)
    tokens = re.findall(r'(?:\\"|"(?:\\.|[^"\\])*"|[^\s"])+', command)
    return [t.replace('\\"', "\x00").replace('"', "").replace("\x00", '"') for t in tokens]


def compile_flags(argv):
    """The macros CMake gives one translation unit."""
    flags = []
    for i, w in enumerate(argv):
        if w in ("-D", "/D"):
            flags.append("-D" + argv[i + 1])
        elif w.startswith(("-D", "/D")) and len(w) > 2:
            flags.append("-D" + w[2:])
    return list(dict.fromkeys(flags))


def cmd_configure(a):
    windows = a.platform.startswith("windows")
    work = os.path.abspath(a.work)
    out = os.path.abspath(a.out)
    for d in (work, out):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    src = os.path.join(work, "src")
    shutil.copytree(a.src, src)
    source_patches(src)
    patched = os.path.join(out, "patched")
    write(os.path.join(patched, "common/session.cc"), read(os.path.join(src, "common/session.cc")))
    build_patches(src, windows)
    build = os.path.join(work, "build")
    install = os.path.join(out, "install")
    options = ["-DCMAKE_BUILD_TYPE=Release", "-DBUILD_STATIC=ON", "-DWITH_JDBC=OFF",
               "-DWITH_TESTS=OFF", "-DWITH_DOC=OFF", "-DWITH_HEADER_CHECKS=OFF",
               "-DCMAKE_INSTALL_LIBDIR=lib", "-DINSTALL_LIB_DIR_STATIC=lib",
               "-DCMAKE_INSTALL_PREFIX=" + install.replace(os.sep, "/"),
               "-DOPENSSL_USE_STATIC_LIBS=ON"]
    if a.openssl_root:
        options.append("-DWITH_SSL=" + a.openssl_root)
    options += ["-G", "Ninja" if windows else "Unix Makefiles"]
    # The environment variable reaches the nested builds (protobuf) too.
    env = dict(os.environ, CMAKE_EXPORT_COMPILE_COMMANDS="ON",
               CMAKE_BUILD_PARALLEL_LEVEL=str(os.cpu_count() or 4))
    if a.platform.startswith("macos"):
        env["MACOSX_DEPLOYMENT_TARGET"] = "14.0"
    run(["cmake", "-S", src, "-B", build, *options], env=env)
    run(["cmake", "--build", build, "--config", "Release", "--target", "connector",
         "--parallel", str(os.cpu_count() or 4)], env=env)
    for component in ("XDevAPIDev", "JDBCDev"):
        run(["cmake", "--install", build, "--config", "Release", "--component", component], env=env)

    pb_dir = os.path.join(build, "cdk", "protocol", "mysqlx", "protobuf")
    for name in sorted(os.listdir(pb_dir)):
        if name.endswith((".pb.cc", ".pb.h")):
            write(os.path.join(out, "pb", "protobuf", name), read(os.path.join(pb_dir, name)))
    write(os.path.join(out, "config.h"), read(os.path.join(build, "cdk/include/mysql/cdk/config.h")))

    roots = {os.path.realpath(src): "", os.path.realpath(pb_dir): "gen/pb/protobuf/"}
    databases = [os.path.join(d, "compile_commands.json")
                 for d, _, files in os.walk(build) if "compile_commands.json" in files]
    sources = {}
    for database in databases:
        with open(database) as f:
            entries = json.load(f)
        for entry in entries:
            argv = entry.get("arguments") or words(entry["command"], windows)
            target = re.search(r"CMakeFiles[/\\]([^/\\]+)\.dir", " ".join(argv))
            if not target or target.group(1) not in TARGETS:
                continue
            path = os.path.realpath(entry["file"])
            # Windows also lists resource files (protobuf's version.rc).
            if not path.lower().endswith((".c", ".cc", ".cpp")):
                continue
            for root, prefix in sorted(roots.items(), key=lambda r: -len(r[0])):
                if path.startswith(root + os.sep):
                    rel = prefix + os.path.relpath(path, root).replace(os.sep, "/")
                    break
            else:
                die(f"a source outside the tree: {path}")
            sources[rel] = compile_flags(argv)
    if not any(s.startswith(PROTOBUF) for s in sources):
        die("protobuf-lite's sources were not exported")
    with open(os.path.join(out, "variant.json"), "w") as f:
        json.dump({"platform": a.platform, "sources": sources}, f, indent=1, sort_keys=True)
    print(f"{a.platform}: {len(sources)} sources")


# -------------------------------------------------------------------- assemble
def dispatch(paths):
    """`paths` maps an operating system (or a platform) to the file to include."""
    lines = []
    conditions = [("windows-x86_64", "defined(_WIN32)"),
                  ("macos-arm64", "defined(__APPLE__) && defined(__aarch64__)"),
                  ("macos-x86_64", "defined(__APPLE__)"),
                  ("linux-x86_64", "defined(__x86_64__)")]
    for i, (name, condition) in enumerate(conditions):
        lines += [f"#{'if' if i == 0 else 'elif'} {condition}", f'#include "{paths[name]}"']
    lines += ["#else", f'#include "{paths["linux-aarch64"]}"', "#endif", ""]
    return "// mcpplibs/mysql-connector-cpp: the header upstream's CMake wrote for this platform.\n" \
        + "\n".join(lines)


STANDARD_GUARD = """\
// The package's C++ sources are compiled as upstream compiles them, by a per-file
// `-std=` in mcpp.toml. This file matches the same pattern: if mcpp ever stops
// honouring it, the build fails here. Compiled at a later standard, this library
// builds and then recurses forever in cdk::foundation's error comparison.
#if defined(_MSC_VER) && !defined(__clang__)
// cl.exe takes no `-std=`.
#elif __cplusplus != %s
#error "mcpplibs/mysql-connector-cpp: the per-file -std=%s did not take effect"
#endif
namespace mcpp_mysql_connector { int standard_guard = 0; }
""" % (STANDARD_VALUE, STANDARD)


def toml_list(items):
    return "[\n" + "".join(f"  {json.dumps(i)},\n" for i in items) + "]"


def globs_for(files, sources):
    """`dir/*.ext` where every such source of a directory is in `files`, else the files."""
    def key(f):
        return f.rsplit("/", 1)[0], os.path.splitext(f)[1]

    wanted, out = set(files), []
    for d, ext in sorted({key(f) for f in files}):
        members = [f for f in sources if key(f) == (d, ext)]
        if all(f in wanted for f in members):
            out.append(f"{d}/*{ext}")
        else:
            out += sorted(f for f in members if f in wanted)
    return out


def make_manifest(variants):
    by_os = {}
    for name, os_name in PLATFORMS.items():
        sources = variants[name]["sources"]
        if os_name in by_os and by_os[os_name] != sources:
            diff = sorted(f for f in set(by_os[os_name]) | set(sources) if by_os[os_name].get(f) != sources.get(f))
            die(f"{os_name}: its architectures compile different sources or flags: {diff[:20]}")
        by_os[os_name] = sources
    common_files = set.intersection(*(set(s) for s in by_os.values()))
    everything = [f for s in by_os.values() for f in s.values()]
    common_flags = [f for f in everything[0] if all(f in other for other in everything)]
    public = ["include", "include/jdbc", "include/jdbc/cppconn"]
    # include/mysqlx before include/jdbc: each has a version_info.h.
    private = ["config", "gen/pb", "include/mysqlx", "cdk/include", "cdk/parser",
               "cdk/extra/rapidjson/include", PROTOBUF]
    lines = [
        "[package]",
        'namespace   = "compat"',
        'name        = "mysql-connector-cpp"',
        f'version     = "{VERSION}"',
        'description = "MySQL Connector/C++ X DevAPI and optional JDBC (C++23 module)"',
        'license     = "GPL-2.0-only"',
        'repo        = "https://github.com/mcpplibs/mysql-connector-cpp"',
        'mcpp        = ">=2026.9.17.1"',
        "",
        "[language]",
        "import_std = false",
        "",
        "[targets.mysql_connector_cpp]",
        'kind = "lib"',
        "",
        "[build]",
        "include_dirs = " + toml_list(private + public),
        "private_include_dirs = " + toml_list(private),
        "cxxflags = " + toml_list([RENAME] + common_flags),
        "sources = " + toml_list(["src/connector.cppm", "src/mcpp_std_guard.cpp"] + sorted(common_files)),
        "flags = [",
        f'  {{ glob = "**/*.cc", cxxflags = ["-std={STANDARD}"] }},',
        f'  {{ glob = "**/*.cpp", cxxflags = ["-std={STANDARD}"] }},',
        "]",
        "",
        "# <mysqlx/common/api.h> decorates the API with __declspec(dllimport) unless",
        "# STATIC_CONCPP is defined, so it has to be on and reach the consumer. Upstream",
        "# builds optimized; `default-features = false` follows the consumer's profile.",
        "[features]",
        'default   = ["staticlib", "optimized"]',
        'staticlib = { defines = ["STATIC_CONCPP"] }',
        'optimized = { flags = [ { glob = "**/*.cc", cxxflags = ["-O3"] }, { glob = "**/*.cpp", cxxflags = ["-O3"] } ] }',
        f"jdbc      = {{ defines = {json.dumps(JDBC_DEFINES)}, sources = {json.dumps(JDBC_SOURCES)} }}",
        "",
        "[feature-deps.jdbc.wellwei]",
        'libmysqlclient = "8.4.6"',
        "",
        "[dependencies.compat]",
    ]
    lines += [f'{k} = "{v}"' for k, v in DEPENDENCIES.items()]
    lines.append("")
    for os_name, sources in by_os.items():
        own = sorted(set(sources) - common_files)
        groups = {}
        for f, flags in sorted(sources.items()):
            extra = tuple(x for x in flags if x not in common_flags)
            if extra:
                groups.setdefault(extra, []).append(f)
        if own or groups:
            lines.append(f"[target.'cfg({os_name})'.build]")
            if own:
                lines.append("sources = " + toml_list(own))
            if groups:
                entries = [f"  {{ glob = {json.dumps(g)}, cxxflags = {json.dumps(list(extra))} }},"
                           for extra, fs in groups.items() for g in globs_for(fs, sources)]
                lines.append("flags = [\n" + "\n".join(entries) + "\n]")
            lines.append("")
        lines.append(f"[target.'cfg({os_name})'.runtime]")
        lines.append("libraries = " + json.dumps(SYSTEM_LIBRARIES[os_name]))
        lines.append("")
    lines += ["[[runtime.deploy]]", 'from = "LICENSE.txt"', 'to   = "licenses/mysql-connector-cpp"', ""]
    return "\n".join(lines)


NOTICE = f"""\
# mcpplibs/mysql-connector-cpp {VERSION}

MySQL Connector/C++ {VERSION} (GPL-2.0-only with the Universal FOSS Exception, see
LICENSE.txt) packaged as an mcpp source library by
https://github.com/mcpplibs/mysql-connector-cpp from
{INPUT_URL}
(sha256 {INPUT_SHA256}).

* `mcpp.toml` describes the build to mcpp; zlib, lz4, zstd and OpenSSL come from
  the index. protobuf-lite 3.19.6 and rapidjson are upstream's bundled copies; the
  private protobuf is compiled in the namespace `mysqlx_protobuf`.
* `include/` is what upstream's install step writes; `gen/pb/` what its protoc
  writes; `config/` its CMake's `config.h` per platform.
* `src/connector.cppm` is the module `compat.mysql_connector_cpp`.
* `common/session.cc`: `get_compression_algorithm` is static.
* `cdk/foundation/connection_openssl.cc`: the `#pragma comment(lib, ...)` lines that
  name OpenSSL's library files are removed; OpenSSL is a dependency of the package.
"""


def cmd_assemble(a):
    variants = {}
    for name in PLATFORMS:
        with open(os.path.join(a.variants, name, "variant.json")) as f:
            variants[name] = json.load(f)
    out = os.path.abspath(a.out)
    shutil.rmtree(out, ignore_errors=True)
    for d in ("cdk/include", "cdk/core", "cdk/foundation", "cdk/mysqlx", "cdk/parser", "cdk/protocol",
              "cdk/extra/rapidjson/include", PROTOBUF + "/google/protobuf", "common", "devapi", "xapi"):
        shutil.copytree(os.path.join(a.src, d), os.path.join(out, d),
                        ignore=shutil.ignore_patterns("tests", "compiler", "testdata", "testing",
                                                      "*unittest*", "CMakeLists.txt"))
    for name in ("LICENSE.txt",):
        write(os.path.join(out, name), read(os.path.join(a.src, name)))
    package_patches(out)
    reference = os.path.join(a.variants, "linux-x86_64")

    def variant_file(name, rel):
        return os.path.join(a.variants, name, rel)

    # What must not differ between platforms.
    for rel in ["pb/" + r for r in files_under(os.path.join(reference, "pb"))] + ["patched/common/session.cc"]:
        for name in PLATFORMS:
            if read(variant_file(name, rel)) != read(variant_file("linux-x86_64", rel)):
                die(f"{name}: {rel} differs from linux-x86_64")
    for rel in files_under(os.path.join(reference, "pb")):
        write(os.path.join(out, "gen/pb", rel), read(os.path.join(reference, "pb", rel)))
    write(os.path.join(out, "common/session.cc"), read(os.path.join(reference, "patched/common/session.cc")))

    # config.h: one per platform behind a dispatcher.
    for name in PLATFORMS:
        write(os.path.join(out, "config", name, "config.h"), read(variant_file(name, "config.h")))
    write(os.path.join(out, "config/mysql/cdk/config.h"),
          dispatch({name: f"../../{name}/config.h" for name in PLATFORMS}))

    # The public headers (and the JDBC driver sources beside them). A header that
    # differs between platforms ships once per platform behind a dispatcher.
    include = {name: os.path.join(a.variants, name, "install", "include") for name in PLATFORMS}
    listing = files_under(include["linux-x86_64"])
    for name in PLATFORMS:
        if files_under(include[name]) != listing:
            die(f"{name} installs other headers than linux-x86_64: "
                f"{sorted(set(files_under(include[name])) ^ set(listing))[:20]}")
    dispatched = []
    for rel in listing:
        contents = {name: read(os.path.join(include[name], rel)) for name in PLATFORMS}
        target = os.path.join(out, "include", rel)
        if len(set(contents.values())) == 1:
            write(target, contents["linux-x86_64"])
            continue
        if not rel.endswith(".h"):
            die(f"{rel} differs between platforms")
        dispatched.append(rel)
        paths = {}
        for name, data in contents.items():
            copy = os.path.join(out, "include", os.path.dirname(rel), f"mcpp-{name}", os.path.basename(rel))
            write(copy, data)
            paths[name] = f"mcpp-{name}/{os.path.basename(rel)}"
        write(target, dispatch(paths))
    print(f"headers that differ between platforms: {dispatched}")

    write(os.path.join(out, "src/connector.cppm"), read(os.path.join(HERE, "..", "src", "connector.cppm")))
    write(os.path.join(out, "src/mcpp_std_guard.cpp"), STANDARD_GUARD)
    manifest = make_manifest(variants)
    missing = sorted({s for v in variants.values() for s in v["sources"]
                      if not os.path.isfile(os.path.join(out, s))})
    if missing:
        die("sources missing from the tree: " + ", ".join(missing[:20]))
    write(os.path.join(out, "mcpp.toml"), manifest)
    write(os.path.join(out, "NOTICE-MCPP.md"), NOTICE)
    print(f"assembled {out}: {len(files_under(out))} files")


# ------------------------------------------------------------------------ pack
def cmd_pack(a):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as t:
        seen = set()

        def add_dir(name):
            if name not in seen:
                seen.add(name)
                ti = tarfile.TarInfo(name)
                ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, 0
                t.addfile(ti)

        add_dir(TOP)
        for rel in files_under(a.tree):
            parts = rel.split("/")
            for i in range(1, len(parts)):
                add_dir(f"{TOP}/" + "/".join(parts[:i]))
            path = os.path.join(a.tree, rel)
            ti = tarfile.TarInfo(f"{TOP}/{rel}")
            ti.size, ti.mode, ti.mtime = os.path.getsize(path), 0o644, 0
            with open(path, "rb") as f:
                t.addfile(ti, f)
    raw = buf.getvalue()
    with open(a.out, "wb") as raw_f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_f, mtime=0, compresslevel=9) as g:
            g.write(raw)
    with open(a.out, "rb") as f:
        print(f"sha256 {hashlib.sha256(f.read()).hexdigest()}  (archive)")
    print(f"sha256 {hashlib.sha256(raw).hexdigest()}  (uncompressed tar: the reproducible identity)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch"); p.add_argument("dest"); p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("configure")
    p.add_argument("--src", required=True); p.add_argument("--platform", choices=PLATFORMS, required=True)
    p.add_argument("--work", required=True); p.add_argument("--out", required=True)
    p.add_argument("--openssl-root", default=None); p.set_defaults(fn=cmd_configure)
    p = sub.add_parser("assemble")
    p.add_argument("--src", required=True); p.add_argument("--variants", required=True)
    p.add_argument("--out", required=True); p.set_defaults(fn=cmd_assemble)
    p = sub.add_parser("pack"); p.add_argument("--tree", required=True); p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_pack)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
