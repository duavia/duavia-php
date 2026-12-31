package main

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/md5"
	"crypto/tls"
	"crypto/x509"
	"database/sql"
	"encoding/base64"
	"fmt"
	"github.com/go-sql-driver/mysql"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

type Server struct {
	SQL, DML                                     *sql.DB
	Config                                       M
	Home, Root, Master, KeyID, Connector, Binary string
	ctx                                          context.Context
	cipher                                       cipher.AEAD
	state                                        M
	mu, editor, setupLock                        sync.Mutex
}

func digest(raw string) string { return fmt.Sprintf("%x", md5.Sum([]byte(raw))) }
func (s *Server) initCipher() error {
	key, err := os.ReadFile(s.Master)
	if err != nil || len(key) != 32 {
		return fault(503, "invalid-master")
	}
	s.KeyID = digest(string(key))
	block, err := aes.NewCipher(key)
	if err != nil {
		return err
	}
	s.cipher, err = cipher.NewGCM(block)
	return err
}
func (s *Server) seal(value string) string {
	nonce := randomBytes(12)
	return s.KeyID + "." + base64.URLEncoding.EncodeToString(s.cipher.Seal(nonce, nonce, []byte(value), []byte("duavia."+s.KeyID)))
}
func (s *Server) open(value string) (string, error) {
	kid, body, ok := strings.Cut(value, ".")
	aad := "duavia"
	invalid := fault(400, "invalid-seal")
	if ok {
		if kid != s.KeyID {
			return "", invalid
		}
		aad += "." + kid
	} else {
		body = kid
	}
	raw, err := base64.URLEncoding.DecodeString(body)
	if err != nil || len(raw) < 28 {
		return "", invalid
	}
	plain, err := s.cipher.Open(nil, raw[:12], raw[12:], []byte(aad))
	if err != nil {
		return "", invalid
	}
	return string(plain), nil
}
func (s *Server) read(name string) string {
	b, _ := os.ReadFile(filepath.Join(s.Home, name))
	return strings.TrimSpace(string(b))
}
func (s *Server) exists(name string) bool {
	f, e := os.Stat(filepath.Join(s.Home, name))
	return e == nil && f.Mode().IsRegular()
}
func (s *Server) remove(name string) error {
	e := os.Remove(filepath.Join(s.Home, name))
	if os.IsNotExist(e) {
		return nil
	}
	return e
}
func (s *Server) save(name, value string) error {
	f, e := os.CreateTemp(s.Home, ".write-")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	defer f.Close()
	if _, e = f.WriteString(value); e != nil {
		return e
	}
	if e = f.Sync(); e != nil {
		return e
	}
	if e = f.Close(); e != nil {
		return e
	}
	return os.Rename(f.Name(), filepath.Join(s.Home, name))
}
func mysqlClient(config, login M) *mysql.Config {
	cfg := mysql.NewConfig()
	cfg.Apply(mysql.Charset("utf8mb4", ""))
	cfg.Net = "tcp"
	cfg.Addr = net.JoinHostPort(str(config["host"]), str(config["port"]))
	cfg.User = str(login["user"])
	cfg.Passwd = str(login["password"])
	cfg.DBName = str(config["database"])
	cfg.Timeout = 6 * time.Second
	cfg.ReadTimeout = 270 * time.Second
	cfg.WriteTimeout = 30 * time.Second
	cfg.TLS = &tls.Config{ServerName: str(config["host"]), MinVersion: tls.VersionTLS12}
	if ca := str(config["mysqlCa"]); ca != "" {
		cfg.TLS.RootCAs = x509.NewCertPool()
		cfg.TLS.RootCAs.AppendCertsFromPEM([]byte(ca))
	}
	return cfg
}
func mysqlPool(cfg *mysql.Config) (*sql.DB, error) {
	client, e := mysql.NewConnector(cfg)
	if e != nil {
		return nil, e
	}
	db := sql.OpenDB(client)
	db.SetMaxOpenConns(48)
	db.SetConnMaxIdleTime(2 * time.Minute)
	if e = db.Ping(); e != nil {
		db.Close()
		return nil, e
	}
	return db, nil
}
func (s *Server) connect(config, login M) (*sql.DB, error) {
	cfg := mysqlClient(config, login)
	cfg.Params = map[string]string{"time_zone": "'+00:00'", "transaction_isolation": "'REPEATABLE-READ'"}
	return mysqlPool(cfg)
}

var independent atomic.Bool

func apiExternalSource() bool { return independent.Load() }
func (s *Server) configure(config M) error {
	sqlDB, e := s.connect(config, obj(config["runtime"]))
	if e != nil {
		return e
	}
	dml, e := s.connect(config, obj(config["dml"]))
	if e != nil {
		sqlDB.Close()
		return e
	}
	if !s.exists("config") {
		if e = s.save("config", s.seal(jsonText(config))); e != nil {
			sqlDB.Close()
			dml.Close()
			return e
		}
	}
	s.SQL, s.DML, s.Config = sqlDB, dml, config
	independent.Store(config["source"] != nil)
	go s.leader()
	go s.workers(s.ctx)
	go s.adminReconciliation(s.ctx)
	return nil
}
