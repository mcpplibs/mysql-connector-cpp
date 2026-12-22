// What a user's program does with the connector. With MYSQL_TEST_HOST set it
// talks to that server: the X DevAPI (over TLS and in plaintext) and JDBC.
// Without it only the API is checked, unless MYSQL_TEST_REQUIRE_SERVER is set.
#include <cstdio>
#include <cstdlib>
#include <list>
#include <memory>
#include <string>

import compat.mysql_connector_cpp;

bool headers_agree();

namespace {

const char* env(const char* name, const char* fallback = "") {
    const char* v = std::getenv(name);
    return v ? v : fallback;
}

int fail(const char* what) {
    std::printf("FAIL: %s\n", what);
    return 1;
}

int xdevapi(const char* ssl_mode) {
    const std::string uri = std::string("mysqlx://") + env("MYSQL_TEST_USER", "root") + ":"
        + env("MYSQL_TEST_PASSWORD") + "@" + env("MYSQL_TEST_HOST") + ":"
        + env("MYSQL_TEST_X_PORT", "33060") + "/?ssl-mode=" + ssl_mode;
    mysqlx::Session session(uri);
    mysqlx::Row row = session.sql("SELECT 'mcpp', 6 * 7").execute().fetchOne();
    if (row[0].get<std::string>() != "mcpp" || row[1].get<int>() != 42) return fail("x sql");

    session.sql("CREATE DATABASE IF NOT EXISTS mcpp_ci").execute();
    mysqlx::Schema schema = session.getSchema("mcpp_ci");
    mysqlx::Collection docs = schema.createCollection("docs", true);
    docs.remove("true").execute();
    docs.add(mysqlx::DbDoc(R"({"name":"mcpp","n":1})")).execute();
    mysqlx::DbDoc found = docs.find("name = :name").bind("name", "mcpp").execute().fetchOne();
    if (found["n"].get<int>() != 1) return fail("x document");
    schema.dropCollection("docs");
    std::printf("x devapi ok (ssl-mode=%s)\n", ssl_mode);
    return 0;
}

int jdbc() {
    sql::mysql::MySQL_Driver* driver = compat::mysql_connector_cpp::get_mysql_driver_instance();
    const std::string url = std::string("tcp://") + env("MYSQL_TEST_HOST") + ":"
        + env("MYSQL_TEST_PORT", "3306");
    std::unique_ptr<sql::Connection> connection(
        driver->connect(url.c_str(), env("MYSQL_TEST_USER", "root"), env("MYSQL_TEST_PASSWORD")));
    std::unique_ptr<sql::PreparedStatement> statement(connection->prepareStatement("SELECT ? + 1"));
    statement->setInt(1, 41);
    std::unique_ptr<sql::ResultSet> result(statement->executeQuery());
    if (!result->next() || result->getInt(1) != 42) return fail("jdbc prepared");
    std::printf("jdbc ok\n");
    return 0;
}

}  // namespace

int main() {
    if (!headers_agree()) return fail("headers");
    mysqlx::Value value(std::string("mcpp"));
    if (value.get<std::string>() != "mcpp") return fail("module");
    if (*env("MYSQL_TEST_HOST")) {
        try {
            // TLS first: the server then has the password cached for plaintext.
            if (int r = xdevapi("required")) return r;
            if (int r = xdevapi("disabled")) return r;
            if (int r = jdbc()) return r;
        } catch (const mysqlx::Error& e) {
            std::printf("FAIL: %s\n", e.what());
            return 1;
        } catch (const sql::SQLException& e) {
            std::printf("FAIL: %s\n", e.what());
            return 1;
        }
    } else if (*env("MYSQL_TEST_REQUIRE_SERVER")) {
        return fail("MYSQL_TEST_HOST is not set");
    }
    std::printf("ok\n");
    return 0;
}
