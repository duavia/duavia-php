package mysqlcompat

import (
	"os"
	"path/filepath"
	"strings"
)

func ValidSocket(path string) bool {
	if !filepath.IsAbs(path) || len(path) > 107 || strings.ContainsAny(path, "\x00\r\n;") {
		return false
	}
	_, name := filepath.Split(path)
	if name == "" || name == "." || name == ".." {
		return false
	}
	info, err := os.Stat(path)
	return err == nil && info.Mode()&os.ModeSocket != 0
}

func Origin(host, port, socket, database string) string {
	if socket != "" {
		return "unix:" + socket + "/" + database
	}
	return host + ":" + port + "/" + database
}
