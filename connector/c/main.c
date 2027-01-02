#include "worker.h"
#include <signal.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

_Noreturn void fail(const char *error) {
    fprintf(stderr, "duavia-cdc-c: %s\n", error);
    exit(EXIT_FAILURE);
}

static void option(MYSQL *db, enum mysql_option key, const void *value) {
    if (mysql_options(db, key, value)) fail("connection option unavailable");
}

static int ca_bundle(MYSQL *db, const char *pem) {
    if (!*pem) return -1;
    int fd = memfd_create("duavia-ca", MFD_CLOEXEC);
    if (fd < 0) fail("CA initialization failed");
    size_t size = strlen(pem);
    while (size) {
        ssize_t written = write(fd, pem, size);
        if (written <= 0) fail("CA initialization failed");
        size -= (size_t)written;
        pem += written;
    }
    char path[64];
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    option(db, MYSQL_OPT_SSL_CA, path);
    return fd;
}

static const char *socket_path(Json *cfg) {
    Json *value;
    if (!json_object_object_get_ex(cfg, "mysqlSocket", &value)) return NULL;
    if (!json_object_is_type(value, json_type_string)) fail("mysql-socket");
    const char *path = json_object_get_string(value);
    struct stat status;
    if (!path || *path != '/' || strlen(path) != (size_t)json_object_get_string_len(value) ||
        strlen(path) >= sizeof(((struct sockaddr_un *)0)->sun_path) || strpbrk(path, "\r\n;") ||
        json_object_object_get_ex(cfg, "host", &value) || json_object_object_get_ex(cfg, "port", &value) ||
        json_object_object_get_ex(cfg, "mysqlCa", &value) || json_object_object_get_ex(cfg, "mysqlDsn", &value) ||
        json_object_object_get_ex(cfg, "ca", &value) || stat(path, &status) || !S_ISSOCK(status.st_mode))
        fail("mysql-socket");
    return path;
}

static MYSQL *connect_source(struct json_object *cfg) {
    const char *socket = socket_path(cfg);
    MYSQL *db = mysql_init(NULL);
    if (!db) fail("client initialization failed");
    unsigned protocol = socket ? MYSQL_PROTOCOL_SOCKET : MYSQL_PROTOCOL_TCP, timeout = 5, read_timeout = 20;
    unsigned long packet = 1024UL * 1024 * 1024;
    my_bool tls = !socket, no = 0;
    option(db, MYSQL_OPT_PROTOCOL, &protocol);
    option(db, MYSQL_OPT_CONNECT_TIMEOUT, &timeout);
    option(db, MYSQL_OPT_WRITE_TIMEOUT, &timeout);
    option(db, MYSQL_OPT_READ_TIMEOUT, &read_timeout);
    option(db, MYSQL_OPT_MAX_ALLOWED_PACKET, &packet);
    option(db, MYSQL_OPT_RECONNECT, &no);
    option(db, MYSQL_SET_CHARSET_NAME, "utf8mb4");
    option(db, MYSQL_OPT_SSL_ENFORCE, &tls);
    option(db, MYSQL_OPT_SSL_VERIFY_SERVER_CERT, &tls);
    int fd = socket ? -1 : ca_bundle(db, setting(cfg, "ca"));
    if (!mysql_real_connect(db, socket ? "localhost" : setting(cfg, "host"), setting(cfg, "user"),
                            setting(cfg, "password"), NULL, socket ? 0 : integer(cfg, "port", 1, 65535),
                            socket, socket ? 0 : CLIENT_SSL)) {
        if (!socket) fail("TLS connection failed");
        if (mysql_errno(db) == 1045) fail("invalid-credentials");
        fail(mysql_errno(db) == 2002 ? "mysql-socket" : "database-unavailable");
    }
    if (fd >= 0) close(fd);
    const char *cipher = mysql_get_ssl_cipher(db);
    if (!socket && (!cipher || !*cipher)) fail("TLS required");
    return db;
}

static void subscribe(MYSQL *db, struct json_object *cfg, Stream *stream) {
    const char *name = setting(cfg, "database");
    if (strlen(name) >= sizeof stream->database) fail("invalid database");
    strcpy(stream->database, name);
    const char *file = setting(cfg, "file");
    filename(stream, (const uint8_t *)file, strlen(file));
    unsigned long pos = integer(cfg, "pos", 4, UINT32_MAX);
    unsigned server = integer(cfg, "serverId", 1, UINT32_MAX);
    if (mysql_query(db, "SET @source_binlog_checksum=@@GLOBAL.binlog_checksum,"
                        "@source_heartbeat_period=2000000000"))
        fail("replication settings unavailable");
    MARIADB_RPL *rpl = mariadb_rpl_init(db);
    if (!rpl || mysql_errno(db) ||
        mariadb_rpl_optionsv(rpl, MARIADB_RPL_FILENAME, file, strlen(file)) ||
        mariadb_rpl_optionsv(rpl, MARIADB_RPL_START, pos) ||
        mariadb_rpl_optionsv(rpl, MARIADB_RPL_SERVER_ID, server) ||
        mariadb_rpl_open(rpl))
        fail("cannot start replication");
    stream->crc = rpl->artificial_checksum != 0;
}

int main(int argc, char **argv) {
    (void)argv;
    if (argc != 1) fail("expected configuration on stdin");
    signal(SIGTERM, SIG_DFL);
    Json *cfg = receive();
    const char *mode = setting(cfg, "mode");
    if (strcmp(mode, "capture")) {
        if (!strcmp(mode, "delivery")) delivery(cfg);
        else if (!strcmp(mode, "dispatch")) dispatch(cfg);
        else if (!strcmp(mode, "inbox")) inbox(cfg);
        else fail("invalid mode");
        json_object_put(cfg);
        return EXIT_SUCCESS;
    }
    MYSQL *db = connect_source(cfg);
    Stream stream = {0};
    subscribe(db, cfg, &stream);
    json_object_put(cfg);
    transaction_start();
    for (;;) {
        unsigned long len = mysql_net_read_packet(db);
        if (len == packet_error || len > UINT32_MAX || len < 20 || db->net.read_pos[0])
            fail("replication interrupted");
        event(&stream, (Slice){db->net.read_pos + 1, len - 1}, NULL);
    }
}
