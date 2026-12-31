package main

import (
	"context"
	"fmt"
	"log"
	"net/netip"
	"os"
	procExec "os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
)

func env(key, defaultValue string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return defaultValue
}
func main() {
	syscall.Umask(0077)
	if os.Geteuid() == 0 {
		log.Fatal("unprivileged-user-required")
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	s := &Server{ctx: ctx, Root: env("DUAVIA_ROOT", "/app/duavia"), Home: env("DUAVIA_HOME", "/var/lib/duavia"), Master: env("DUAVIA_MASTER", "/run/secrets/master")}
	if e := s.start(); e != nil {
		log.Fatal(e)
	}
}
func (s *Server) start() error {
	apiRoot = s.Root
	path := os.Getenv("PATH") + ":/usr/sbin:/usr/local/sbin"
	os.Setenv("PATH", path)
	for _, p := range []string{s.Root, s.Home, s.Master} {
		if !regexp.MustCompile(`^/[A-Za-z0-9_./-]+$`).MatchString(p) {
			return fault(422, "invalid-path")
		}
	}
	s.Connector = s.read("connector")
	if s.Connector != "go" {
		return fault(422, "invalid-connector")
	}
	var e error
	s.Binary, e = procExec.LookPath("duavia-cdc-" + s.Connector)
	if e != nil {
		return e
	}
	if e = s.initCipher(); e != nil {
		return e
	}
	s.state = M{"connector": s.Connector, "exclusive": false, "mysql": false, "cdc": "stopped", "cdc_lag_ms": 0}
	if e = s.save("mysql-verify.cnf", "[client]\nprotocol=TCP\nssl-mode=VERIFY_IDENTITY\n"); e != nil {
		return e
	}
	web, e := s.web()
	if e != nil {
		return e
	}
	listener, e := s.listen()
	if e != nil {
		return e
	}
	defer listener.Close()
	if s.exists("config") {
		raw, e := s.open(s.read("config"))
		if e != nil {
			return e
		}
		cfg := obj(decode(raw))
		if cfg == nil {
			return fault(422, "invalid-config")
		}
		if ca := str(cfg["mysqlCa"]); ca != "" {
			if e = s.save("mysql-ca.pem", ca); e != nil {
				return e
			}
		}
		if e = s.configure(cfg); e != nil {
			return e
		}
	} else if e = s.save("health", jsonText(s.health())); e != nil {
		return e
	}
	done := make(chan error, 3)
	go func() { done <- s.serve(listener) }()
	for _, args := range [][]string{web, {"nginx", "-e", "stderr", "-p", s.Home + "/", "-c", filepath.Join(s.Home, "nginx.conf")}} {
		proc := procExec.Command(args[0], args[1:]...)
		proc.Dir = s.Home
		proc.Stderr = os.Stderr
		proc.Stdout = os.Stdout
		if e = proc.Start(); e != nil {
			return e
		}
		stopped := make(chan struct{})
		go func() { done <- proc.Wait(); close(stopped) }()
		defer func() {
			proc.Process.Signal(syscall.SIGTERM)
			select {
			case <-stopped:
			case <-time.After(10 * time.Second):
				proc.Process.Kill()
			}
		}()
	}
	select {
	case <-s.ctx.Done():
		return nil
	case e = <-done:
		return fmt.Errorf("service stopped: %v", e)
	}
}
func (s *Server) web() ([]string, error) {
	dir := filepath.Join(s.Root, "web")
	ip, e := netip.ParseAddr(env("DUAVIA_BIND", "127.0.0.1"))
	if e != nil || ip.Zone() != "" {
		return nil, fault(422, "invalid-bind")
	}
	bind := ip.String()
	if ip.Is6() {
		bind = "[" + bind + "]"
	}
	proxies := ""
	for _, raw := range strings.Fields(os.Getenv("DUAVIA_TRUSTED_PROXIES")) {
		prefix, e := netip.ParsePrefix(raw)
		if e != nil {
			addr, e := netip.ParseAddr(raw)
			if e != nil || addr.Zone() != "" {
				return nil, fault(422, "invalid-proxy")
			}
			prefix = netip.PrefixFrom(addr, addr.BitLen())
		}
		if prefix.Bits() <= 0 || prefix != prefix.Masked() {
			return nil, fault(422, "invalid-proxy")
		}
		proxies += "set_real_ip_from " + prefix.String() + ";\n"
	}
	if proxies != "" {
		proxies += "real_ip_header X-Forwarded-For;\nreal_ip_recursive on;"
	}
	templates := []string{"nginx.conf"}
	var cmd []string
	jar := filepath.Join(dir, "duavia.jar")
	js := filepath.Join(dir, "server.mjs")
	if _, err := os.Stat(filepath.Join(dir, "pool.conf")); err == nil {
		templates = append(templates, "pool.conf")
		php := env("DUAVIA_FPM", "")
		for _, p := range filepath.SplitList(os.Getenv("PATH")) {
			if php != "" {
				break
			}
			matches, _ := filepath.Glob(filepath.Join(p, "php*fpm*"))
			for _, file := range matches {
				if regexp.MustCompile(`^php[0-9.]*-fpm[0-9.]*$`).MatchString(filepath.Base(file)) {
					php = file
					break
				}
			}
		}
		if php == "" {
			return nil, fault(503, "php-fpm")
		}
		cmd = []string{php, "-F", "-y", filepath.Join(s.Home, "pool.conf")}
	} else if _, err := os.Stat(jar); err == nil {
		cmd = []string{"java", "-Dduavia.root=" + filepath.Dir(dir), "-jar", jar}
	} else if _, err := os.Stat(js); err == nil {
		cmd = []string{"node", js}
	} else {
		return nil, fault(503, "web-runtime")
	}
	format := strings.NewReplacer("@home", s.Home, "@master", s.Master, "@web", dir, "@static", filepath.Join(s.Root, "static"), "@bind", bind, "@proxies", proxies)
	for _, name := range templates {
		raw, e := os.ReadFile(filepath.Join(dir, name))
		if e != nil {
			return nil, e
		}
		if e = s.save(name, format.Replace(string(raw))); e != nil {
			return nil, e
		}
	}
	return cmd, nil
}
