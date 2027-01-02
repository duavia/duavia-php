package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/go-mysql-org/go-mysql/mysql"
	"github.com/go-mysql-org/go-mysql/replication"
)

type config struct {
	deliveryRequest
	dispatchRequest
	Mode     string `json:"mode"`
	Host     string `json:"host"`
	MySQLSocket *string `json:"mysqlSocket"`
	Port     uint16 `json:"port"`
	User     string `json:"user"`
	Password string `json:"password"`
	Database string `json:"database"`
	ServerID uint32 `json:"serverId"`
	File     string `json:"file"`
	Pos      uint32 `json:"pos"`
	CA       string `json:"ca"`
}

func run() error {
	wire := newProtocol(os.Stdin, os.Stdout)
	var c config
	if err := wire.receive(&c); err != nil {
		return err
	}
	switch c.Mode {
	case "capture":
		if c.MySQLSocket != nil {
			socket := *c.MySQLSocket
			if c.Host != "" || c.Port != 0 || c.CA != "" || !filepath.IsAbs(socket) ||
				len(socket) > 107 || strings.ContainsAny(socket, "\x00\r\n;") {
				return errors.New("mysql-socket")
			}
			info, err := os.Stat(socket)
			if err != nil || info.Mode()&os.ModeSocket == 0 {
				return errors.New("mysql-socket")
			}
		} else if c.Host == "" || c.Port == 0 {
			return errors.New("invalid connector configuration")
		}
		if c.User == "" || c.Database == "" ||
			c.ServerID == 0 || c.Pos < 4 || !validFilename(c.File) {
			return errors.New("invalid connector configuration")
		}
		return subscribe(c, wire)
	case "delivery":
		return deliver(wire, c.deliveryRequest)
	case "dispatch":
		return dispatch(wire, c.dispatchRequest)
	case "inbox":
		return processInbox(wire)
	default:
		return errors.New("invalid connector mode")
	}
}

func subscribe(c config, wire *protocol) error {
	dialer := net.Dialer{Timeout: 5 * time.Second}
	dial := dialer.DialContext
	host := c.Host
	var security *tls.Config
	if c.MySQLSocket != nil {
		host = *c.MySQLSocket
		dial = func(ctx context.Context, _, _ string) (net.Conn, error) {
			return dialer.DialContext(ctx, "unix", host)
		}
	} else {
		security = &tls.Config{ServerName: c.Host, MinVersion: tls.VersionTLS12}
		if c.CA != "" {
			security.RootCAs = x509.NewCertPool()
			if !security.RootCAs.AppendCertsFromPEM([]byte(c.CA)) {
				return errors.New("invalid certificate authority")
			}
		}
	}
	output := newOutput(c, wire)
	syncer := replication.NewBinlogSyncer(replication.BinlogSyncerConfig{
		Flavor:              "mysql",
		ServerID:            c.ServerID,
		Host:                host,
		Port:                c.Port,
		User:                c.User,
		Password:            c.Password,
		Charset:             "utf8mb4",
		TLSConfig:           security,
		Dialer:              dial,
		HeartbeatPeriod:     2 * time.Second,
		ReadTimeout:         20 * time.Second,
		VerifyChecksum:      true,
		DisableRetrySync:    true,
		DiscardGTIDSet:      true,
		EventCacheCount:     32,
		RowsEventDecodeFunc: output.decodeRows,
		Logger:              slog.Default(),
	})
	defer syncer.Close()
	stream, err := syncer.StartSync(mysql.Position{Name: c.File, Pos: c.Pos})
	if err != nil {
		return errors.New("cannot start replication at saved position")
	}
	for {
		ev, err := stream.GetEvent(context.Background())
		if err != nil {
			return errors.New("replication stream interrupted")
		}
		if err := output.handle(ev); err != nil {
			return err
		}
	}
}

func main() {
	slog.SetDefault(slog.New(slog.DiscardHandler))
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-stop
		os.Exit(0)
	}()
	defer func() {
		if recover() != nil {
			fmt.Fprintln(os.Stderr, "duavia-cdc-go: connector failure")
			os.Exit(1)
		}
	}()
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "duavia-cdc-go:", err)
		os.Exit(1)
	}
}
