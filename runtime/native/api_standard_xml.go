package main

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/xml"
	"io"
	"os"
	osExec "os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"
)

var apiISO = sync.OnceValues(func() (*zip.ReadCloser, M) {
	archive, err := zip.OpenReader(filepath.Join(apiRoot, "standards/iso/schemas.zip"))
	if err != nil {
		return nil, nil
	}
	file, err := archive.Open("catalogue.json")
	if err != nil {
		archive.Close()
		return nil, nil
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, 1<<20))
	if err != nil {
		archive.Close()
		return nil, nil
	}
	return archive, obj(obj(decode(data))["namespaces"])
})

func apiValidateXML(raw []byte, path string, source io.Reader) error {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	cmd := osExec.CommandContext(ctx, "xmllint", "--nonet", "--noout", "--schema", path, "-")
	cmd.Stdin = bytes.NewReader(raw)
	if source != nil {
		r, w, err := os.Pipe()
		if err != nil {
			return err
		}
		defer r.Close()
		cmd.ExtraFiles = []*os.File{r}
		go func() { defer w.Close(); io.Copy(w, source) }()
	}
	if err := cmd.Run(); err != nil {
		if cmd.ProcessState == nil || cmd.ProcessState.ExitCode() == 5 {
			return apiUnavailable
		}
		return apiInvalidProfile
	}
	return nil
}

func apiSVRL(report []byte) error {
	const ns = "http://purl.oclc.org/dsdl/svrl"
	reader := xml.NewDecoder(bytes.NewReader(report))
	valid, fired := false, false
	for {
		t, err := reader.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return apiUnavailable
		}
		start, ok := t.(xml.StartElement)
		if !ok || start.Name.Space != ns {
			continue
		}
		switch start.Name.Local {
		case "schematron-output":
			valid = true
		case "fired-rule":
			fired = true
		case "error":
			return fault(422, "peppol-rule-error")
		case "failed-assert", "successful-report":
			flag := ""
			for _, a := range start.Attr {
				if a.Name.Local == "flag" {
					flag = a.Value
				}
			}
			if !slices.Contains([]string{"warning", "information", "info"}, flag) {
				return fault(422, "peppol-rule-violation")
			}
		}
	}
	if !valid || !fired {
		return apiUnavailable
	}
	return nil
}

var apiPeppolLock sync.Mutex

func apiPeppolRules(raw []byte, folder string) error {
	apiPeppolLock.Lock()
	defer apiPeppolLock.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	for _, prefix := range []string{"CEN", "PEPPOL"} {
		stylesheet := filepath.Join(folder, "peppol", prefix+"-EN16931-UBL.xsl")
		cmd := osExec.CommandContext(ctx, "duavia-xslt", "-xsl:"+stylesheet, "-s:-")
		cmd.Stdin = bytes.NewReader(raw)
		output, err := cmd.Output()
		if err != nil {
			return fault(503, "peppol-validator-unavailable")
		}
		if err = apiSVRL(output); err != nil {
			return err
		}
	}
	return nil
}

func apiStandardXML(format string, raw []byte) (string, error) {
	root, err := apiParseXML(raw)
	if err != nil {
		return "", err
	}
	folder := filepath.Join(apiRoot, "standards")
	var schema, id string
	switch format {
	case "isodoc":
		archive, index := apiISO()
		if archive == nil {
			return "", apiUnavailable
		}
		path := str(index[root.Space])
		if path == "" {
			return "", apiInvalidProfile
		}
		file, err := archive.Open(path)
		if err != nil {
			return "", apiUnavailable
		}
		defer file.Close()
		if root.Local == "AppHdr" {
			id = root.text("BizMsgIdr")
		} else {
			id = root.text("*", "GrpHdr", "MsgId")
		}
		return id, apiValidateXML(raw, "/dev/fd/3", file)
	case "epcisxml":
		schema = map[xml.Name]string{
			{"urn:epcglobal:epcis:xsd:2", "EPCISDocument"}:                      "epcis/epcglobal-epcis-2_0.xsd",
			{"urn:epcglobal:epcis-query:xsd:2", "EPCISQueryDocument"}:           "epcis/epcglobal-epcis-query-2_0.xsd",
			{"urn:epcglobal:epcis-masterdata:xsd:2", "EPCISMasterDataDocument"}: "epcis/epcglobal-epcis-masterdata-2_0.xsd",
		}[root.Name]
		if schema == "" {
			return "", apiInvalidProfile
		}
		id = root.text("EPCISHeader", "StandardBusinessDocumentHeader", "DocumentIdentification", "InstanceIdentifier")
	case "fhirxml":
		if root.Space != "http://hl7.org/fhir" {
			return "", apiInvalidProfile
		}
		schema = "fhir/fhir-single.xsd"
		id = root.child("id").attr("value")
	case "peppoldoc", "peppolcredit":
		kind := "Invoice"
		if format == "peppolcredit" {
			kind = "CreditNote"
		}
		if root.Local != kind || root.Space != "urn:oasis:names:specification:ubl:schema:xsd:"+kind+"-2" {
			return "", apiInvalidProfile
		}
		schema = "peppol/xsd/maindoc/UBL-" + kind + "-2.1.xsd"
		id = root.text("ID")
		if strings.TrimSpace(id) == "" {
			return "", fault(422, "missing-document-id")
		}
	default:
		return "", apiInvalidProfile
	}
	if err = apiValidateXML(raw, filepath.Join(folder, schema), nil); err != nil {
		return "", err
	}
	if strings.HasPrefix(format, "peppol") {
		err = apiPeppolRules(raw, folder)
	}
	return id, err
}
