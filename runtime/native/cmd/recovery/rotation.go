package main

import (
	"bufio"
	"crypto/rand"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

func pendingKey() []byte {
	info := regular(pending)
	need(info.Mode().Perm()&0077 == 0 && info.Sys().(*syscall.Stat_t).Uid == uint32(os.Geteuid()))
	payload := read(pending)
	current := read(master)
	need(len(payload) == 96 && len(current) == 32)
	id := identifier(current)
	next := payload[64:]
	need((id == string(payload[:32]) || id == string(payload[32:64])) && identifier(next) == string(payload[32:64]))
	return next
}

func prepare() {
	if !present(pending) {
		regular(filepath.Join(state, "paused"))
		old, next := read(master), make([]byte, 32)
		need(len(old) == 32)
		_, err := rand.Read(next)
		check(err)
		store(pending, append([]byte(identifier(old)+identifier(next)), next...), 0400, false)
	}
	pendingKey()
	syncDir(base)
}

func rotationCommand() *exec.Cmd {
	if docker {
		return exec.Command("docker", "compose", "--project-directory", base, "-f", filepath.Join(base, "compose.yaml"),
			"run", "--rm", "--no-deps", "-T", "--pull", "never", "--entrypoint", "/app/bin/duavia-recovery", "duavia", "switch")
	}
	binary, err := os.Executable()
	check(err)
	cmd := exec.Command(binary, "switch")
	cmd.Dir = base
	cmd.Env = []string{"DUAVIA_HOME=" + state, "DUAVIA_MASTER=" + master}
	if os.Geteuid() == 0 {
		cmd.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{
			Uid: uint32(number("DUAVIA_UID")), Gid: uint32(number("DUAVIA_GID")),
		}}
	}
	return cmd
}

func rotate() {
	key := pendingKey()
	store(filepath.Join(state, "paused"), []byte("1"), 0600, true)
	cmd := rotationCommand()
	input, err := cmd.StdinPipe()
	check(err)
	output, err := cmd.StdoutPipe()
	check(err)
	cmd.Stderr = os.Stderr
	check(cmd.Start())
	defer func() {
		input.Close()
		if cmd.ProcessState == nil {
			cmd.Process.Kill()
			cmd.Wait()
		}
	}()
	_, err = input.Write(key)
	check(err)
	id, err := bufio.NewReader(output).ReadString('\n')
	check(err)
	need(strings.TrimSpace(id) == identifier(key))
	if !equal(read(master), key) {
		store(master, key, 0400, true)
	}
	syncDir(base)
	need(equal(read(master), key))
	_, err = input.Write([]byte("1"))
	check(err)
	check(input.Close())
	check(cmd.Wait())
}
