package main

import (
	"regexp"
	"slices"
	"strings"
)

func apiEPCISValues(values M) error {
	if !slices.Contains([]string{"OBSERVE", "ADD", "DELETE"}, str(values["action"])) {
		return fault(422, "profile-code")
	}
	if !regexp.MustCompile(`^[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00)$`).MatchString(str(values["eventTimeZoneOffset"])) {
		return fault(422, "profile-offset")
	}
	for _, k := range strings.Fields("creationDate eventTime recordTime") {
		if v := values[k]; v != nil && !apiInstant(str(v)) {
			return fault(422, "profile-date")
		}
	}
	for _, k := range strings.Fields("epc eventID documentId readPoint bizLocation certificationInfo") {
		if v := values[k]; v != nil && !apiURI(str(v)) {
			return fault(422, "profile-uri")
		}
	}
	codes := map[string]string{
		"bizStep":     "accepting arriving assembling collecting commissioning consigning creating_class_instance cycle_counting decommissioning departing destroying disassembling dispensing encoding entering_exiting holding inspecting installing killing loading other packing picking receiving removing repackaging repairing replacing reserving retail_selling shipping staging_outbound stock_taking stocking storing transporting unloading unpacking void_shipping sensor_reporting sampling",
		"disposition": "active container_closed damaged destroyed dispensed disposed encoded expired in_progress in_transit inactive no_pedigree_match non_sellable_other partially_dispensed recalled reserved retail_sold returned sellable_accessible sellable_not_accessible stolen unknown available completeness_verified completeness_inferred conformant container_open mismatch_instance mismatch_class mismatch_quantity needs_replacement non_conformant unavailable",
	}
	for k, list := range codes {
		v := str(values[k])
		if v != "" && !slices.Contains(strings.Fields(list), v) && (!apiURI(v) || strings.HasPrefix(v, "urn:epcglobal:cbv") || strings.Contains(v, "://ns.gs1.org/cbv/")) {
			return fault(422, "profile-code")
		}
	}
	return nil
}
