package main

import (
	"maps"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"time"
)

func apiURI(value string) bool {
	parsed, err := url.Parse(value)
	if err != nil || parsed.Scheme == "" || strings.ContainsAny(value, " \n\t\r") {
		return false
	}
	if parsed.Scheme == "http" || parsed.Scheme == "https" {
		return parsed.Hostname() != "" && parsed.User == nil && parsed.Port() != "0"
	}
	return parsed.Opaque != "" || parsed.Path != ""
}

func apiDay(value string) bool {
	day, err := time.Parse("2006-01-02", value)
	return err == nil && day.Year() > 0
}

func apiInstant(value string) bool {
	dt, err := time.Parse(time.RFC3339Nano, value)
	_, offset := dt.Zone()
	return err == nil && dt.Year() > 0 && offset >= -50400 && offset <= 50400
}

func (record apiRecordFormat) validate(values M) error {
	keys := slices.Collect(maps.Keys(values))
	if len(keys) == 0 || !apiSubset(record.required, keys) || !apiSubset(keys, apiRecordNames(record.model)) {
		return fault(422, "profile-required")
	}
	for k, v := range values {
		if apiRecordBoolean(k) {
			if _, ok := v.(bool); !ok {
				return fault(422, "profile-boolean")
			}
			continue
		}
		text, ok := v.(string)
		if !ok || strings.TrimSpace(text) == "" || apiXMLBad.MatchString(text) {
			return fault(422, "profile-field")
		}
		if record.standard == "rosterdoc" && strings.ContainsAny(text, "\r\n\t") {
			return fault(422, "profile-field")
		}
	}
	switch record.standard {
	case "rosterdoc":
		return apiRosterValues(values)
	case "fhirjson":
		return apiFHIRValues(values, record.model["resourceType"] == apiConstant("Organization"))
	case "epcisdoc":
		return apiEPCISValues(values)
	}
	return apiInvalidProfile
}

func apiFHIRValues(values M, org bool) error {
	codes := map[string]string{
		"identifierUse": "usual official temp secondary old", "telecomSystem": "phone fax email pager url sms other",
		"telecomUse": "home work temp old mobile", "addressUse": "home work temp old billing", "addressType": "postal physical both",
		"nameUse": "usual official temp nickname anonymous old maiden", "gender": "male female other unknown",
	}
	for k, list := range codes {
		if v := values[k]; v != nil && !slices.Contains(strings.Fields(list), str(v)) {
			return fault(422, "profile-code")
		}
	}
	for _, k := range []string{"id", "versionId"} {
		if v := values[k]; v != nil && !regexp.MustCompile(`^[A-Za-z0-9.-]{1,64}$`).MatchString(str(v)) {
			return fault(422, "profile-id")
		}
	}
	for _, k := range []string{"identifierSystem", "metaSource", "profile", "parentReference", "organizationReference"} {
		if values[k] == nil {
			continue
		}
		text := str(values[k])
		if strings.HasSuffix(k, "Reference") && regexp.MustCompile(`^(?:#|Organization/)[A-Za-z0-9.-]{1,64}$`).MatchString(text) {
			continue
		}
		if k == "profile" {
			uri, version, ok := strings.Cut(text, "|")
			if ok && (version == "" || strings.ContainsAny(version, "| \t\n\r")) {
				return fault(422, "profile-uri")
			}
			text = uri
		}
		if !apiURI(text) {
			return fault(422, "profile-uri")
		}
	}
	if values["lastUpdated"] != nil && !apiInstant(str(values["lastUpdated"])) {
		return fault(422, "profile-date")
	}
	if (values["identifierSystem"] != nil || values["identifierUse"] != nil) && values["identifierValue"] == nil {
		return fault(422, "profile-required")
	}
	if (values["telecomSystem"] != nil || values["telecomValue"] != nil || values["telecomUse"] != nil) &&
		(values["telecomSystem"] == nil || values["telecomValue"] == nil) {
		return fault(422, "profile-required")
	}
	if org && (values["name"] == nil && values["identifierValue"] == nil || values["telecomUse"] == "home" || values["addressUse"] == "home") {
		return apiInvalidProfile
	}
	if values["deceasedBoolean"] != nil && values["deceasedDateTime"] != nil {
		return fault(422, "profile-choice")
	}
	for _, k := range []string{"birthDate", "deceasedDateTime"} {
		if values[k] == nil {
			continue
		}
		text := str(values[k])
		if k == "deceasedDateTime" && apiInstant(text) {
			continue
		}
		if len(text) == 4 {
			text += "-01"
		}
		if len(text) == 7 {
			text += "-01"
		}
		if !apiDay(text) {
			return fault(422, "profile-date")
		}
	}
	return nil
}

func apiRosterValues(values M) error {
	dt := str(values["dateLastModified"])
	t, _ := time.Parse(time.RFC3339Nano, dt)
	_, offset := t.Zone()
	if !apiInstant(dt) || offset != 0 {
		return fault(422, "profile-date")
	}
	if values["status"] != "active" && values["status"] != "tobedeleted" {
		return fault(422, "profile-code")
	}
	codes := map[string]string{
		"role": "aide counselor districtAdministrator guardian parent principal proctor relative siteAdministrator student systemAdministrator teacher",
		"type": "department district local national school state",
	}
	for k, list := range codes {
		if v := values[k]; v != nil && !slices.Contains(strings.Fields(list), str(v)) && !regexp.MustCompile(`^ext:[A-Za-z0-9._-]+$`).MatchString(str(v)) {
			return fault(422, "profile-code")
		}
	}
	for _, prefix := range strings.Fields("org primaryOrg parent child schoolYear") {
		href, ref := values[prefix+"Href"], values[prefix+"SourcedId"]
		if (href == nil) != (ref == nil) || href != nil && !apiURI(str(href)) {
			return fault(422, "profile-reference")
		}
	}
	if v := values["enabledUser"]; v != nil {
		if v != "true" && v != "false" || values["roleType"] != "primary" && values["roleType"] != "secondary" {
			return fault(422, "profile-code")
		}
		if values["userProfile"] != nil && !apiURI(str(values["userProfile"])) {
			return fault(422, "profile-uri")
		}
		a, b := str(values["beginDate"]), str(values["endDate"])
		if a != "" && !apiDay(a) || b != "" && (!apiDay(b) || a > b) {
			return fault(422, "profile-date")
		}
	}
	return nil
}
