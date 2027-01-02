package main

import (
	"crypto/tls"
	"crypto/x509"
	"database/sql"
	_ "github.com/alexbrainman/odbc"
	_ "github.com/lib/pq"
	oracle "github.com/sijms/go-ora/v2"
	_ "modernc.org/sqlite"
	"net"
	"net/url"
	"path/filepath"
	"strconv"
	"strings"
)

func sourceQuote(driver, name string) string {
	name = identifier(name)
	switch driver {
	case "mysql", "mysql-odbc", "mariadb":
		return quoted(name)
	case "sqlserver":
		return "[" + name + "]"
	default:
		return "\"" + name + "\""
	}
}
func sourceBind(driver, q string) string {
	prefix := map[string]string{"postgresql": "$", "oracle": ":"}[driver]
	if prefix == "" {
		return q
	}
	parts := strings.Split(q, "?")
	for i := 1; i < len(parts); i++ {
		parts[i] = prefix + strconv.Itoa(i) + parts[i]
	}
	return strings.Join(parts, "")
}
func (s *Server) source(cfg M) (*sql.DB, error) {
	if yes(cfg["internal"]) {
		options := M{"database": cfg["database"], "mysqlVersion": cfg["mysqlVersion"]}
		if socket := str(cfg["mysqlSocket"]); socket != "" {
			options["mysqlSocket"] = socket
		} else {
			options["host"], options["port"] = cfg["host"], cfg["port"]
			options["mysqlCa"], options["mysqlDsn"] = cfg["ca"], cfg["dsn"]
		}
		return s.connect(options,cfg)
	}
	driver := str(cfg["driver"])
	dsn := ""
	switch driver {
	case "mysql", "mariadb":
		client := mysqlClient(cfg, cfg)
		client.Params = map[string]string{"time_zone": "'+00:00'"}
		if ca := str(cfg["ca"]); ca != "" {
			client.TLS.RootCAs = caPool(ca)
		}
		return mysqlPool(client)
	case "mysql-odbc", "sqlserver":
		dsn = "DSN=" + str(cfg["dsn"])
		if driver == "sqlserver" && str(cfg["user"]) != "" {
			dsn += ";UID={" + strings.ReplaceAll(str(cfg["user"]), "}", "}}") + "};PWD={" + strings.ReplaceAll(str(cfg["password"]), "}", "}}") + "}"
		}
		driver = "odbc"
	case "sqlite":
		dsn = (&url.URL{Scheme: "file", Path: str(cfg["database"]), RawQuery: "mode=rw&_pragma=foreign_keys(1)&_pragma=trusted_schema(0)&_pragma=busy_timeout(8000)"}).String()
	case "postgresql":
		driver = "postgres"
		opts := url.Values{"sslmode": {"verify-full"}, "connect_timeout": {"8"}, "options": {"-c timezone=UTC -c statement_timeout=60000"}}
		if ca := str(cfg["ca"]); ca != "" {
			name := "pg-" + digest(ca) + ".pem"
			if !s.exists(name) {
				if e := s.save(name, ca); e != nil {
					return nil, e
				}
			}
			opts.Set("sslrootcert", filepath.Join(s.Home, name))
		}
		dsn = (&url.URL{Scheme: driver, Host: net.JoinHostPort(str(cfg["host"]), str(cfg["port"])), Path: "/" + str(cfg["database"]), User: url.UserPassword(str(cfg["user"]), str(cfg["password"])), RawQuery: opts.Encode()}).String()
	case "oracle":
		opts := map[string]string{"SSL": "TRUE", "SSL VERIFY": "TRUE", "CONNECT TIMEOUT": "8"}
		dsn = oracle.BuildUrl(str(cfg["host"]), num(cfg["port"]), str(cfg["database"]), str(cfg["user"]), str(cfg["password"]), opts)
		connector := oracle.NewConnector(dsn).(*oracle.OracleConnector)
		tc := &tls.Config{ServerName: str(cfg["host"]), MinVersion: tls.VersionTLS12}
		if ca := str(cfg["ca"]); ca != "" {
			tc.RootCAs = caPool(ca)
		}
		connector.WithTLSConfig(tc)
		return sourcePool(sql.OpenDB(connector))
	default:
		return nil, fault(422, "source-driver")
	}
	db, e := sql.Open(driver, dsn)
	if e != nil {
		return nil, e
	}
	return sourcePool(db)
}
func sourcePool(db *sql.DB) (*sql.DB, error) {
	db.SetMaxOpenConns(4)
	if e := db.Ping(); e != nil {
		db.Close()
		return nil, e
	}
	return db, nil
}
func caPool(cert string) *x509.CertPool {
	pool := x509.NewCertPool()
	pool.AppendCertsFromPEM([]byte(cert))
	return pool
}
func sourceFailure(err error, cfg M, code string) error {
	if yes(cfg["internal"]) {
		code = "database-unavailable"
	}
	return setupFailure(err, code)
}
func (s *Server) sourceCatalog(cfg M, install bool) (M, error) {
	db, e := s.source(cfg)
	if e != nil {
		return nil, sourceFailure(e, cfg, "source-connect")
	}
	defer db.Close()
	driver := str(cfg["driver"])
	var tables []M
	kind, suffix := "TEXT", ""
	switch driver {
	case "mysql", "mariadb", "mysql-odbc":
		tables, e = mysqlSourceTables(db,yes(cfg["internal"]))
		kind, suffix = "LONGTEXT", " ENGINE=InnoDB"
		if e == nil && driver == "mysql-odbc" {
			driver = "mysql"
			info, err := one(db, "SELECT VERSION() AS v")
			if err != nil {
				return nil, sourceFailure(err, cfg, "source-query")
			}
			if strings.HasPrefix(str(info["v"]), "4.0.") {
				suffix = " TYPE=InnoDB"
			}
		}
	case "sqlite":
		tables, e = sqliteTables(db)
	default:
		tables, e = relationalTables(db, driver)
		if driver == "oracle" {
			kind = "CLOB"
		}
		if driver == "sqlserver" {
			kind = "varchar(max)"
		}
	}
	if e != nil {
		return nil, sourceFailure(e, cfg, "source-query")
	}
	result := metadata(tables, driver)
	if yes(cfg["writes"]) && !yes(cfg["internal"]) && !s.exists("source-installed") && !s.exists("config") {
		ddl := "CREATE TABLE ixl_receipts (request_id VARCHAR(96) PRIMARY KEY, payload " + kind + " NOT NULL)" + suffix
		if install {
			e = setupFailure(exec(db, ddl), "source-receipt")
		} else {
			result["ddl"] = ddl
		}
	}
	return result, e
}
