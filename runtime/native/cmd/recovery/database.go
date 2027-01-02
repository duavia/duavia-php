package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"time"

	"github.com/go-sql-driver/mysql"
	"github.com/duavia/duavia-core/runtime/native/mysqlcompat"
)

type rotation struct {
	old, next vault
	conn      *sql.Conn
	lock      string
	cfg       settings
	connectionID int64
}

type settings struct {
	Host, Database, MySQLCa string
	MySQLDsn, MySQLSocket string
	MySQLVersion int
	LegacyMysql bool
	Port                    json.Number
	Runtime                 struct{ User, Password string }
}

func (cfg settings) validSocket() bool {
	return cfg.Host == "" && cfg.Port == "" && cfg.MySQLCa == "" && cfg.MySQLDsn == "" &&
		mysqlcompat.ValidSocket(cfg.MySQLSocket)
}

func (cfg settings) connect() *sql.DB {
	c := mysql.NewConfig()
	if cfg.MySQLSocket != "" {
		need(cfg.validSocket())
		c.Net, c.Addr = "unix", cfg.MySQLSocket
	} else {
		c.Net = "tcp"
		c.Addr = net.JoinHostPort(cfg.Host, cfg.Port.String())
		c.TLS = &tls.Config{ServerName: cfg.Host, MinVersion: tls.VersionTLS12}
		if cfg.MySQLCa != "" {
			c.TLS.RootCAs = x509.NewCertPool()
			need(c.TLS.RootCAs.AppendCertsFromPEM([]byte(cfg.MySQLCa)))
		}
	}
	c.User = cfg.Runtime.User
	c.Passwd = cfg.Runtime.Password
	c.DBName = cfg.Database
	c.Timeout = 8 * time.Second
	c.ReadTimeout = 90 * time.Second
	c.WriteTimeout = 30 * time.Second
	if cfg.MySQLVersion==0 {cfg.MySQLVersion=80400}
	c.Apply(mysql.Charset(mysqlcompat.Charset(cfg.MySQLVersion), ""))
	db,err:=mysqlcompat.Open(c,cfg.MySQLDsn,cfg.MySQLVersion)
	check(err)
	return db
}

func (r *rotation) own(tx *sql.Tx) {
	regular(filepath.Join(state, "paused"))
	if r.cfg.LegacyMysql && r.cfg.MySQLVersion<40100 {
		var current int64
		check(tx.QueryRow("SELECT CONNECTION_ID()").Scan(&current))
		need(r.connectionID==current)
		return
	}
	var owned int
	check(tx.QueryRow("SELECT IS_USED_LOCK(?)=CONNECTION_ID()", r.lock).Scan(&owned))
	need(owned == 1)
}

func (r *rotation) transaction(fn func(*sql.Tx)) {
	tx, err := r.conn.BeginTx(context.Background(), nil)
	check(err)
	defer tx.Rollback()
	r.own(tx)
	fn(tx)
	r.own(tx)
	check(tx.Commit())
}

func (r *rotation) acquire() {
	var source struct{ UUID, Database string }
	check(json.Unmarshal(r.load("install-source"), &source))
	var held int
	var uuid, database string
	if r.cfg.LegacyMysql {
		check(r.conn.QueryRowContext(context.Background(),"SELECT GET_LOCK(?,0),CONNECTION_ID(),DATABASE()",r.lock).Scan(&held,&r.connectionID,&database))
		uuid = identifier([]byte(mysqlcompat.Origin(r.cfg.Host, r.cfg.Port.String(), r.cfg.MySQLSocket, r.cfg.Database)))
	} else {
		check(r.conn.QueryRowContext(context.Background(), "SELECT GET_LOCK(?,0),@@server_uuid,DATABASE()", r.lock).Scan(&held, &uuid, &database))
	}
	need(held == 1 && uuid == source.UUID && database == source.Database)
}

func (r *rotation) confirm() {
	fmt.Println(r.next.id)
	ack := make([]byte, 1)
	_, err := io.ReadFull(os.Stdin, ack)
	check(err)
	need(ack[0] == '1')
	r.transaction(func(tx *sql.Tx) {
		var exists int
		err := tx.QueryRow("SELECT 1 FROM ixl_audit WHERE scope_id='default' AND operation='rotate-key' AND correlation_id=? LIMIT 1", r.next.id).Scan(&exists)
		if err == sql.ErrNoRows {
			_, err = tx.Exec(`INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id)
    VALUES('default','cli','rotate-key','master','ok',?)`, r.next.id)
		}
		check(err)
	})
}

func rotateDatabase() {
	regular(filepath.Join(state, "paused"))
	next := make([]byte, 32)
	_, err := io.ReadFull(os.Stdin, next)
	check(err)
	r := rotation{old: keyring(read(master)), next: keyring(next)}
	var cfg settings
	check(json.Unmarshal(r.load("config"), &cfg))
	r.cfg=cfg
	db := cfg.connect()
	defer db.Close()
	conn, err := db.Conn(context.Background())
	check(err)
	defer conn.Close()
	r.conn = conn
	r.lock = "duavia." + cfg.Database
	r.acquire()
	defer conn.ExecContext(context.Background(), "SELECT RELEASE_LOCK(?)", r.lock)
	r.files(false)
	r.credentials(false)
	r.transaction(func(tx *sql.Tx) {
		_, err := tx.Exec("DELETE FROM ixl_sessions")
		check(err)
	})
	r.credentials(true)
	r.transaction(func(tx *sql.Tx) { r.files(true) })
	r.confirm()
}
