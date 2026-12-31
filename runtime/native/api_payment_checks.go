package main

import (
	"math/big"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

func apiIBAN(value string) bool {
	if len(value) < 12 || len(value) > 34 || num(value[2:4]) < 2 || num(value[2:4]) > 98 {
		return false
	}
	patterns := map[string]string{
		"BG": "[A-Z]{4}[0-9]{6}[A-Z0-9]{8}", "CY": "[0-9]{8}[A-Z0-9]{16}", "FR": "[0-9]{10}[A-Z0-9]{11}[0-9]{2}",
		"GR": "[0-9]{7}[A-Z0-9]{16}", "IE": "[A-Z]{4}[0-9]{14}", "IT": "[A-Z][0-9]{10}[A-Z0-9]{12}",
		"LI": "[0-9]{5}[A-Z0-9]{12}", "LU": "[0-9]{3}[A-Z0-9]{13}", "LV": "[A-Z]{4}[A-Z0-9]{13}",
		"MT": "[A-Z]{4}[0-9]{5}[A-Z0-9]{18}", "NL": "[A-Z]{4}[0-9]{10}", "RO": "[A-Z]{4}[A-Z0-9]{16}",
	}
	numeric := map[string]int{"AT": 16, "BE": 12, "CZ": 20, "DE": 18, "DK": 14, "EE": 16, "ES": 20, "FI": 14, "HR": 17, "HU": 24,
		"IS": 22, "LT": 16, "NO": 11, "PL": 24, "PT": 21, "SE": 20, "SI": 15, "SK": 20}
	pattern := patterns[value[:2]]
	if n := numeric[value[:2]]; n != 0 {
		pattern = "[0-9]{" + str(n) + "}"
	}
	if pattern == "" || !regexp.MustCompile("^[0-9]{2}"+pattern+"$").MatchString(value[2:]) {
		return false
	}
	mod := 0
	for _, c := range value[4:] + value[:4] {
		if c >= 'A' {
			mod = (mod*100 + int(c) - 55) % 97
		} else {
			mod = (mod*10 + int(c) - 48) % 97
		}
	}
	return mod == 1
}

func apiPainCheck(v M) error {
	amount, err := apiNumber(v["amount"])
	if err != nil || v["currency"] != "EUR" || amount.Cmp(big.NewRat(1, 100)) < 0 || amount.Cmp(big.NewRat(99999999999, 100)) > 0 {
		return fault(422, "profile-transfer-amount")
	}
	at, day := str(v["createdAt"]), str(v["executionDate"])
	if !apiDatetime.MatchString(at) || !apiInstant(at) || !apiDay(day) || day < at[:10] {
		return fault(422, "profile-date")
	}
	for _, k := range strings.Fields("messageId paymentId instructionId endToEndId") {
		text := str(v[k])
		if utf8.RuneCountInString(text) > 35 || strings.HasPrefix(text, "/") || strings.HasSuffix(text, "/") || strings.Contains(text, "//") {
			return fault(422, "profile-payment-id")
		}
	}
	for _, k := range strings.Fields("initiator debtorName creditorName") {
		if utf8.RuneCountInString(str(v[k])) > 70 {
			return fault(422, "profile-party")
		}
	}
	if utf8.RuneCountInString(str(v["remittance"])) > 140 {
		return fault(422, "profile-remittance")
	}
	for _, k := range []string{"debtor", "creditor"} {
		bic := str(v[k+"Bic"])
		if bic != "" && !regexp.MustCompile(`^[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?$`).MatchString(bic) {
			return fault(422, "profile-bic")
		}
		if !apiIBAN(str(v[k+"Iban"])) {
			return fault(422, "profile-iban")
		}
	}
	return nil
}

func apiPeppolCheck(v M) error {
	issue, due := str(v["issueDate"]), str(v["dueDate"])
	if !apiDay(issue) || !apiDay(due) || issue > due {
		return fault(422, "profile-date")
	}
	if v["currency"] != "EUR" && v["currency"] != "RON" {
		return fault(422, "profile-currency")
	}
	if !slices.Contains([]string{"C62", "HUR", "KGM", "DAY"}, str(v["unitCode"])) {
		return fault(422, "profile-unit")
	}
	countries := strings.Fields("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK")
	ro := regexp.MustCompile(`^RO[0-9]{2,10}$`)
	for _, side := range []string{"seller", "buyer"} {
		country, scheme, endpoint := str(v[side+"Country"]), str(v[side+"Scheme"]), str(v[side+"Endpoint"])
		if !slices.Contains(countries, country) {
			return fault(422, "profile-country")
		}
		if scheme == "0088" {
			if !regexp.MustCompile(`^[0-9]{13}$`).MatchString(endpoint) {
				return fault(422, "profile-gln")
			}
			total := 0
			for i, c := range endpoint {
				total += int(c-'0') * (1 + 2*(i%2))
			}
			if total%10 != 0 {
				return fault(422, "profile-gln")
			}
		} else if scheme != "9947" || country != "RO" || !ro.MatchString(endpoint) {
			return fault(422, "profile-endpoint")
		}
		if vat := str(v[side+"VatId"]); vat != "" {
			if !regexp.MustCompile(`^[A-Z]{2}[A-Z0-9]{2,14}$`).MatchString(vat) || vat[:2] == "GR" ||
				vat[:2] != "EL" && !slices.Contains(countries, vat[:2]) || vat[:2] == "RO" && !ro.MatchString(vat) {
				return fault(422, "profile-vat-id")
			}
		}
	}
	price, _ := apiNumber(v["unitPrice"])
	quantity, _ := apiNumber(v["quantity"])
	rate, _ := apiNumber(v["vatRate"])
	if price.Sign() <= 0 || quantity.Sign() <= 0 || rate.Sign() <= 0 || rate.Cmp(big.NewRat(100, 1)) > 0 {
		return fault(422, "profile-line")
	}
	net, _ := apiNumber(price.Mul(price, quantity).FloatString(2))
	vat, _ := apiNumber(rate.Mul(rate, net).Quo(rate, big.NewRat(100, 1)).FloatString(2))
	total := new(big.Rat).Add(net, vat)
	if net.Sign() <= 0 || total.Cmp(big.NewRat(1000000000000000000, 1)) >= 0 {
		return fault(422, "profile-amount")
	}
	for k, n := range map[string]*big.Rat{"netAmount": net, "vatAmount": vat, "payableAmount": total} {
		if existing := v[k]; existing != nil {
			amount, err := apiNumber(existing)
			if err != nil || n.Cmp(amount) != 0 {
				return fault(422, "profile-total")
			}
		}
		v[k] = n.FloatString(2)
	}
	return nil
}
