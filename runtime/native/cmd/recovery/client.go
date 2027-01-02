package main

import (
	"bufio"
	"crypto/hmac"
	"crypto/md5"
	"encoding/csv"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

type target struct {
	Host        string `json:"host,omitempty"`
	MySQLSocket string `json:"mysqlSocket,omitempty"`
	Database    string `json:"database"`
	Port        int    `json:"port,omitempty"`
}

type client struct {
	target
	dir, mount string
	legacy *settings
}

func newClient(cfg settings) client {
	in := bufio.NewScanner(os.Stdin)
	next := func() string { need(in.Scan()); return in.Text() }
	host, database, port := next(), next(), next()
	user, password, ca := next(), next(), next()
	valid := regexp.MustCompile("^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
	need(valid.MatchString(database) && user != "" && !strings.ContainsRune(user+password, 0))
	dest := target{Database: database, MySQLSocket: cfg.MySQLSocket}
	if dest.MySQLSocket != "" {
		need(host == dest.MySQLSocket && database == cfg.Database && port == "" && ca == "")
		need(cfg.validSocket())
	} else {
		value, err := strconv.Atoi(port)
		check(err)
		need(valid.MatchString(host) && value > 0 && value <= 65535)
		dest.Host, dest.Port = host, value
		cfg.Host, cfg.Port = host, json.Number(strconv.Itoa(value))
	}
	var certificate []byte
	if dest.MySQLSocket == "" && !(cfg.LegacyMysql && (cfg.MySQLDsn != "" || ca == "")) {
		if strings.HasPrefix(ca, "~/") {
			ca = filepath.Join(os.Getenv("HOME"), ca[2:])
		}
		path, err := filepath.EvalSymlinks(ca)
		check(err)
		certificate = read(path)
	}
	if cfg.LegacyMysql {
		need(cfg.Database == database)
		cfg.Runtime.User, cfg.Runtime.Password = user, password
		if certificate != nil {
			cfg.MySQLCa = string(certificate)
		}
		return client{target: dest, legacy: &cfg}
	}
	dir, err := os.MkdirTemp(base, ".mysql-")
	check(err)
	ready := false
	defer func() {
		if !ready {
			os.RemoveAll(dir)
		}
	}()
	mount := dir
	if docker {
		mount = "/run/client"
	}
	options := map[string]string{"user": user, "password": password}
	if dest.MySQLSocket != "" {
		options["protocol"], options["socket"], options["ssl-mode"] = "SOCKET", dest.MySQLSocket, "DISABLED"
		if docker {
			options["socket"] = containerSocket
		}
	} else {
		store(filepath.Join(dir, "ca.pem"), certificate, 0600, false)
		options["host"], options["port"] = dest.Host, strconv.Itoa(dest.Port)
		options["protocol"], options["ssl-mode"], options["ssl-ca"] = "TCP", "VERIFY_IDENTITY", filepath.Join(mount, "ca.pem")
	}
	escape := strings.NewReplacer("\\", "\\\\", "\"", "\\\"", "\n", "\\n", "\r", "\\r", "\t", "\\t")
	config := "[client]\n"
	for name, value := range options {
		config += name + "=\"" + escape.Replace(value) + "\"\n"
	}
	store(filepath.Join(dir, "client.cnf"), []byte(config), 0600, false)
	ready = true
	return client{target: dest, dir: dir, mount: mount}
}

const containerSocket = "/run/duavia-mysql.sock"

func (c client) command(program string, options ...string) *exec.Cmd {
	args := []string{"--defaults-file=" + filepath.Join(c.mount, "client.cnf")}
	if docker {
		network := os.Getenv("DUAVIA_NETWORK")
		if network == "" {
			network = "duavia_private"
		}
		path := filepath.Join(base, ".env")
		if present(path) {
			for _, line := range strings.Split(string(read(path)), "\n") {
				if name, v, ok := strings.Cut(line, "="); ok && name == "DUAVIA_NETWORK" {
					network = v
				}
			}
		}
		transport := []string{"--network", network, "--add-host", "host.docker.internal:host-gateway"}
		if c.MySQLSocket != "" {
			var value strings.Builder
			mount := csv.NewWriter(&value)
			check(mount.WriteAll([][]string{{"type=bind", "src=" + c.MySQLSocket, "dst=" + containerSocket, "readonly"}}))
			transport = []string{"--network", "none", "--mount", strings.TrimSuffix(value.String(), "\n")}
		}
		baseArgs := append([]string{"run", "--rm", "-i"}, transport...)
		args = append(append(baseArgs, "-v", c.dir + ":/run/client:ro,Z", "--entrypoint", program, "mysql:8.4"), args...)
		program = "docker"
	}
	cmd := exec.Command(program, append(args, options...)...)
	cmd.Stderr = os.Stderr
	return cmd
}

func (c client) dump(path string, tables []string) {
	file, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	check(err)
	defer file.Close()
	if c.legacy!=nil {
		c.legacy.dumpTables(file,tables)
		check(file.Sync())
		return
	}
	args := []string{"--single-transaction", "--quick", "--hex-blob", "--triggers", "--no-tablespaces",
		"--set-gtid-purged=OFF", "--skip-lock-tables", "--default-character-set=utf8mb4", c.Database}
	cmd := c.command("mysqldump", append(args, tables...)...)
	cmd.Stdout = file
	check(cmd.Run())
	check(file.Sync())
}

func (c client) importSQL(path string, key []byte, sum string) {
	regular(path)
	src, err := os.Open(path)
	check(err)
	defer src.Close()
	staged, err := os.CreateTemp(base, ".restore-")
	check(err)
	defer staged.Close()
	check(os.Remove(staged.Name()))
	h := hmac.New(md5.New, key)
	size, err := io.Copy(io.MultiWriter(staged, h), src)
	check(err)
	need(size > 0 && equal([]byte(hex.EncodeToString(h.Sum(nil))), []byte(sum)))
	_, err = staged.Seek(0, io.SeekStart)
	check(err)
	if c.legacy!=nil {
		c.legacy.restoreTables(staged)
		return
	}
	cmd := c.command("mysql", "--binary-mode", c.Database)
	cmd.Stdin = staged
	check(cmd.Run())
}
