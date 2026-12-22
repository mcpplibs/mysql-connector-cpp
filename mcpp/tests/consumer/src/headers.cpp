// The header surface, in its own translation unit: the module one is main.cpp.
#include <mysql/jdbc.h>
#include <mysqlx/xdevapi.h>

#include <string>

bool headers_agree() {
    mysqlx::Value value(std::string("mcpp"));
    sql::mysql::MySQL_Driver* driver = sql::mysql::get_mysql_driver_instance();
    return value.get<std::string>() == "mcpp" && driver && driver->getMajorVersion() == 26
        && driver->getMinorVersion() == 7;
}
