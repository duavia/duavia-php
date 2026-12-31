#include "cdc.h"
#include <json-c/json.h>
#include <signal.h>
#include <sys/mman.h>
#include <unistd.h>

_Noreturn void fail(const char *error) {
    fprintf(stderr, "duavia-cdc-c: %s\n", error);
    exit(EXIT_FAILURE);
}

static struct json_object *configuration(void) {
    size_t size = 1024 * 1024;
    char *line = malloc(size);
    if (!line || !fgets(line, (int)size, stdin) || !strchr(line, '\n'))
        fail("configuration missing or too large");
    struct json_tokener *parser = json_tokener_new_ex(4);
    if (!parser) fail("allocation failed");
    json_tokener_set_flags(parser, JSON_TOKENER_STRICT | JSON_TOKENER_VALIDATE_UTF8);
    struct json_object *cfg = json_tokener_parse_ex(parser, line, (int)strlen(line));
    if (json_tokener_get_error(parser) != json_tokener_success ||
        !json_object_is_type(cfg, json_type_object))
        fail("invalid configuration");
    json_tokener_free(parser);
    free(line);
    return cfg;
}

static const char *setting(struct json_object *cfg, const char *key) {
    struct json_object *obj = json_object_object_get(cfg, key);
    if (!json_object_is_type(obj, json_type_string)) fail("missing string setting");
    const char *value = json_object_get_string(obj);
    if (strlen(value) != (size_t)json_object_get_string_len(obj) ||
        (!*value && strcmp(key, "ca"))) fail("invalid string setting");
    return value;
}

static unsigned integer(struct json_object *cfg, const char *key, unsigned min, unsigned max) {
    struct json_object *obj = json_object_object_get(cfg, key);
    if (!json_object_is_type(obj, json_type_int)) fail("missing integer setting");
    int64_t n = json_object_get_int64(obj);
    if (n < min || n > max) fail("invalid integer setting");
    return (unsigned)n;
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

static MYSQL *connect_source(struct json_object *cfg) {
    MYSQL *db = mysql_init(NULL);
    if (!db) fail("client initialization failed");
    unsigned protocol = MYSQL_PROTOCOL_TCP, timeout = 5, read_timeout = 20;
    unsigned long packet = 1024UL * 1024 * 1024;
    my_bool yes = 1, no = 0;
    option(db, MYSQL_OPT_PROTOCOL, &protocol);
    option(db, MYSQL_OPT_CONNECT_TIMEOUT, &timeout);
    option(db, MYSQL_OPT_WRITE_TIMEOUT, &timeout);
    option(db, MYSQL_OPT_READ_TIMEOUT, &read_timeout);
    option(db, MYSQL_OPT_MAX_ALLOWED_PACKET, &packet);
    option(db, MYSQL_OPT_RECONNECT, &no);
    option(db, MYSQL_SET_CHARSET_NAME, "utf8mb4");
    option(db, MYSQL_OPT_SSL_ENFORCE, &yes);
    option(db, MYSQL_OPT_SSL_VERIFY_SERVER_CERT, &yes);
    int fd = ca_bundle(db, setting(cfg, "ca"));
    if (!mysql_real_connect(db, setting(cfg, "host"), setting(cfg, "user"),
                            setting(cfg, "password"), NULL, integer(cfg, "port", 1, 65535),
                            NULL, CLIENT_SSL))
        fail("TLS connection failed");
    if (fd >= 0) close(fd);
    const char *cipher = mysql_get_ssl_cipher(db);
    if (!cipher || !*cipher) fail("TLS required");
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
    struct json_object *cfg = configuration();
    MYSQL *db = connect_source(cfg);
    Stream stream = {0};
    subscribe(db, cfg, &stream);
    json_object_put(cfg);
    for (;;) {
        unsigned long len = mysql_net_read_packet(db);
        if (len == packet_error || len > UINT32_MAX || len < 20 || db->net.read_pos[0])
            fail("replication interrupted");
        event(&stream, (Slice){db->net.read_pos + 1, len - 1}, NULL);
    }
}
