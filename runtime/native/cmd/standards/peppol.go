package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
)

const ublURL = "https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip"
const peppolURL = "https://raw.githubusercontent.com/OpenPEPPOL/peppol-bis-invoice-3/3.0.22/rules/sch/"
const schxsltURL = "https://repo.maven.apache.org/maven2/name/dmaus/schxslt/schxslt2/1.10.3/schxslt2-1.10.3.jar"

func transform(args ...string) {
	cmd := exec.Command("xslt3", args...)
	cmd.Dir = filepath.Join(target, "peppol")
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	check(cmd.Run())
}

func peppol() {
	z := archive(schxsltURL, "ba392027ccf2f5fe4356c032885152e1")
	save("peppol/transpile.xsl", extract(z, "content/transpile.xsl"))
	for name, digest := range map[string]string{
		"CEN-EN16931-UBL":    "c3cc61e8d32dd16c2a354dc0a10bc033",
		"PEPPOL-EN16931-UBL": "712cc641b2dc464cb1a0f4d877b0d8d5",
	} {
		save("peppol/"+name+".sch", fetch(peppolURL+name+".sch", digest, 64<<20))
		transform("-xsl:transpile.xsl", "-s:"+name+".sch", "-o:"+name+".xsl")
		transform("-xsl:"+name+".xsl", "-export:"+name+".sef.json", "-nogo")
	}
	ubl := archive(ublURL, "d6122e53220eb8e2732ef0d0c7474b21")
	common := regexp.MustCompile(`^xsd/common/[a-zA-Z0-9._-]+[.]xsd$`)
	for _, name := range []string{"Invoice", "CreditNote"} {
		path := "xsd/maindoc/UBL-" + name + "-2.1.xsd"
		save("peppol/"+path, extract(ubl, path))
	}
	for _, file := range ubl.File {
		if common.MatchString(file.Name) {
			save("peppol/"+file.Name, extract(ubl, file.Name))
		}
	}
}
