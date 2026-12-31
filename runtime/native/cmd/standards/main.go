package main

import (
	"archive/zip"
	"bytes"
	"crypto/md5"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sync"
	"time"
)

type Map = map[string]any

var target string
var client = http.Client{Timeout: 120 * time.Second, CheckRedirect: func(req *http.Request, prior []*http.Request) error {
	if len(prior) > 5 || req.URL.Scheme != "https" || req.URL.Hostname() != prior[0].URL.Hostname() {
		return fmt.Errorf("unexpected standards source")
	}
	return nil
}}

func check(err error) {
	if err != nil {
		panic(err)
	}
}
func expect(ok bool, reason string) {
	if !ok {
		panic(reason)
	}
}

func content(r io.ReadCloser, limit int64) []byte {
	defer r.Close()
	data, err := io.ReadAll(io.LimitReader(r, limit+1))
	check(err)
	expect(int64(len(data)) <= limit, "standards asset too large")
	return data
}

func fetch(url, digest string, limit int64) []byte {
	req, err := http.NewRequest("GET", url, nil)
	check(err)
	req.Header.Set("User-Agent", "Duavia schema packaging")
	res, err := client.Do(req)
	check(err)
	if res.StatusCode != 200 {
		res.Body.Close()
		panic(url + " " + res.Status)
	}
	data := content(res.Body, limit)
	if digest != "" {
		expect(fmt.Sprintf("%x", md5.Sum(data)) == digest, url+" unexpected checksum")
	}
	return bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf})
}

func archive(url, digest string) *zip.Reader {
	data := fetch(url, digest, 192<<20)
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	check(err)
	return z
}

func extract(z *zip.Reader, name string) []byte {
	f, err := z.Open(name)
	check(err)
	return content(f, 32<<20)
}

func save(name string, data []byte) {
	path := filepath.Join(target, name)
	check(os.MkdirAll(filepath.Dir(path), 0755))
	check(os.WriteFile(path, data, 0644))
}

func encode(data any) []byte {
	b, err := json.Marshal(data)
	check(err)
	return b
}

func fhir() {
	for pkg, files := range map[string][]string{
		"fhir.schema.json": {"fhir.schema.json"},
		"fhir-all-xsd":     {"fhir-single.xsd", "xml.xsd", "fhir-xhtml.xsd"},
	} {
		z := archive("https://hl7.org/fhir/R4/"+pkg+".zip", "")
		for _, name := range files {
			data := extract(z, name)
			if name == "fhir.schema.json" {
				var schema Map
				check(json.Unmarshal(data, &schema))
				expect(len(schema["oneOf"].([]any)) > 0, "invalid FHIR catalogue")
			}
			save("fhir/"+name, data)
		}
	}
}

func main() {
	expect(len(os.Args) == 2, "standards DEST_DIR")
	var err error
	target, err = filepath.Abs(os.Args[1])
	check(err)
	check(os.MkdirAll(target, 0755))
	var group sync.WaitGroup
	for _, run := range []func(){fhir, documents, iso, peppol, epcis} {
		group.Add(1)
		go func() { defer group.Done(); run() }()
	}
	group.Wait()
}
