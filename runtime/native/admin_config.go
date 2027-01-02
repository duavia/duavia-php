package main

import (
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/duavia/duavia-core/runtime/native/mysqlcompat"
)

func admCheck(ok bool, code string) {
	if !ok {
		fail(422, code)
	}
}

func admText(value any) string {
	x, _ := value.(string)
	return x
}

func admNumber(value any, low, high int) bool {
	switch v := value.(type) {
	case json.Number:
		if _, err := v.Int64(); err != nil {
			return false
		}
	case float64:
		if v != float64(int(v)) {
			return false
		}
	case int, int64:
	default:
		return false
	}
	return num(value) >= low && num(value) <= high
}

func admMatches(expr string, value any) bool {
	return regexp.MustCompile("^" + expr + "$").MatchString(admText(value))
}

func admOrigin(value any) (string, string) {
	target, err := url.Parse(admText(value))
	admCheck(err == nil && target.Scheme == "https" && target.User == nil &&
		admText(value) == "https://"+target.Host && !strings.HasSuffix(target.Host, ":"), "invalid-origin")
	host := strings.ToLower(target.Hostname())
	admCheck(strings.Contains(host, ".") && len(host) <= 253, "invalid-origin")
	for _, part := range strings.Split(host, ".") {
		admCheck(admMatches("[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", part), "invalid-origin")
	}
	origin := "https://" + host
	if target.Port() != "" {
		port, err := strconv.Atoi(target.Port())
		admCheck(err == nil && port > 0 && port < 65536, "invalid-origin")
		if port != 443 {
			origin += ":" + strconv.Itoa(port)
		}
	}
	return host, origin
}

func admCredentials(v any) M {
	return admLogin(v, "invalid-credentials")
}

func admLogin(v any, code string) M {
	account := obj(v)
	user, password := admText(account["user"]), admText(account["password"])
	admCheck(user != "" && password != "", code)
	return M{"user": user, "password": password}
}

func admSource(value any) M {
	source := obj(value)
	driver := admText(source["driver"])
	output := M{"driver": driver, "writes": source["writes"] == true}
	switch driver {
	case "sqlite":
		path := admText(source["database"])
		info, err := os.Stat(path)
		admCheck(err == nil && info.Mode().IsRegular() && filepath.IsAbs(path), "source-file")
		output["database"] = filepath.Clean(path)
	case "sqlserver", "mysql-odbc":
		admCheck(admMatches("[a-zA-Z0-9._-]{1,64}", source["dsn"]), "source-dsn")
		output["dsn"] = source["dsn"]
		if driver == "sqlserver" && (admText(source["user"]) != "" || admText(source["password"]) != "") {
			for key, field := range admLogin(source, "source-credentials") {
				admCheck(!strings.ContainsRune(str(field), 0), "source-credentials")
				output[key] = field
			}
		}
	case "mysql", "mariadb", "postgresql", "oracle":
		admCheck(admMatches("[A-Za-z0-9._:-]{1,253}", source["host"]) &&
			admMatches("[A-Za-z0-9._-]{1,64}", source["database"]), "source-host")
		admCheck(admNumber(source["port"], 1, 65535), "source-port")
		output["host"], output["database"] = source["host"], source["database"]
		for key, field := range admLogin(source, "source-credentials") {
			admCheck(!strings.ContainsRune(str(field), 0), "source-credentials")
			output[key] = field
		}
		ca := admText(source["ca"])
		admCheck(ca == "" || x509.NewCertPool().AppendCertsFromPEM([]byte(ca)), "source-ca")
		output["port"], output["ca"] = source["port"], ca
	default:
		fail(422, "source-driver")
	}
	return output
}

func validMySQLSocket(config M) bool {
	for _, name := range []string{"host", "port", "mysqlCa", "mysqlDsn"} {
		if _, present := config[name]; present {
			return false
		}
	}
	return mysqlcompat.ValidSocket(admText(config["mysqlSocket"]))
}

func admConfig(body M) M {
	config := M{}
	socket, local := body["mysqlSocket"]
	if local {
		admCheck(validMySQLSocket(body), "mysql-socket")
		config["mysqlSocket"] = socket
	} else {
		if body["mysqlDsn"] != nil && body["mysqlDsn"] != "" {
			admCheck(admMatches("[a-zA-Z0-9._-]{1,64}", body["mysqlDsn"]), "source-dsn")
			config["mysqlDsn"] = body["mysqlDsn"]
		}
		config["host"], config["port"], config["mysqlCa"] = body["host"], body["port"], body["mysqlCa"]
	}
	for _, name := range []string{"language", "database", "serverId"} {
		config[name] = body[name]
	}
	admCheck(slices.Contains([]string{"en", "ro", "de", "fr", "it", "es"}, admText(body["language"])), "language")
	admin, adminURL := admOrigin(body["adminOrigin"])
	api, apiURL := admOrigin(body["apiOrigin"])
	admCheck(admin != api, "separate-origins")
	config["adminOrigin"], config["apiOrigin"] = adminURL, apiURL
	cert, err := tls.X509KeyPair([]byte(admText(body["certificate"])), []byte(admText(body["privateKey"])))
	admCheck(err == nil, "invalid-certificate")
	leaf, err := x509.ParseCertificate(cert.Certificate[0])
	admCheck(err == nil && leaf.VerifyHostname(admin) == nil, "certificate-host")
	admCheck(!time.Now().Before(leaf.NotBefore) && time.Now().Before(leaf.NotAfter), "certificate-expired")
	admCheck((local || admNumber(body["port"], 1, 65535)) && admNumber(body["serverId"], 1, 4294967295), "invalid-port-or-id")
	admCheck((local || admMatches("[A-Za-z0-9._:-]{1,253}", body["host"])) &&
		admMatches("[A-Za-z0-9._-]{1,57}", body["database"]), "mysql-host")
	if body["mysqlCa"] != nil && body["mysqlCa"] != "" {
		admCheck(x509.NewCertPool().AppendCertsFromPEM([]byte(admText(body["mysqlCa"]))), "mysql-ca")
	}
	users := map[string]bool{}
	for _, role := range []string{"install", "runtime", "dml", "cdc"} {
		account := admCredentials(body[role])
		login := str(account["user"])
		admCheck(!users[login], "distinct-logins")
		users[login] = true
		if role != "install" {
			config[role] = account
		}
	}
	if body["source"] != nil {
		config["source"] = admSource(body["source"])
	}
	return config
}
