package main

import (
	"bytes"
	"encoding/xml"
	"maps"
	"slices"
	"strings"
	"unicode/utf8"
)

func (p apiPayment) prepare(data M) error {
	keys := slices.Collect(maps.Keys(data))
	if !apiSubset(p.required, keys) || !apiSubset(keys, append(slices.Clone(p.required), p.optional...)) {
		return apiFieldError
	}
	for key, v := range data {
		text, ok := v.(string)
		if scale, number := p.scales[key]; number {
			text = str(v)
			whole, fraction, _ := strings.Cut(text, ".")
			if len(whole) > 18 || len(fraction) > scale || !apiDecimal.MatchString(text) || strings.HasPrefix(text, "-") {
				return fault(422, "profile-number")
			}
			data[key] = text
		} else if !ok {
			return apiFieldError
		}
		if strings.TrimSpace(text) == "" || utf8.RuneCountInString(text) > 1024 || apiXMLBad.MatchString(text) || strings.Contains(text, "\r") {
			return apiFieldError
		}
	}
	if p.standard == "isodoc" {
		return apiPainCheck(data)
	}
	return apiPeppolCheck(data)
}

func (p apiPayment) read(raw []byte) (M, error) {
	root, err := apiParseXML(raw)
	if err != nil {
		return nil, err
	}
	values := M{}
	match := func(name, value string) bool {
		if !strings.HasPrefix(name, "$") {
			return name == value
		}
		k := name[1:]
		if old, ok := values[k]; ok && old != value {
			if _, numeric := p.scales[k]; !numeric {
				return false
			}
			a, err := apiNumber(old)
			if err != nil {
				return false
			}
			b, err := apiNumber(value)
			if err != nil || a.Cmp(b) != 0 {
				return false
			}
		}
		values[k] = value
		return true
	}
	var visit func(*apiElement, *apiNode) error
	visit = func(spec *apiElement, n *apiNode) error {
		_, name, ns := spec.qualified(p.spaces)
		if name != n.Local || ns != n.Space {
			return apiInvalidProfile
		}
		seen := M{}
		for _, attr := range n.Attr {
			if attr.Name.Space == "xmlns" || attr.Name.Local == "xmlns" {
				continue
			}
			k := attr.Name.Local
			if attr.Name.Space != "" || spec.attrs[k] == "" || seen[k] != nil || !match(spec.attrs[k], attr.Value) {
				return apiInvalidProfile
			}
			seen[k] = true
		}
		if len(seen) != len(spec.attrs) {
			return apiInvalidProfile
		}
		if len(spec.children) == 0 {
			if len(n.Kids) != 0 || !match(spec.value, n.Text) {
				return apiInvalidProfile
			}
			return nil
		}
		if strings.TrimSpace(n.Text) != "" {
			return apiInvalidProfile
		}
		index := 0
		for _, child := range spec.children {
			_, tag, space := child.qualified(p.spaces)
			if index == len(n.Kids) || n.Kids[index].Local != tag || n.Kids[index].Space != space {
				if child.when == "" {
					return apiInvalidProfile
				}
				continue
			}
			if err := visit(child, n.Kids[index]); err != nil {
				return err
			}
			index++
		}
		return require(index == len(n.Kids), "profile-cardinality")
	}
	if err = visit(p.root, root); err != nil {
		return nil, err
	}
	return values, p.prepare(values)
}

func (p apiPayment) write(data M) ([]byte, error) {
	if err := p.prepare(data); err != nil {
		return nil, err
	}
	var buffer bytes.Buffer
	buffer.WriteString(xml.Header)
	writer := xml.NewEncoder(&buffer)
	resolve := func(value string) string {
		if strings.HasPrefix(value, "$") {
			return str(data[value[1:]])
		}
		return value
	}
	var visit func(*apiElement) error
	visit = func(item *apiElement) error {
		if item.when != "" && data[item.when] == nil {
			return nil
		}
		start := xml.StartElement{Name: xml.Name{Local: item.name}}
		if item == p.root {
			for _, prefix := range slices.Sorted(maps.Keys(p.spaces)) {
				attr := "xmlns"
				if prefix != "" {
					attr += ":" + prefix
				}
				start.Attr = append(start.Attr, xml.Attr{Name: xml.Name{Local: attr}, Value: p.spaces[prefix]})
			}
		}
		for k, v := range item.attrs {
			start.Attr = append(start.Attr, xml.Attr{Name: xml.Name{Local: k}, Value: resolve(v)})
		}
		if err := writer.EncodeToken(start); err != nil {
			return err
		}
		if item.value != "" {
			if err := writer.EncodeToken(xml.CharData(resolve(item.value))); err != nil {
				return err
			}
		}
		for _, child := range item.children {
			if err := visit(child); err != nil {
				return err
			}
		}
		return writer.EncodeToken(start.End())
	}
	if err := visit(p.root); err != nil {
		return nil, err
	}
	if err := writer.Close(); err != nil {
		return nil, err
	}
	return buffer.Bytes(), nil
}
