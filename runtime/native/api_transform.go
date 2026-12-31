package main

import (
	"go/ast"
	"go/parser"
	gotoken "go/token"
	"math/big"
	"regexp"
	"strings"
	"time"
)

var apiDates = map[string]string{"YYYY-MM-DD": "2006-01-02", "DD.MM.YYYY": "02.01.2006", "DD/MM/YYYY": "02/01/2006", "YYYYMMDD": "20060102"}
var apiMath = regexp.MustCompile(`^[a-zA-Z0-9_(). +*/-]{1,256}$`)
var apiTransformFault = fault(422, "invalid-transform")

func apiNumber(v any) (*big.Rat, error) {
	value := str(v)
	if len(value) > 132 || !apiDecimal.MatchString(value) {
		return nil, apiTransformFault
	}
	n, ok := new(big.Rat).SetString(value)
	if !ok {
		return nil, apiTransformFault
	}
	return n, nil
}

func apiCalculate(node ast.Expr, data M, depth int) (*big.Rat, error) {
	if depth > 12 {
		return nil, apiTransformFault
	}
	switch term := node.(type) {
	case *ast.Ident:
		return apiNumber(data[term.Name])
	case *ast.BasicLit:
		return apiNumber(term.Value)
	case *ast.ParenExpr:
		return apiCalculate(term.X, data, depth+1)
	case *ast.UnaryExpr:
		if term.Op != gotoken.SUB {
			return nil, apiTransformFault
		}
		value, err := apiCalculate(term.X, data, depth+1)
		if err != nil {
			return nil, err
		}
		return value.Neg(value), nil
	case *ast.BinaryExpr:
		a, err := apiCalculate(term.X, data, depth+1)
		if err != nil {
			return nil, err
		}
		b, err := apiCalculate(term.Y, data, depth+1)
		if err != nil {
			return nil, err
		}
		switch term.Op {
		case gotoken.ADD:
			return a.Add(a, b), nil
		case gotoken.SUB:
			return a.Sub(a, b), nil
		case gotoken.MUL:
			return a.Mul(a, b), nil
		case gotoken.QUO:
			if b.Sign() != 0 {
				return a.Quo(a, b), nil
			}
		}
	}
	return nil, apiTransformFault
}

func apiConvert(rule M, value any, data, field M, inbound bool) (any, error) {
	op, sep := str(rule["op"]), str(rule["separator"])
	switch op {
	case "concat":
		other := data[str(rule["field"])]
		if other == nil {
			return nil, apiTransformFault
		}
		return str(value) + sep + str(other), nil
	case "if":
		if str(value) == str(rule["equals"]) {
			return rule["yes"], nil
		}
		return rule["no"], nil
	case "date":
		format := apiDates[str(rule["format"])]
		if format == "" {
			return nil, apiTransformFault
		}
		from, to := "2006-01-02", format
		if inbound {
			from, to = to, from
		} else if strings.Contains(str(value), "T") {
			from = time.RFC3339Nano
		}
		dt, err := time.Parse(from, str(value))
		if err != nil {
			return nil, apiTransformFault
		}
		return dt.Format(to), nil
	case "split":
		text, ok := value.(string)
		if !ok || sep == "" || strings.Count(text, sep) >= 4096 {
			return nil, apiTransformFault
		}
		return strings.Split(text, sep), nil
	case "join":
		if arr(value) == nil || len(arr(value)) > 4096 || sep == "" {
			return nil, apiTransformFault
		}
		return strings.Join(apiStrings(value), sep), nil
	case "currency":
		v, err := apiNumber(value)
		if err != nil {
			return nil, err
		}
		rate, err := apiNumber(rule["rate"])
		if err != nil || rate.Sign() <= 0 {
			return nil, apiTransformFault
		}
		scale := num(rule["scale"])
		if scale < 0 || scale > 12 {
			return nil, apiTransformFault
		}
		return v.Mul(v, rate).FloatString(scale), nil
	case "formula":
		formula := strings.TrimSpace(str(rule["expr"]))
		if !apiMath.MatchString(formula) || strings.Contains(formula, "//") || strings.Contains(formula, "/*") {
			return nil, apiTransformFault
		}
		expr, err := parser.ParseExpr(formula)
		if err != nil {
			return nil, apiTransformFault
		}
		v, err := apiCalculate(expr, data, 0)
		if err != nil {
			return nil, err
		}
		if field["type"] == "integer" && !v.IsInt() {
			return nil, apiTransformFault
		}
		if field["scale"] != nil {
			scale := num(field["scale"])
			if scale < 0 || scale > 130 {
				return nil, apiTransformFault
			}
			return v.FloatString(scale), nil
		}
		return strings.TrimRight(strings.TrimRight(v.FloatString(130), "0"), "."), nil
	}
	return nil, apiTransformFault
}
