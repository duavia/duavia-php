package main

import (
	"maps"
	"slices"
	"strings"
)

var apiDocuments = map[string]string{
	"fhirjson": "HL7 FHIR R4 · JSON", "fhirxml": "HL7 FHIR R4 · XML", "isodoc": "ISO 20022",
	"epcisdoc": "GS1 EPCIS 2.0 · JSON-LD", "epcisxml": "GS1 EPCIS 2.0 · XML", "rosterdoc": "OneRoster 1.2 · REST/JSON",
	"peppoldoc": "Peppol BIS Billing 3 · UBL Invoice", "peppolcredit": "Peppol BIS Billing 3 · UBL CreditNote",
}

var apiAccept = map[string][]string{
	"fhirjson": {"application/json"}, "fhirxml": {"application/xml"}, "epcisdoc": {"application/json"},
	"fhirpatient": {"application/json"}, "fhirorg": {"application/json"}, "fhirpractitioner": {"application/json"},
	"epcis": {"application/json"}, "epcisobject": {"application/json"},
}

func apiMedia(format string) string {
	switch format {
	case "msgpack":
		return "application/msgpack"
	case "xml", "epcisxml", "isodoc", "peppoldoc", "peppolcredit", "peppol", "pain001":
		return "application/xml"
	case "fhirxml":
		return "application/fhir+xml"
	case "fhirjson", "fhirpatient", "fhirorg", "fhirpractitioner":
		return "application/fhir+json"
	case "epcisdoc", "epcis", "epcisobject":
		return "application/ld+json"
	}
	return "application/json"
}

func apiProfileCatalog() M {
	profiles := M{}
	put := func(k, label string, fields, required []string) {
		if fields == nil {
			fields = []string{}
		}
		if required == nil {
			required = []string{}
		}
		profiles[k] = M{"label": label, "fields": fields, "required": required, "media": apiMedia(k)}
	}
	put("ixl", "Duavia IXL · JSON", nil, []string{"id"})
	put("ngds", "ACORD NGDS · JSON Schema", nil, nil)
	for k, label := range apiDocuments {
		put(k, label, []string{"document", "documentId"}, []string{"document"})
		obj(profiles[k])["document"] = true
	}
	for k, label := range apiInsuranceNames {
		fields, required, _ := apiColumns(apiInsurance[k])
		put(k, "Duavia · "+label+" · JSON", slices.Sorted(maps.Keys(fields)), required)
	}
	for k, p := range apiRecords {
		put(k, p.label, apiRecordNames(p.model), p.required)
	}
	for k, p := range apiPayments {
		put(k, p.label, append(slices.Clone(p.required), p.optional...), p.required)
	}
	return profiles
}

func apiProfileSchema(mapping, paths M, required []string) M {
	format := str(mapping["format"])
	entry := obj(apiProfileCatalog()[format])
	result := M{"type": "object"}
	if strings.HasSuffix(apiMedia(format), "xml") {
		result = M{"type": "string", "contentMediaType": apiMedia(format)}
	}
	needs := slices.Clone(apiStrings(entry["required"]))
	if mapping["direction"] == "inbound" {
		for _, k := range required {
			needs = append(needs, str(paths[k]))
		}
	}
	if model := apiInsurance[format]; model != nil {
		result = apiInsuranceShape(model, needs)
	}
	if model, ok := apiRecords[format]; ok {
		result, _ = apiRecordShape(model.model, needs)
	}
	if payment, ok := apiPayments[format]; ok {
		result = payment.root.shape(payment.spaces)
	}
	result["title"], result["x-duavia-profile"] = entry["label"], format
	return result
}

func apiInsuranceShape(schema M, names []string) M {
	props := maps.Clone(obj(schema["properties"]))
	required := slices.Clone(apiStrings(schema["required"]))
	children := map[string][]string{}
	for _, path := range names {
		key, sub, ok := strings.Cut(path, ".")
		if ok {
			children[key] = append(children[key], sub)
		}
		required = append(required, key)
	}
	for k, sub := range children {
		props[k] = apiInsuranceShape(obj(props[k]), sub)
	}
	model := maps.Clone(schema)
	model["properties"] = props
	slices.Sort(required)
	if len(required) > 0 {
		model["required"] = slices.Compact(required)
	}
	return model
}

func apiStandard(format string, raw []byte) (string, error) {
	if len(raw) > 1048576 || len(raw) == 0 {
		return "", apiInvalidProfile
	}
	if strings.HasSuffix(apiMedia(format), "xml") {
		return apiStandardXML(format, raw)
	}
	data, err := apiJSON(raw)
	if err != nil {
		return "", err
	}
	return apiStandardJSON(format, data)
}

func apiProfileRead(mapping M, raw []byte) (M, error) {
	format := str(mapping["format"])
	var values M
	var err error
	switch {
	case format == "ngds" || apiInsurance[format] != nil:
		data, err := apiJSON(raw)
		if err != nil {
			return nil, err
		}
		values, err = apiInsuranceData(mapping, data, true)
		if err != nil {
			return nil, err
		}
	case apiDocuments[format] != "":
		identifier, err := apiStandard(format, raw)
		if err != nil {
			return nil, err
		}
		if obj(mapping["fields"])["id"] != nil && identifier == "" {
			return nil, fault(422, "missing-document-id")
		}
		values = M{"document": string(raw), "documentId": identifier}
	case apiRecords[format].model != nil:
		record := apiRecords[format]
		data, e := apiJSON(raw)
		if e != nil {
			return nil, e
		}
		if _, err = apiStandardJSON(record.standard, data); err != nil {
			return nil, err
		}
		values = M{}
		if err = apiRecordDecode(record.model, data, values); err == nil {
			err = record.validate(values)
		}
	case apiPayments[format].root != nil:
		payment := apiPayments[format]
		if _, err = apiStandard(payment.standard, raw); err != nil {
			return nil, err
		}
		values, err = payment.read(raw)
	default:
		return nil, fault(422, "invalid-format")
	}
	if err != nil {
		return nil, err
	}
	changes := M{}
	for key, path := range obj(mapping["fields"]) {
		if value, ok := values[str(path)]; ok {
			changes[key] = value
		}
	}
	return changes, nil
}
