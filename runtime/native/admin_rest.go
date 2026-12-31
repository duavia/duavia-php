package main

import (
	"slices"
	"strings"
)

func admContact(label, path, fields, required, method, auth string) M {
	update := path + "/{id}"
	if auth == "X-Shopify-Access-Token" {
		update = path
	}
	return M{"label": label, "fields": strings.Fields(fields), "auth": auth, "operations": M{
		"create": M{"method": "POST", "path": path, "required": strings.Fields(required)},
		"update": M{"method": method, "path": update, "required": []string{}},
	}}
}

var admConnectors = M{
	"salesforce": admContact("Salesforce · Contact", "/services/data/v64.0/sobjects/Contact",
		"FirstName LastName Email Phone MobilePhone Title Department MailingStreet MailingCity "+
			"MailingState MailingPostalCode MailingCountry Description", "LastName", "PATCH", "Bearer"),
	"hubspot": admContact("HubSpot · Contacts", "/crm/objects/2026-09/contacts",
		"properties.firstname properties.lastname properties.email properties.company properties.phone "+
			"properties.mobilephone properties.jobtitle properties.address properties.city properties.country "+
			"properties.zip properties.website properties.hs_legal_basis", "properties.email", "PATCH", "Bearer"),
	"woocommerce": admContact("WooCommerce · Customers", "/wp-json/wc/v3/customers",
		"email first_name last_name billing.first_name billing.last_name billing.address_1 "+
			"billing.address_2 billing.company billing.phone billing.city billing.state billing.postcode "+
			"billing.country shipping.address_1 shipping.city shipping.country", "email", "PUT", "Basic"),
	"shopify": admContact("Shopify · Customer", "/admin/api/2026-10/graphql.json",
		"firstName lastName email phone locale note tags taxExempt", "email", "POST", "X-Shopify-Access-Token"),
	"sap": admContact("SAP S/4HANA · Business Partner", "/sap/opu/odata/sap/API_BUSINESS_PARTNER/A_BusinessPartner",
		"OrganizationBPName1 OrganizationBPName2 OrganizationBPName3 OrganizationBPName4 "+
			"SearchTerm1 SearchTerm2 BusinessPartnerIDByExtSystem BusinessPartnerGrouping AuthorizationGroup", "OrganizationBPName1", "PATCH", "Bearer"),
}

func apiConnectorCheck(mapping M) error {
	connector := obj(admConnectors[admText(mapping["connector"])])
	route := obj(obj(connector["operations"])[admText(mapping["operation"])])
	paths := []string{}
	for _, path := range obj(mapping["fields"]) {
		paths = append(paths, admText(path))
	}
	return require(route != nil && mapping["direction"] == "outbound" && mapping["format"] == "json" &&
		mapping["method"] == route["method"] && mapping["path"] == route["path"] && len(paths) > 0 &&
		apiSubset(paths, apiStrings(connector["fields"])) && apiSubset(apiStrings(route["required"]), paths), "invalid-connector")
}

func (a admRequest) restOptions() (M, error) {
	if a.action == "restProfile" {
		return apiDescribe(a.body["schema"])
	}
	id, err := a.resolve()
	if err != nil {
		return nil, err
	}
	items, err := rows(a.db, `SELECT object_key,direction,operation,method,path,fields,format,root FROM ixl_rest_mappings
        WHERE scope_id=? AND connection_id=? ORDER BY object_key,direction,operation`, a.scope, id)
	if err != nil {
		return nil, err
	}
	for _, item := range items {
		apiUnpack(item)
		delete(item, "compiled")
		if item["format"] == "ngds" {
			item["profile"], err = apiDescribe(item["schema"])
			if err != nil {
				return nil, err
			}
		}
	}
	objects, err := rows(a.db, `SELECT object_key,label,definition FROM ixl_objects
        WHERE status='active' AND definition IS NOT NULL ORDER BY object_key`)
	if err != nil {
		return nil, err
	}
	for _, row := range objects {
		row["definition"] = decode(row["definition"])
	}
	return M{"items": items, "objects": objects, "profiles": apiProfileCatalog(), "connectors": admConnectors}, nil
}

func (a admRequest) catalogOptions() (M, error) {
	objects, err := rows(a.db, `SELECT object_key,definition FROM ixl_objects
        WHERE status='active' AND definition IS NOT NULL ORDER BY object_key`)
	if err != nil {
		return nil, err
	}
	connections, err := rows(a.db, `SELECT connection_id,connection_key,channel,status FROM ixl_connections
        WHERE scope_id=? ORDER BY connection_key`, a.scope)
	if err != nil {
		return nil, err
	}
	result := M{"objects": objects, "connections": connections}
	if slices.Contains(apiStrings(a.actor["roles"]), "Admin") {
		providers := M{}
		for key, item := range admConnectors {
			providers[key] = obj(item)["label"]
		}
		result["connectors"] = providers
		entries, err := rows(a.db, `SELECT DISTINCT connection_id FROM ixl_credentials WHERE scope_id=? AND kind='aws'
            AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
            AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))`, a.scope)
		if err != nil {
			return nil, err
		}
		configured := []string{}
		for _, entry := range entries {
			configured = append(configured, str(entry["connection_id"]))
		}
		result["aws"] = M{"regions": admRegions, "configured": configured}
	}
	return result, nil
}
