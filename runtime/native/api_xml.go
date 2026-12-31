package main

import (
	"bytes"
	"encoding/json"
	"encoding/xml"
	"io"
	"math/big"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

var apiXMLName = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_-]{0,95}$`)
var apiXMLBad = regexp.MustCompile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\ufffe\uffff]")
var apiMalformed = fault(400, "malformed-payload")

const apiXSI = "http://www.w3.org/2001/XMLSchema-instance"

type apiNode struct {
	xml.Name
	Attr []xml.Attr
	Kids []*apiNode
	Text string
}

func (n *apiNode) child(names ...string) *apiNode {
	for _, name := range names {
		if n == nil {
			return nil
		}
		var next *apiNode
		for _, kid := range n.Kids {
			if kid.Local == name || name == "*" {
				next = kid
				break
			}
		}
		n = next
	}
	return n
}

func (n *apiNode) text(names ...string) string {
	if item := n.child(names...); item != nil {
		return item.Text
	}
	return ""
}

func (n *apiNode) attr(key string) string {
	if n != nil {
		for _, a := range n.Attr {
			if a.Name.Local == key {
				return a.Value
			}
		}
	}
	return ""
}

func apiParseXML(raw []byte) (*apiNode, error) {
	if !utf8.Valid(raw) {
		return nil, apiMalformed
	}
	decoder := xml.NewDecoder(bytes.NewReader(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf})))
	root := &apiNode{}
	stack := []*apiNode{root}
	text := []*strings.Builder{{}}
	for {
		t, err := decoder.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, apiMalformed
		}
		index := len(stack) - 1
		switch v := t.(type) {
		case xml.Directive:
			return nil, apiMalformed
		case xml.StartElement:
			if len(stack) > 128 {
				return nil, apiMalformed
			}
			node := &apiNode{Name: v.Name, Attr: slices.Clone(v.Attr)}
			stack[index].Kids = append(stack[index].Kids, node)
			stack = append(stack, node)
			text = append(text, new(strings.Builder))
		case xml.EndElement:
			if index == 0 {
				return nil, apiMalformed
			}
			stack[index].Text = text[index].String()
			stack = stack[:index]
			text = text[:index]
		case xml.CharData:
			text[index].Write(v)
		}
	}
	if len(stack) != 1 || len(root.Kids) != 1 || strings.TrimSpace(text[0].String()) != "" {
		return nil, apiMalformed
	}
	return root.Kids[0], nil
}

func apiXMLValue(node *apiNode, path string, types M) (any, error) {
	if node.Name.Space != "" || !apiXMLName.MatchString(node.Local) {
		return nil, apiMalformed
	}
	nilAttr := false
	for _, a := range node.Attr {
		if a.Name.Space == "xmlns" || a.Name.Local == "xmlns" {
			continue
		}
		if a.Name.Space != apiXSI || a.Name.Local != "nil" || a.Value != "true" || nilAttr {
			return nil, apiMalformed
		}
		nilAttr = true
	}
	if nilAttr {
		if len(node.Kids) != 0 || node.Text != "" {
			return nil, apiMalformed
		}
		return nil, nil
	}
	if len(node.Kids) > 0 || path == "" {
		if strings.TrimSpace(node.Text) != "" {
			return nil, apiMalformed
		}
		result := M{}
		for _, child := range node.Kids {
			if _, exists := result[child.Local]; exists {
				return nil, apiMalformed
			}
			item, err := apiXMLValue(child, strings.TrimPrefix(path+"."+child.Local, "."), types)
			if err != nil {
				return nil, err
			}
			result[child.Local] = item
		}
		return result, nil
	}
	switch types[path] {
	case "integer":
		n, ok := new(big.Int).SetString(node.Text, 10)
		if !ok || len(node.Text) > 21 || strings.HasPrefix(node.Text, "+") {
			return nil, apiMalformed
		}
		return json.Number(n.String()), nil
	case "boolean":
		if node.Text != "true" && node.Text != "false" {
			return nil, apiMalformed
		}
		return node.Text == "true", nil
	}
	return node.Text, nil
}

func apiReadXML(mapping, def M, raw []byte) (M, error) {
	root, err := apiParseXML(raw)
	if err != nil {
		return nil, err
	}
	if root.Local != mapping["root"] {
		return nil, fault(422, "invalid-xml-root")
	}
	types := M{}
	for k, f := range apiFields(def) {
		if v, ok := obj(mapping["fields"])[k]; ok {
			types[str(v)] = f["type"]
		}
	}
	result, err := apiXMLValue(root, "", types)
	if err != nil || obj(result) == nil {
		return nil, apiMalformed
	}
	return obj(result), nil
}
