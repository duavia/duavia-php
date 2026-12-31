package main

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

const gs1 = "https://ref.gs1.org/standards/epcis/2.0.0/"
const revision = "840843417e5746c1f5b15f023044870bc3e650a8"
const isoSource = "https://codeload.github.com/tatenadev/iso20022/zip/" + revision

func schema(data []byte, files map[string]string) string {
	reader := xml.NewDecoder(bytes.NewReader(data))
	namespace := ""
	for {
		t, err := reader.Token()
		if err == io.EOF {
			break
		}
		check(err)
		switch el := t.(type) {
		case xml.Directive:
			panic("forbidden XML directive")
		case xml.StartElement:
			if namespace == "" {
				expect(el.Name.Space == "http://www.w3.org/2001/XMLSchema" && el.Name.Local == "schema", "unexpected XSD")
				for _, a := range el.Attr {
					if a.Name.Local == "targetNamespace" {
						namespace = a.Value
					}
				}
				expect(namespace != "", "missing target namespace")
			}
			switch el.Name.Local {
			case "import", "include", "redefine":
				location := ""
				for _, a := range el.Attr {
					if a.Name.Local == "schemaLocation" {
						location = a.Value
					}
				}
				expect(files[location] != "", "unexpected XSD dependency")
			}
		}
	}
	return namespace
}

func epcis() {
	files := map[string]string{
		"epcglobal-epcis-2_0.xsd":            "urn:epcglobal:epcis:xsd:2",
		"epcglobal-epcis-query-2_0.xsd":      "urn:epcglobal:epcis-query:xsd:2",
		"epcglobal-epcis-masterdata-2_0.xsd": "urn:epcglobal:epcis-masterdata:xsd:2",
		"epcglobal.xsd":                      "urn:epcglobal:xsd:1",
	}
	for _, name := range []string{"StandardBusinessDocumentHeader", "DocumentIdentification", "Partner", "Manifest", "BusinessScope", "BasicTypes"} {
		files[name+".xsd"] = "http://www.unece.org/cefact/namespaces/StandardBusinessDocumentHeader"
	}
	location := regexp.MustCompile(`schemaLocation\s*=\s*['"]([^'"]+)['"]`)
	for name, ns := range files {
		data := fetch(gs1+name, "", 1<<20)
		data = location.ReplaceAllFunc(data, func(attr []byte) []byte {
			path := strings.TrimPrefix(string(location.FindSubmatch(attr)[1]), gs1)
			if path == "epcglobal-epcis.xsd" {
				path = "epcglobal-epcis-2_0.xsd"
			}
			expect(files[path] != "", "unexpected schema location")
			return []byte(`schemaLocation="` + path + `"`)
		})
		expect(schema(data, files) == ns, "invalid EPCIS namespace")
		save("epcis/"+name, data)
	}
}

func iso() {
	const base = "iso20022-" + revision + "/"
	re := regexp.MustCompile(`^[a-z]{4}\.[0-9]{3}\.[0-9]{3}\.[0-9]{2}\.xsd$`)
	z := archive(isoSource, "")
	index := map[string]string{}
	check(os.MkdirAll(filepath.Join(target, "iso"), 0755))
	file, err := os.Create(filepath.Join(target, "iso/schemas.zip"))
	check(err)
	writer := zip.NewWriter(file)
	add := func(name string, data []byte) {
		out, err := writer.Create(name)
		check(err)
		_, err = out.Write(data)
		check(err)
	}
	add("LICENSE", extract(z, base+"LICENSE"))
	hasPain := false
	for _, file := range z.File {
		if !strings.HasPrefix(file.Name, base+"xsd/") || !strings.HasSuffix(file.Name, ".xsd") {
			continue
		}
		name := strings.TrimPrefix(file.Name, base+"xsd/")
		expect(re.MatchString(name), "unexpected ISO 20022 schema file")
		data := extract(z, file.Name)
		ns := schema(data, nil)
		if name == "acmt.001.001.01.xsd" && strings.HasSuffix(ns, ":acmt.001.001.02") {
			continue
		}
		expect(strings.HasSuffix(ns, ":"+strings.TrimSuffix(name, ".xsd")), "invalid ISO namespace")
		if name == "pain.001.001.09.xsd" {
			hasPain = true
		}
		index[ns] = name
		add(name, data)
	}
	expect(len(index) == 3248 && hasPain, "incomplete ISO catalogue")
	add("catalogue.json", encode(Map{"source": isoSource, "namespaces": index}))
	check(writer.Close())
	check(file.Close())
}
