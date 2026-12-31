package main

import (
	"bytes"
	"crypto/hmac"
	"crypto/md5"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
)

var files = []string{"config", "metadata", "admin.crt", "admin.key", "server.crt", "server.key", "install-source", "mysql-ca.pem", "openai"}

type manifest struct {
	Target target            `json:"target"`
	Schema string            `json:"schema"`
	Files  map[string]string `json:"files"`
}

func schema(legacy bool) (string, []string) {
	names := []string{"schema", "admin", "cdc", "business_logic", "reconciliation", "source_cdc"}
	if legacy {names=[]string{"legacy"}}
	definitions := [][]byte{}
	for _, name := range names {
		definitions = append(definitions, read(filepath.Join(os.Getenv("DUAVIA_SQL"), name+".sql")))
	}
	sql := bytes.Join(definitions, []byte{'\n'})
	pattern := regexp.MustCompile("(?i)CREATE\\s+TABLE\\s+(?:IF\\s+NOT\\s+EXISTS\\s+)?\x60?(ixl_[a-z0-9_]+)")
	tables := []string{}
	for _, match := range pattern.FindAllSubmatch(sql, -1) {
		tables = append(tables, string(match[1]))
	}
	for _, key := range []string{"ixl_inbox", "ixl_outbox", "ixl_cdc_offsets", "ixl_cdc_history", "ixl_source_cdc", "ixl_business_routes", "ixl_reconciliations"} {
		need(slices.Contains(tables, key))
	}
	if !legacy {slices.Sort(tables)}
	return identifier(sql), slices.Compact(tables)
}

func signature(key []byte, path string) string {
	regular(path)
	file, err := os.Open(path)
	check(err)
	defer file.Close()
	hash := hmac.New(md5.New, key)
	_, err = io.Copy(hash, file)
	check(err)
	return hex.EncodeToString(hash.Sum(nil))
}

func authenticate(path, spec string, key []byte) manifest {
	var info manifest
	data := read(filepath.Join(path, "manifest"))
	h := hmac.New(md5.New, key)
	h.Write(data)
	need(equal([]byte(hex.EncodeToString(h.Sum(nil))), read(filepath.Join(path, "signature"))))
	check(json.Unmarshal(data, &info))
	need(info.Schema == spec && info.Files["config"] != "" && info.Files["tables.sql"] != "")
	for name, sum := range info.Files {
		need(name == "tables.sql" || slices.Contains(files, name))
		need(equal([]byte(signature(key, filepath.Join(path, name))), []byte(sum)))
	}
	return info
}

func archive(action, path string) {
	key := read(master)
	need(len(key) == 32)
	source:=state
	if action!="backup" {source=path}
	var cfg settings
	raw:=read(filepath.Join(source,"config"))
	check(json.Unmarshal(keyring(key).open(strings.TrimSpace(string(raw))),&cfg))
	spec, tables := schema(cfg.LegacyMysql)
	var info manifest
	if action != "backup" {
		info = authenticate(path, spec, key)
		if action == "verify" {
			return
		}
	}
	client := newClient(cfg)
	if client.dir!="" {defer os.RemoveAll(client.dir)}
	if action == "restore" {
		need(info.Target == client.target)
		for _, name := range []string{"paused", "reconcile"} {
			store(filepath.Join(state, name), []byte("1"), 0600, true)
		}
		client.importSQL(filepath.Join(path, "tables.sql"), key, info.Files["tables.sql"])
		for _, name := range files {
			dest := filepath.Join(state, name)
			if sum, ok := info.Files[name]; ok {
				data := read(filepath.Join(path, name))
				hash := hmac.New(md5.New, key)
				hash.Write(data)
				need(equal([]byte(hex.EncodeToString(hash.Sum(nil))), []byte(sum)))
				store(dest, data, 0600, true)
			} else if name == "openai" && present(dest) {
				check(os.Remove(dest))
			}
		}
		syncDir(state)
		return
	}
	root := filepath.Join(base, "backups")
	check(os.MkdirAll(root, 0700))
	stat, err := os.Lstat(root)
	check(err)
	need(stat.IsDir() && stat.Mode().Perm()&0077 == 0)
	path, err = os.MkdirTemp(root, "duavia-")
	check(err)
	completed := false
	defer func() {
		if !completed {
			os.RemoveAll(path)
		}
	}()
	dump := filepath.Join(path, "tables.sql")
	client.dump(dump, tables)
	info = manifest{client.target, spec, map[string]string{"tables.sql": signature(key, dump)}}
	for _, name := range files {
		src, dest := filepath.Join(state, name), filepath.Join(path, name)
		if !present(src) {
			continue
		}
		store(dest, read(src), 0600, false)
		info.Files[name] = signature(key, dest)
	}
	data, err := json.Marshal(info)
	check(err)
	index := filepath.Join(path, "manifest")
	store(index, data, 0600, false)
	store(filepath.Join(path, "signature"), []byte(signature(key, index)), 0600, false)
	authenticate(path, spec, key)
	syncDir(root)
	completed = true
	fmt.Println(path)
}
