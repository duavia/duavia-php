package main

import (
	"slices"
	"strings"
)

func (s *Server) apiMapped(scope, conn, key, op, idem string, expected M, raw []byte, media string) (any, error) {
	def, _, err := apiGrant(s.SQL, scope, conn, key, op)
	if err != nil {
		return nil, err
	}
	mapping, err := apiMapping(s.SQL, scope, conn, key, "inbound", op)
	if err != nil {
		return nil, err
	}
	if mapping == nil {
		return nil, fault(404, "not-found")
	}
	format := str(mapping["format"])
	mime, _, _ := strings.Cut(media, ";")
	mime = strings.ToLower(strings.TrimSpace(mime))
	if mime != apiMedia(format) && !slices.Contains(apiAccept[format], mime) {
		return nil, fault(415, "mapped-content-type")
	}
	tree, err := apiTree(obj(mapping["fields"]))
	if err != nil {
		return nil, err
	}
	var payload M
	changes := M{}
	switch format {
	case "ixl":
		if expected != nil {
			return nil, fault(422, "unexpected-header")
		}
		doc, err := apiJSON(raw)
		if err != nil {
			return nil, err
		}
		if doc["object_key"] != key || doc["operation"] != op {
			return nil, fault(422, "event-operation")
		}
		for _, name := range []string{"data", "expected"} {
			if part, ok := doc[name]; ok {
				values := M{}
				if err = apiExtract(tree, obj(part), values); err != nil {
					return nil, err
				}
				doc[name] = values
			}
		}
		return s.apiEvent(scope, conn, idem, doc)
	case "json":
		payload, err = apiJSON(raw)
	case "xml":
		payload, err = apiReadXML(mapping, def, raw)
	case "msgpack":
		payload, err = apiUnpackBinary(raw)
	default:
		changes, err = apiProfileRead(mapping, raw)
	}
	if err != nil {
		return nil, err
	}
	if payload != nil {
		if err = apiExtract(tree, payload, changes); err != nil {
			return nil, err
		}
	}
	changes, err = apiTransform(mapping, changes, def)
	if err != nil {
		return nil, err
	}
	remote, present := changes["id"]
	if (op != "create" || present) && !apiID(remote, 160) {
		return nil, fault(422, "invalid-id")
	}
	delete(changes, "id")
	if expected == nil {
		expected = M{}
	}
	return s.apiReceive(scope, conn, idem, key, op, remote, changes, expected, nil, nil, nil)
}
