# mcpplibs/mysql-connector-cpp

[![Upstream: mysql/mysql-connector-cpp](https://img.shields.io/badge/upstream-mysql%2Fmysql--connector--cpp-4479A1?style=for-the-badge&logo=mysql&logoColor=white)](https://github.com/mysql/mysql-connector-cpp)

MySQL Connector/C++ packaged as a source library for
[mcpp](https://github.com/mcpp-community/mcpp): mcpp compiles it with your program, on
Linux (glibc), macOS (arm64) and Windows. No CMake at install time. On Linux aarch64
mcpp's default GCC targets musl, so build there with LLVM (`mcpp build --toolchain llvm@23.1.3`).

## Use it

```toml
[dependencies.compat]
mysql-connector-cpp = "26.7.0"                                   # X DevAPI
# mysql-connector-cpp = { version = "26.7.0", features = ["jdbc"] }  # and JDBC
```

```cpp
import compat.mysql_connector_cpp;   // or #include <mysqlx/xdevapi.h>, <mysql/jdbc.h>
```

The package is `compat.mysql-connector-cpp` in [mcpp-index](https://github.com/mcpplibs/mcpp-index).

## Versions

| Version | Upstream | Download | Uses |
|---|---|---|---|
| **26.7.0** | [26.7.0](https://github.com/mysql/mysql-connector-cpp/tree/26.7.0) | [v26.7.0-mcpp1](https://github.com/mcpplibs/mysql-connector-cpp/releases/tag/v26.7.0-mcpp1) | OpenSSL 3.5.9, zlib, lz4, zstd from the index |

## Features

| | |
|---|---|
| X DevAPI | Always |
| `jdbc` | The JDBC-style API; adds [`wellwei.libmysqlclient`](https://github.com/mcpplibs/libmysqlclient) |
| `staticlib` (default) | Defines `STATIC_CONCPP` for your program |
| `optimized` (default) | `-O3` whatever profile your program is built with |

## Documentation

| Document | What it covers |
|---|---|
| [Development](docs/development.md) | How the package is generated and tested, and how to release it |

## Licence

GPL-2.0-only with the Universal FOSS Exception, as upstream ([LICENSE](LICENSE)).
