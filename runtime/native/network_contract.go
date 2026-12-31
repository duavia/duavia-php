package main

import "slices"

func networkContract(db DB, scope,conn string, route M) (M,error) {
	grants,err := rows(db,`SELECT p.object_key,p.direction,p.operation,p.fields,p.record_filter,o.definition
		FROM ixl_permissions p JOIN ixl_objects o USING(object_key)
		WHERE p.scope_id=? AND p.connection_id=? AND o.status='active'
		AND p.operation IN ('read','create','update','delete') ORDER BY p.object_key,p.direction,p.operation`,scope,conn)
	if err != nil {return nil,err}
	objects := []M{}
	for len(grants) != 0 {
		n := 1
		for n < len(grants) && grants[n]["object_key"] == grants[0]["object_key"] {n++}
		if item := networkObject(grants[:n]); item != nil {objects = append(objects,item)}
		grants = grants[n:]
	}
	return M{"name":route["connection_key"],"objects":objects},nil
}

func networkObject(grants []M) M {
	def := obj(decode(grants[0]["definition"]))
	if def == nil || def["key"] != grants[0]["object_key"] {return nil}
	public := []string{}
	for _, entry := range arr(def["fields"]) {
		field := obj(entry)
		if !yes(field["internal"]) {public = append(public,str(field["key"]))}
	}
	inbound,outbound := M{},M{}
	for _, row := range grants {
		op := str(row["operation"])
		allowed := apiIntersection(apiStrings(decode(row["fields"])),public)
		if row["direction"] == "inbound" {
			rule := apiOps(def,op)
			if rule == nil || op != "read" && !yes(def["writesConfirmed"]) {continue}
			allowed = apiIntersection(apiStrings(rule["fields"]),allowed)
			if op == "read" && (len(allowed)==0 || !apiOwner(def,obj(decode(row["record_filter"])))) {continue}
			inbound[op] = allowed
		} else if row["direction"] == "outbound" && networkOp(op) {
			outbound[op] = allowed
		}
	}
	for op, value := range outbound {
		allowed := apiIntersection(apiStrings(inbound["read"]),apiStrings(value))
		if !slices.Contains(allowed,"id") {
			delete(outbound,op)
			continue
		}
		outbound[op] = allowed
	}
	if len(inbound)+len(outbound)==0 {return nil}
	visible := map[string]bool{}
	for _, direction := range []M{inbound,outbound} {
		for _, grant := range direction {
			for _, name := range apiStrings(grant) {visible[name]=true}
		}
	}
	fields := []M{}
	for _, item := range arr(def["fields"]) {
		f := obj(item)
		if visible[str(f["key"])] {
			fields = append(fields,M{"key":str(f["key"]),"type":str(f["type"])})
		}
	}
	return M{"key":def["key"],"fields":fields,"inbound":inbound,"outbound":outbound}
}
