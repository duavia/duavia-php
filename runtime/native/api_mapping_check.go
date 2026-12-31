package main

import (
	"go/ast"
	"go/parser"
	"maps"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

var apiRuleNames = map[string][]string{
	"formula": {"expr"}, "concat": {"field", "separator"}, "currency": {"from", "to", "rate", "scale"},
	"if": {"equals", "yes", "no"}, "date": {"format"}, "split": {"separator"}, "join": {"separator"}, "mask": {"keep"}, "redact": {},
}

func apiCheckFormula(expr string, fields M) bool {
	if !apiMath.MatchString(expr) || strings.Contains(expr, "/*") || strings.Contains(expr, "//") {
		return false
	}
	node, err := parser.ParseExpr(strings.TrimSpace(expr))
	if err != nil {
		return false
	}
	valid := true
	ast.Inspect(node, func(n ast.Node) bool {
		if n == nil {
			return true
		}
		switch v := n.(type) {
		case *ast.Ident:
			valid = valid && v.Name != "id" && fields[v.Name] != nil
		case *ast.BasicLit:
			_, err := apiNumber(v.Value)
			valid = valid && err == nil
		case *ast.BinaryExpr:
			valid = valid && slices.Contains([]string{"+", "-", "*", "/"}, v.Op.String())
		case *ast.UnaryExpr:
			valid = valid && v.Op.String() == "-"
		case *ast.ParenExpr:
		default:
			valid = false
		}
		return valid
	})
	return valid
}

func apiCheckTransforms(mapping M) error {
	fields := obj(mapping["fields"])
	rules := obj(mapping["transforms"])
	outbound := mapping["direction"] == "outbound"
	if fields == nil || !outbound && mapping["direction"] != "inbound" || mapping["format"] != "json" {
		return apiTransformFault
	}
	if _, present := mapping["transforms"]; present && rules == nil {
		return apiTransformFault
	}
	for key, value := range rules {
		spec := obj(value)
		op := str(spec["op"])
		names, ok := apiRuleNames[op]
		if !ok || fields[key] == nil || key == "id" || len(spec) != len(names)+1 {
			return apiTransformFault
		}
		for _, k := range names {
			if k == "keep" || k == "scale" {
				if jsonText(spec[k]) != str(num(spec[k])) {
					return apiTransformFault
				}
			} else if text, ok := spec[k].(string); !ok || utf8.RuneCountInString(text) > 256 {
				return apiTransformFault
			}
		}
		switch op {
		case "formula":
			if !apiCheckFormula(str(spec["expr"]), fields) {
				return apiTransformFault
			}
		case "concat":
			if spec["field"] == "id" || fields[str(spec["field"])] == nil {
				return apiTransformFault
			}
		case "currency":
			currency := regexp.MustCompile(`^[A-Z]{3}$`)
			rate, err := apiNumber(spec["rate"])
			if err != nil || rate.Sign() <= 0 || num(spec["scale"]) < 0 || num(spec["scale"]) > 12 || spec["from"] == spec["to"] ||
				!currency.MatchString(str(spec["from"])) || !currency.MatchString(str(spec["to"])) {
				return apiTransformFault
			}
		case "date":
			if apiDates[str(spec["format"])] == "" {
				return apiTransformFault
			}
		case "split", "join":
			if outbound != (op == "split") || spec["separator"] == "" || utf8.RuneCountInString(str(spec["separator"])) > 16 {
				return apiTransformFault
			}
		case "mask", "redact":
			if !outbound || op == "mask" && (num(spec["keep"]) < 1 || num(spec["keep"]) > 16) {
				return fault(422, "invalid-mask")
			}
		}
	}
	if _, ok := mapping["connector"]; ok {
		return apiConnectorCheck(mapping)
	}
	return nil
}

func apiValidateMapping(db DB, mapping M) error {
	fields := obj(mapping["fields"])
	if _, err := apiTree(fields); err != nil {
		return err
	}
	_, connector := mapping["connector"]
	_, transforms := mapping["transforms"]
	if connector || transforms {
		return apiCheckTransforms(mapping)
	}
	format := str(mapping["format"])
	if fields == nil {
		return apiFieldError
	}
	if format == "json" || format == "xml" || format == "msgpack" {
		return nil
	}
	if mapping["method"] == "DELETE" || str(mapping["root"]) != "" {
		return fault(422, "invalid-format")
	}
	if format == "ixl" {
		for _, path := range fields {
			if strings.Contains(str(path), ".") {
				return apiFieldError
			}
		}
		return require(fields["id"] == "id", "invalid-fields")
	}
	entry := obj(apiProfileCatalog()[format])
	if entry == nil {
		return fault(422, "invalid-format")
	}
	if format == "ngds" {
		var err error
		entry, err = apiDescribe(mapping["schema"])
		if err != nil {
			return err
		}
	}
	paths := []string{}
	for _, v := range fields {
		paths = append(paths, str(v))
	}
	if !apiSubset(paths, apiStrings(entry["fields"])) || mapping["direction"] == "outbound" && !apiSubset(apiStrings(entry["required"]), paths) {
		return apiFieldError
	}
	if apiDocuments[format] == "" {
		return nil
	}
	inbound := mapping["direction"] == "inbound"
	if fields["id"] != nil && (!inbound || fields["id"] != "documentId") {
		return apiFieldError
	}
	if inbound && mapping["operation"] == "delete" {
		return nil
	}
	def, err := apiDefinition(db, str(mapping["object_key"]))
	if err != nil {
		return err
	}
	columns := apiFields(def)
	documents := maps.Clone(fields)
	delete(documents, "id")
	if len(documents) != 1 {
		return apiFieldError
	}
	for k, path := range documents {
		if path != "document" || columns[k]["type"] != "string" || columns[k]["mapping"] != nil {
			return apiFieldError
		}
	}
	return nil
}
