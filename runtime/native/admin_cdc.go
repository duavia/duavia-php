package main

import (
	"maps"
	"slices"
	"strings"
)

func admNative(driver any) bool {
	return driver == "postgresql" || driver == "sqlserver" || driver == "oracle"
}

func (a admRequest) cdcStatus() (M, error) {
	driver := obj(a.Config["source"])["driver"]
	state, err := one(a.db, "SELECT * FROM ixl_source_cdc WHERE slot=1")
	if err != nil {
		return nil, err
	}
	info := M{"driver": driver, "supported": admNative(driver), "enabled": state != nil}
	if state != nil {
		options := obj(decode(state["settings"]))
		info["configuration_id"], info["position"] = state["configuration_id"], state["position_token"]
		info["updated"], info["problem"], info["tracked"] = state["updated_at"], state["problem"], decode(state["tracked"])
		info["slot"], info["publication"] = options["slot"], options["publication"]
	}
	return info, nil
}

func (a admRequest) cdcSave() (M, error) {
	cfg := obj(a.Config["source"])
	enabled, ok := a.body["enabled"].(bool)
	admCheck(ok && admNative(cfg["driver"]), "cdc-source")
	current, err := one(a.db, "SELECT configuration_id FROM ixl_source_cdc WHERE slot=1 FOR UPDATE")
	if err != nil {
		return nil, err
	}
	if current["configuration_id"] != a.body["configuration_id"] {
		return nil, fault(409, "cdc-changed")
	}
	if !enabled {
		if err := exec(a.db, "DELETE FROM ixl_source_cdc WHERE slot=1"); err != nil {
			return nil, err
		}
		return a.cdcStatus()
	}
	items, err := rows(a.db, "SELECT definition FROM ixl_objects WHERE status='active' ORDER BY object_key FOR UPDATE")
	if err != nil {
		return nil, err
	}
	tables := map[string]bool{}
	for _, row := range items {
		model := obj(decode(row["definition"]))
		tables[str(model["root"])] = true
		for _, raw := range arr(model["relations"]) {
			tables[str(obj(raw)["table"])] = true
		}
	}
	settings, position, err := a.cdcPrepare(cfg, a.body, slices.Sorted(maps.Keys(tables)))
	if err != nil {
		return nil, err
	}
	err = exec(a.db, `INSERT INTO ixl_source_cdc(slot,configuration_id,driver,settings,position_token,tracked)
        VALUES(1,?,?,?,?,'[]') AS next_config
        ON DUPLICATE KEY UPDATE configuration_id=next_config.configuration_id,driver=next_config.driver,
        settings=next_config.settings,position_token=next_config.position_token,tracked='[]',problem=NULL`,
		strings.ReplaceAll(uuid(), "-", ""), cfg["driver"], jsonText(settings), position)
	if err != nil {
		return nil, err
	}
	return a.cdcStatus()
}
