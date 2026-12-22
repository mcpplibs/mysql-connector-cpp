module;
#ifndef STATIC_CONCPP
#define STATIC_CONCPP
#endif
#include <mysqlx/xdevapi.h>
#ifdef MCPP_FEATURE_JDBC
#include <mysql/jdbc.h>
#endif

export module compat.mysql_connector_cpp;

export namespace mysqlx {
using ::mysqlx::Session;
using ::mysqlx::SessionSettings;
using ::mysqlx::SessionOption;
using ::mysqlx::SSLMode;
using ::mysqlx::Client;
using ::mysqlx::ClientOption;
using ::mysqlx::Schema;
using ::mysqlx::Collection;
using ::mysqlx::Table;
using ::mysqlx::Value;
using ::mysqlx::DbDoc;
using ::mysqlx::Row;
using ::mysqlx::Column;
using ::mysqlx::Result;
using ::mysqlx::RowResult;
using ::mysqlx::DocResult;
using ::mysqlx::SqlResult;
using ::mysqlx::SqlStatement;
using ::mysqlx::Error;
using ::mysqlx::expr;
}

#ifdef MCPP_FEATURE_JDBC
export namespace sql {
using ::sql::Connection;
using ::sql::ConnectOptionsMap;
using ::sql::Driver;
using ::sql::Statement;
using ::sql::PreparedStatement;
using ::sql::ResultSet;
using ::sql::ResultSetMetaData;
using ::sql::DatabaseMetaData;
using ::sql::SQLException;
using ::sql::SQLString;
namespace mysql {
using ::sql::mysql::MySQL_Driver;
using ::sql::mysql::MySQL_Connection;
}
}

export namespace compat::mysql_connector_cpp {
sql::mysql::MySQL_Driver* get_mysql_driver_instance() {
    return sql::mysql::get_mysql_driver_instance();
}
}
#endif
