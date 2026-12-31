package main

import (
	"bytes"
	"encoding/xml"
	"maps"
	"slices"
)

func apiWriteXML(root string, data M) ([]byte, error) {
	var buf bytes.Buffer
	buf.WriteString(xml.Header)
	writer := xml.NewEncoder(&buf)
	var add func(string, any) error
	add = func(name string, v any) error {
		if !apiXMLName.MatchString(name) {
			return apiFieldError
		}
		start := xml.StartElement{Name: xml.Name{Local: name}}
		if v == nil {
			start.Attr = []xml.Attr{{Name: xml.Name{Space: apiXSI, Local: "nil"}, Value: "true"}}
		}
		if err := writer.EncodeToken(start); err != nil {
			return err
		}
		if fields := obj(v); fields != nil {
			for _, k := range slices.Sorted(maps.Keys(fields)) {
				if err := add(k, fields[k]); err != nil {
					return err
				}
			}
		} else if v != nil {
			if apiXMLBad.MatchString(str(v)) {
				return fault(422, "xml-character")
			}
			if err := writer.EncodeToken(xml.CharData(str(v))); err != nil {
				return err
			}
		}
		return writer.EncodeToken(start.End())
	}
	if err := add(root, data); err != nil {
		return nil, err
	}
	if err := writer.Close(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
