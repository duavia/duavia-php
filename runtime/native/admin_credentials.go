package main

import (
	"crypto/rand"
	"encoding/base64"
	"strings"
)

func admSecret(value string, max int) bool {
	return value != "" && len(value) <= max && admMatches("[!-~]+", value)
}

func (a admRequest) saveCredential(conn, id, kind, secret string) error {
	return exec(a.db, `INSERT INTO ixl_credentials(scope_id,connection_id,credential_id,kind,key_id,material)
        VALUES(?,?,?,?,?,?)`, a.scope, conn, id, kind, a.KeyID, a.seal(secret))
}

func (a admRequest) credential() (M, error) {
	id, err := a.resolve()
	if err != nil {
		return nil, err
	}
	key, kind := token(), admText(a.body["kind"])
	raw := admText(a.body["material"])
	secret := raw
	switch kind {
	case "bearer":
		secret = token()
	case "signature":
		if raw != "" {
			key = admText(a.body["credential_id"])
			decoded, err := base64.StdEncoding.Strict().DecodeString(raw)
			admCheck(admMatches("[A-Za-z0-9_-]{1,96}", key) && err == nil && len(decoded) == 32 &&
				!strings.ContainsAny(raw, "\r\n"), "invalid-key")
		} else {
			value := make([]byte, 32)
			if _, err = rand.Read(value); err != nil {
				return nil, err
			}
			secret = base64.StdEncoding.EncodeToString(value)
		}
	case "outbound":
		admCheck(len(raw) <= 2048 && admMatches("[A-Za-z0-9._~+/=-]+", raw), "invalid-token")
	case "woocommerce":
		consumer := admText(a.body["consumer"])
		admCheck(admMatches("ck_[a-zA-Z0-9]{40}", consumer) && admMatches("cs_[a-zA-Z0-9]{40}", raw), "invalid-token")
		secret = base64.StdEncoding.EncodeToString([]byte(consumer + ":" + raw))
	default:
		admCheck(admConnectors[kind] != nil, "credential-kind")
		admCheck(admSecret(raw, 8192), "invalid-token")
	}
	if err = a.saveCredential(id, key, kind, secret); err != nil {
		return nil, err
	}
	if raw != "" && kind != "bearer" {
		return M{}, nil
	}
	if kind == "bearer" {
		secret = key + "." + secret
	}
	return M{"credential_id": key, "secret": secret}, nil
}

func (a admRequest) retained(id, kind string) (M, error) {
	entry, err := one(a.db, `SELECT material FROM ixl_credentials WHERE scope_id=? AND connection_id=? AND kind=?
        AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
        AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) ORDER BY valid_from DESC LIMIT 1 FOR UPDATE`, a.scope, id, kind)
	if err != nil {
		return nil, err
	}
	if entry == nil {
		if kind == "aws" {
			return nil, fault(409, "aws-key-required")
		}
		return nil, fault(409, "cloudflare-token-required")
	}
	secret, err := a.open(str(entry["material"]))
	if err != nil {
		return nil, err
	}
	auth := obj(decode(secret))
	if auth == nil {
		return nil, fault(409, "queue-credential")
	}
	return auth, nil
}

func (a admRequest) queueSecret(id, channel string, auth M) error {
	previous, err := rows(a.db, `SELECT kind,material,(revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
        AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))) AS usable FROM ixl_credentials
        WHERE scope_id=? AND connection_id=? AND kind IN ('aws','cloudflare') AND status='active' FOR UPDATE`, a.scope, id)
	if err != nil {
		return err
	}
	if auth != nil && len(previous) == 1 && previous[0]["kind"] == channel && yes(previous[0]["usable"]) {
		old, err := a.open(str(previous[0]["material"]))
		if err != nil {
			return err
		}
		if jsonText(decode(old)) == jsonText(auth) {
			return nil
		}
	}
	if len(previous) > 0 {
		if err := exec(a.db, `UPDATE ixl_credentials SET revoked_at=UTC_TIMESTAMP(6),status='revoked' WHERE scope_id=?
            AND connection_id=? AND kind IN ('aws','cloudflare') AND status='active'`, a.scope, id); err != nil {
			return err
		}
	}
	if auth == nil {
		return nil
	}
	return a.saveCredential(id, token(), channel, jsonText(auth))
}
