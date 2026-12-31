package main

import (
	"bufio"
	"crypto/hmac"
	"crypto/md5"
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
	Host     string `json:"host"`
	Database string `json:"database"`
	Port     int    `json:"port"`
}

type client struct {
	target
	dir, mount string
	legacy *settings
}

func newClient(cfg settings) client {
	in := bufio.NewScanner(os.Stdin)
	next := func() string { need(in.Scan()); return in.Text() }
	host, database := next(), next()
	valid := regexp.MustCompile("^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
	need(valid.MatchString(host) && valid.MatchString(database))
	port, err := strconv.Atoi(next())
	check(err)
	need(port > 0 && port <= 65535)
	user, password, ca := next(), next(), next()
	need(user != "" && !strings.ContainsRune(user+password, 0))
	if cfg.LegacyMysql {
		need(cfg.Database==database)
		cfg.Host,cfg.Port=host,json.Number(strconv.Itoa(port))
		cfg.Runtime.User,cfg.Runtime.Password=user,password
		if cfg.MySQLDsn!="" || ca=="" {
			return client{target:target{host,database,port},legacy:&cfg}
		}
	}
	if strings.HasPrefix(ca, "~/") {
		ca = filepath.Join(os.Getenv("HOME"), ca[2:])
	}
	ca, err = filepath.EvalSymlinks(ca)
	check(err)
	certificate := read(ca)
	if cfg.LegacyMysql {
		cfg.MySQLCa=string(certificate)
		return client{target:target{host,database,port},legacy:&cfg}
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
	store(filepath.Join(dir, "ca.pem"), certificate, 0600, false)
	escape := strings.NewReplacer("\\", "\\\\", "\"", "\\\"", "\n", "\\n", "\r", "\\r", "\t", "\\t")
	config := "[client]\n"
	for name, value := range map[string]string{
		"host": host, "port": strconv.Itoa(port), "user": user, "password": password,
		"protocol": "TCP", "ssl-mode": "VERIFY_IDENTITY", "ssl-ca": filepath.Join(mount, "ca.pem"),
	} {
		config += name + "=\"" + escape.Replace(value) + "\"\n"
	}
	store(filepath.Join(dir, "client.cnf"), []byte(config), 0600, false)
	ready = true
	return client{target:target{host, database, port},dir:dir,mount:mount}
}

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
		args = append([]string{"run", "--rm", "-i", "--network", network, "--add-host", "host.docker.internal:host-gateway",
			"-v", c.dir + ":/run/client:ro,Z", "--entrypoint", program, "mysql:8.4"}, args...)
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
