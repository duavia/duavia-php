package main

import (
	"encoding/json"
)

func apiProfileWrite(mapping, data M) ([]byte, error) {
	format := str(mapping["format"])
	if format == "ngds" || apiInsurance[format] != nil {
		doc, err := apiInsuranceData(mapping, data, false)
		if err != nil {
			return nil, err
		}
		return json.Marshal(doc)
	}
	for key, item := range data {
		if item == nil {
			delete(data, key)
		}
	}
	var raw []byte
	var err error
	switch {
	case apiDocuments[format] != "":
		text, ok := data["document"].(string)
		if !ok {
			return nil, fault(422, "missing-document")
		}
		raw = []byte(text)
	case apiRecords[format].model != nil:
		record := apiRecords[format]
		if err = record.validate(data); err != nil {
			return nil, err
		}
		raw, err = json.Marshal(apiRecordEncode(record.model, data))
		format = record.standard
	case apiPayments[format].root != nil:
		payment := apiPayments[format]
		raw, err = payment.write(data)
		format = payment.standard
	default:
		return nil, fault(422, "invalid-format")
	}
	if err != nil {
		return nil, err
	}
	_, err = apiStandard(format, raw)
	return raw, err
}
