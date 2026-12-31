package main

import (
	"bufio"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/go-mysql-org/go-mysql/mysql"
	"github.com/go-mysql-org/go-mysql/replication"
)

type config struct {
	Host     string `json:"host"`
	Port     uint16 `json:"port"`
	User     string `json:"user"`
	Password string `json:"password"`
	Database string `json:"database"`
	ServerID uint32 `json:"serverId"`
	File     string `json:"file"`
	Pos      uint32 `json:"pos"`
	CA       string `json:"ca"`
}

func readConfig() (config, error) {
	var c config
	input := bufio.NewScanner(os.Stdin)
	input.Buffer(make([]byte, 4096), 1<<20)
	if !input.Scan() || json.Unmarshal(input.Bytes(), &c) != nil ||
		c.Host == "" || c.Port == 0 || c.User == "" || c.Database == "" ||
		c.ServerID == 0 || c.Pos < 4 || !validFilename(c.File) {
		return config{}, errors.New("invalid connector configuration")
	}
	return c, nil
}

func subscribe() error {
	c, err := readConfig()
	if err != nil {
		return err
	}
	security := &tls.Config{ServerName: c.Host, MinVersion: tls.VersionTLS12}
	if c.CA != "" {
		security.RootCAs = x509.NewCertPool()
		if !security.RootCAs.AppendCertsFromPEM([]byte(c.CA)) {
			return errors.New("invalid certificate authority")
		}
	}
	dialer := net.Dialer{Timeout: 5 * time.Second}
	output := newOutput(c, os.Stdout)
	syncer := replication.NewBinlogSyncer(replication.BinlogSyncerConfig{
		Flavor:              "mysql",
		ServerID:            c.ServerID,
		Host:                c.Host,
		Port:                c.Port,
		User:                c.User,
		Password:            c.Password,
		Charset:             "utf8mb4",
		TLSConfig:           security,
		Dialer:              dialer.DialContext,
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
			fmt.Fprintln(os.Stderr, "duavia-cdc-go: replication failure")
			os.Exit(1)
		}
	}()
	if err := subscribe(); err != nil {
		fmt.Fprintln(os.Stderr, "duavia-cdc-go:", err)
		os.Exit(1)
	}
}
