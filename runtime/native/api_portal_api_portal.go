package main

import (
	"maps"
	"slices"
)

func (s *Server) apiPortal(scope, conn, action string, payload any) (any, error) {
	item := obj(payload)
	if action == "history" {
		return s.apiHistory(scope, conn, item)
	}
	spec, err := s.apiContract(scope, conn)
	if err != nil {
		return nil, err
	}
	if action == "sdk" {
		return apiSDK(spec, str(payload))
	}
	tools := apiTools(spec, true)
	switch action {
	case "operations":
		result := []M{}
		for _, name := range slices.Sorted(maps.Keys(tools)) {
			result = append(result, tools[name])
		}
		return result, nil
	case "sandbox":
		if !apiSubset(slices.Collect(maps.Keys(item)), []string{"name", "arguments"}) {
			return nil, fault(422, "invalid-document")
		}
		return s.apiSandbox(scope, conn, tools, item)
	case "tests":
		cases := arr(item["cases"])
		if len(item) != 1 || len(cases) < 1 || len(cases) > 20 {
			return nil, fault(422, "invalid-cases")
		}
		results := []M{}
		for _, v := range cases {
			q := obj(v)
			if !apiSubset(slices.Collect(maps.Keys(q)), []string{"name", "arguments", "expect"}) ||
				!slices.Contains([]string{"allowed", "denied", "conflict"}, str(q["expect"])) {
				return nil, fault(422, "invalid-expectation")
			}
			result, err := s.apiSandbox(scope, conn, tools, q)
			if err != nil {
				return nil, err
			}
			actual := "denied"
			if yes(result["conflict"]) {
				actual = "conflict"
			} else if yes(result["allowed"]) {
				actual = "allowed"
			}
			results = append(results, M{"actual": actual, "passed": q["expect"] == actual, "code": result["code"]})
		}
		return M{"results": results}, nil
	}
	return nil, fault(404, "not-found")
}
