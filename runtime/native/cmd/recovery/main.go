package main

import (
	"crypto/md5"
	"crypto/subtle"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"syscall"
)

var (
	base    = os.Getenv("DUAVIA_DIR")
	state   = filepath.Join(base, "state")
	master  = filepath.Join(base, "master")
	pending = filepath.Join(base, "rotation")
	docker  = os.Getenv("DUAVIA_DEPLOY") == "docker"
)

type status struct{ Configured, Paused, Exclusive, MySQL bool }

func need(ok bool) {
	if !ok {
		panic("recovery")
	}
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func equal(a, b []byte) bool {
	return subtle.ConstantTimeCompare(a, b) == 1
}

func identifier(data []byte) string {
	return fmt.Sprintf("%x", md5.Sum(data))
}

func number(name string) int {
	value, err := strconv.Atoi(os.Getenv(name))
	check(err)
	need(value > 0)
	return value
}

func regular(path string) os.FileInfo {
	info, err := os.Lstat(path)
	check(err)
	need(info.Mode().IsRegular())
	return info
}

func read(path string) []byte {
	regular(path)
	data, err := os.ReadFile(path)
	check(err)
	return data
}

func present(path string) bool {
	_, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return false
	}
	check(err)
	return true
}

func syncDir(path string) {
	file, err := os.Open(path)
	check(err)
	defer file.Close()
	check(file.Sync())
}

func store(path string, data []byte, mode os.FileMode, service bool) {
	dir := filepath.Dir(path)
	file, err := os.CreateTemp(dir, ".save-")
	check(err)
	defer os.Remove(file.Name())
	defer file.Close()
	_, err = file.Write(data)
	check(err)
	if service && os.Geteuid() == 0 {
		check(file.Chown(number("DUAVIA_UID"), number("DUAVIA_GID")))
	}
	check(file.Chmod(mode))
	check(file.Sync())
	check(file.Close())
	check(os.Rename(file.Name(), path))
	syncDir(dir)
}

func activeStatus() status {
	var st status
	check(json.NewDecoder(os.Stdin).Decode(&st))
	need(st.Configured && st.Exclusive && st.MySQL)
	return st
}

func run(action string) {
	if action == "switch" {
		state = os.Getenv("DUAVIA_HOME")
		master = os.Getenv("DUAVIA_MASTER")
		need(filepath.IsAbs(state) && filepath.IsAbs(master))
		rotateDatabase()
		return
	}
	need(filepath.IsAbs(base) && base == filepath.Clean(base) && base != "/")
	regular(master)
	switch action {
	case "status":
		if activeStatus().Paused {
			fmt.Println("paused")
		} else {
			fmt.Println("running")
		}
	case "prepare":
		prepare()
	case "rotate":
		rotate()
	case "finish":
		need(activeStatus().Paused)
		need(equal(read(master), pendingKey()))
		check(os.Remove(pending))
		syncDir(base)
	case "backup", "restore", "verify":
		need(len(os.Args) == 3 && !present(pending))
		archive(action, os.Args[2])
	default:
		need(false)
	}
}

func main() {
	syscall.Umask(0077)
	defer func() {
		if recover() != nil {
			fmt.Fprintln(os.Stderr, "Duavia recovery did not complete.")
			os.Exit(1)
		}
	}()
	need(len(os.Args) >= 2)
	run(os.Args[1])
}
