package main

import (
	"maps"
	"slices"
	"strings"
)

type apiConstant string
type apiSingle struct{ entry any }
type apiRecordFormat struct {
	label, standard string
	model           M
	required        []string
}

func apiMerge(base, extra M) M { m := maps.Clone(base); maps.Copy(m, extra); return m }
func apiNames(names string) M {
	props := M{}
	for _, k := range strings.Fields(names) {
		props[k] = k
	}
	return props
}

var apiRecords = func() map[string]apiRecordFormat {
	base := M{
		"id": "id", "active": "active",
		"meta":       M{"versionId": "versionId", "lastUpdated": "lastUpdated", "source": "metaSource", "profile": apiSingle{"profile"}},
		"identifier": apiSingle{M{"use": "identifierUse", "system": "identifierSystem", "value": "identifierValue"}},
		"telecom":    apiSingle{M{"system": "telecomSystem", "value": "telecomValue", "use": "telecomUse"}},
		"address": apiSingle{apiMerge(apiNames("city district state postalCode country"), M{
			"use": "addressUse", "type": "addressType", "text": "addressText", "line": apiSingle{"addressLine"},
		})},
	}
	person := M{
		"name": apiSingle{M{"use": "nameUse", "text": "nameText", "family": "family", "given": apiSingle{"given"},
			"prefix": apiSingle{"prefix"}, "suffix": apiSingle{"suffix"}}},
		"gender": "gender", "birthDate": "birthDate",
	}
	patient := apiMerge(person, apiNames("deceasedBoolean deceasedDateTime multipleBirthBoolean"))
	patient["managingOrganization"] = M{"reference": "organizationReference", "display": "organizationDisplay"}
	org := M{"name": "name", "alias": apiSingle{"alias"}, "partOf": M{"reference": "parentReference", "display": "parentDisplay"}}
	resource := func(kind string, parts M) apiRecordFormat {
		model := apiMerge(base, parts)
		model["resourceType"] = apiConstant(kind)
		return apiRecordFormat{"HL7 FHIR R4 " + kind, "fhirjson", model, nil}
	}
	const context = apiConstant("https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld")
	event := apiMerge(apiNames("eventTime eventTimeZoneOffset eventID recordTime action bizStep disposition certificationInfo"), M{
		"type": apiConstant("ObjectEvent"), "epcList": apiSingle{"epc"}, "readPoint": M{"id": "readPoint"}, "bizLocation": M{"id": "bizLocation"},
	})
	document := apiMerge(apiNames("creationDate instanceIdentifier sender receiver"), M{
		"@context": context, "type": apiConstant("EPCISDocument"), "schemaVersion": apiConstant("2.0"), "id": "documentId",
		"epcisBody": M{"eventList": apiSingle{event}},
	})
	mandatory := strings.Fields("eventTime eventTimeZoneOffset epc action")
	reference := func(prefix, kind string) M {
		return M{"href": prefix + "Href", "sourcedId": prefix + "SourcedId", "type": apiConstant(kind)}
	}
	organization := apiMerge(apiNames("name type identifier"), M{
		"parent": reference("parent", "org"), "children": apiSingle{reference("child", "org")},
	})
	course := apiMerge(apiNames("title courseCode"), M{
		"org": reference("org", "org"), "schoolYear": reference("schoolYear", "academicSession"),
		"grades": apiSingle{"grade"}, "subjects": apiSingle{"subject"}, "subjectCodes": apiSingle{"subjectCode"},
	})
	user := apiNames("userMasterIdentifier username enabledUser givenName familyName middleName preferredFirstName preferredMiddleName preferredLastName pronouns identifier email sms phone")
	user["roles"] = apiSingle{apiMerge(apiNames("roleType role beginDate endDate userProfile"), M{"org": reference("org", "org")})}
	user["primaryOrg"], user["grades"] = reference("primaryOrg", "org"), apiSingle{"grade"}
	entry := func(kind string, fields M, required string) apiRecordFormat {
		common := "sourcedId status dateLastModified "
		return apiRecordFormat{"OneRoster 1.2 " + strings.ToUpper(kind[:1]) + kind[1:], "rosterdoc",
			M{kind: apiMerge(apiNames(common), fields)}, strings.Fields(common + required)}
	}
	return map[string]apiRecordFormat{
		"fhirpatient": resource("Patient", patient), "fhirorg": resource("Organization", org), "fhirpractitioner": resource("Practitioner", person),
		"epcis":        {"GS1 EPCIS 2.0 EPCISDocument", "epcisdoc", document, append([]string{"creationDate"}, mandatory...)},
		"epcisobject":  {"GS1 EPCIS 2.0 ObjectEvent", "epcisdoc", apiMerge(event, M{"@context": context}), mandatory},
		"rosterorg":    entry("org", organization, "name type identifier"),
		"rostercourse": entry("course", course, "title courseCode"),
		"rosteruser":   entry("user", user, "enabledUser givenName familyName roleType role orgHref orgSourcedId"),
	}
}()

func apiRecordNames(model any) []string {
	names := []string{}
	switch item := model.(type) {
	case apiSingle:
		return apiRecordNames(item.entry)
	case string:
		return []string{item}
	case M:
		for _, v := range item {
			names = append(names, apiRecordNames(v)...)
		}
	}
	slices.Sort(names)
	return names
}

func apiRecordBoolean(key string) bool {
	return key == "active" || key == "deceasedBoolean" || key == "multipleBirthBoolean"
}

func apiRecordShape(model any, required []string) (M, bool) {
	switch item := model.(type) {
	case string:
		base := "string"
		if apiRecordBoolean(item) {
			base = "boolean"
		}
		return M{"type": base, "x-field": item}, slices.Contains(required, item)
	case apiConstant:
		return M{"const": string(item)}, true
	case apiSingle:
		schema, needed := apiRecordShape(item.entry, required)
		return apiArray(schema, 1), needed
	}
	fields := M{}
	names := []string{}
	mandatory := false
	for k, node := range obj(model) {
		schema, needed := apiRecordShape(node, required)
		fields[k] = schema
		if needed {
			names = append(names, k)
			if _, fixed := node.(apiConstant); !fixed {
				mandatory = true
			}
		}
	}
	return apiObject(fields, names...), mandatory
}

func apiRecordEncode(model any, data M) any {
	switch item := model.(type) {
	case string:
		return data[item]
	case apiSingle:
		v := apiRecordEncode(item.entry, data)
		if v == nil {
			return nil
		}
		return []any{v}
	}
	node := M{}
	for k, sub := range obj(model) {
		if _, fixed := sub.(apiConstant); fixed {
			continue
		}
		if value := apiRecordEncode(sub, data); value != nil {
			node[k] = value
		}
	}
	if len(node) == 0 {
		return nil
	}
	for k, sub := range obj(model) {
		if fixed, ok := sub.(apiConstant); ok {
			node[k] = string(fixed)
		}
	}
	return node
}

func apiRecordDecode(model, value any, data M) error {
	switch item := model.(type) {
	case string:
		if value == nil {
			return apiInvalidProfile
		}
		data[item] = value
		return nil
	case apiSingle:
		if len(arr(value)) != 1 {
			return fault(422, "profile-cardinality")
		}
		return apiRecordDecode(item.entry, arr(value)[0], data)
	case apiConstant:
		if value == string(item) || strings.HasPrefix(string(item), "https://") && len(arr(value)) == 1 && arr(value)[0] == string(item) {
			return nil
		}
		return fault(422, "profile-constant")
	}
	if obj(value) == nil || !apiSubset(slices.Collect(maps.Keys(obj(value))), slices.Collect(maps.Keys(obj(model)))) {
		return apiFieldError
	}
	size := len(data)
	for k, sub := range obj(model) {
		v, present := obj(value)[k]
		if _, fixed := sub.(apiConstant); fixed || present {
			if err := apiRecordDecode(sub, v, data); err != nil {
				return err
			}
		}
	}
	return require(len(data) > size, "profile-required")
}
