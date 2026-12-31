#include "cdc.h"
#include <ctype.h>
#include <strings.h>

static bool matches(Slice word, const char *name) {
    return word.left == strlen(name) && !strncasecmp((const char *)word.p, name, word.left);
}

static bool identifier(uint8_t c) {
    return isalnum(c) || c == '_' || c == '$' || c >= 128;
}

static Slice next(Slice *sql) {
    while (sql->left) {
        uint8_t c = sql->p[0];
        if (isspace(c)) {
            take(sql, 1);
            continue;
        }
        if (c == '#' || (c == '-' && sql->left > 2 && sql->p[1] == '-' && isspace(sql->p[2]))) {
            while (sql->left && number(sql, 1) != '\n') {}
            continue;
        }
        if (c == '/' && sql->left >= 2 && sql->p[1] == '*') {
            take(sql, 2);
            while (sql->left >= 2 && (sql->p[0] != '*' || sql->p[1] != '/')) take(sql, 1);
            take(sql, 2);
            continue;
        }
        const uint8_t *start = take(sql, 1);
        if (c == 0x60 || c == '"' || c == '\'') {
            while (sql->left) {
                unsigned ch = number(sql, 1);
                if (ch == c) {
                    if (!sql->left || sql->p[0] != c) break;
                    take(sql, 1);
                } else if (ch == '\\' && c != 0x60 && sql->left) take(sql, 1);
            }
            if (c == '\'' || sql->p - start < 2) return (Slice){start, 1};
            return (Slice){start + 1, (size_t)(sql->p - start - 2)};
        }
        if (identifier(c))
            while (sql->left && identifier(sql->p[0])) take(sql, 1);
        return (Slice){start, (size_t)(sql->p - start)};
    }
    return (Slice){sql->p, 0};
}

static bool concerns_outbox(Slice sql, Slice db, const char *database) {
    Slice previous = {0}, qualifier = {0};
    while (sql.left) {
        Slice word = next(&sql);
        if (matches(word, "ixl_outbox")) {
            Slice source = matches(previous, ".") ? qualifier : db;
            if (source.left == strlen(database) && !memcmp(source.p, database, source.left))
                return true;
        }
        qualifier = previous;
        previous = word;
    }
    return false;
}

void query(Stream *stream, Slice data, Point point) {
    take(&data, 8);
    unsigned length = number(&data, 1);
    take(&data, 2);
    unsigned status_size = number(&data, 2);
    take(&data, status_size);
    Slice db = block(&data, length);
    if (number(&data, 1)) fail("malformed query");
    Slice sql = data;
    Slice verb = next(&sql);
    if (matches(verb, "COMMIT")) {
        commit(stream, point, (Slice){0});
    } else if (matches(verb, "ROLLBACK")) {
        Slice word = next(&sql);
        if (matches(word, "WORK")) word = next(&sql);
        if (!matches(word, "TO")) rollback(stream);
    } else if (matches(verb, "ALTER") || matches(verb, "CREATE") || matches(verb, "DROP") ||
               matches(verb, "RENAME") || matches(verb, "TRUNCATE")) {
        if (concerns_outbox(sql, db, stream->database))
            commit(stream, point, data);
    }
}
