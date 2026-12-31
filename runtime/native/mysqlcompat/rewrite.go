package mysqlcompat

import (
	"regexp"
	"strings"
	"time"
)

func LegacyDDL(ddl string,version int) string {
	if version<40100 {
		return strings.ReplaceAll(ddl," ENGINE=InnoDB DEFAULT CHARSET=latin1"," TYPE=InnoDB")
	}
	return strings.ReplaceAll(ddl,"TEXT","TEXT CHARACTER SET "+Charset(version))
}

var insert = regexp.MustCompile("^INSERT INTO (ixl_[a-z_]+)\\s*\\(")
var values = regexp.MustCompile("\\)\\s*(VALUES\\s*\\(|SELECT\\s+)")
var update = regexp.MustCompile("^UPDATE (ixl_[a-z_]+)\\s+SET\\s+")
var alias = regexp.MustCompile("\\s+AS (fresh|next_config|incoming)\\s+ON DUPLICATE KEY UPDATE ")
var replacement = regexp.MustCompile("(fresh|next_config|incoming)\\.([a-z_]+)")
var legacyOps = strings.NewReplacer(
	"CONVERT(local_key USING utf8mb4)", "local_key",
	"FOR UPDATE OF d SKIP LOCKED", "FOR UPDATE",
	"FOR UPDATE SKIP LOCKED", "FOR UPDATE",
	"FOR SHARE", "LOCK IN SHARE MODE",
	"UNIX_TIMESTAMP() DIV 60", "FLOOR(UNIX_TIMESTAMP()/60)",
	"TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6))", "DATE_ADD(UTC_TIMESTAMP(6),INTERVAL ? SECOND)",
	"TIMESTAMPADD(DAY,?,UTC_TIMESTAMP(6))", "DATE_ADD(UTC_TIMESTAMP(6),INTERVAL ? DAY)",
	"=FALSE", "=0", "=TRUE", "=1",
)

var dates = map[string]string{
	"ixl_credentials":"valid_from",
	"ixl_objects":"updated_at",
	"ixl_outbox":"created_at",
	"ixl_initial_exports":"created_at",
	"ixl_exports":"created_at",
	"ixl_export_items":"created_at",
	"ixl_inbox":"next_attempt_at,created_at,updated_at",
	"ixl_deliveries":"next_attempt_at,created_at,updated_at",
	"ixl_causality":"applied_at",
	"ixl_admins":"created_at",
	"ixl_audit":"created_at",
	"ixl_cdc_offsets":"updated_at",
	"ixl_cdc_history":"created_at",
	"ixl_business_reviews":"created_at",
	"ixl_reconciliations":"created_at,updated_at",
	"ixl_source_cdc":"updated_at",
}

func timestamps(q string) string {
	if match := update.FindStringSubmatch(q); match != nil && strings.Contains(dates[match[1]],"updated_at") {
		return match[0]+"updated_at=UTC_TIMESTAMP(6),"+q[len(match[0]):]
	}
	match := insert.FindStringSubmatch(q)
	if match == nil {
		return q
	}
	fields := dates[match[1]]
	if fields == "" {
		return q
	}
	parts := values.FindStringIndex(q)
	if parts == nil {
		return q
	}
	count := strings.Count(fields,",")+1
	if match[1]=="ixl_source_cdc" && strings.Contains(q," ON DUPLICATE KEY UPDATE ") {
		q += ",updated_at=UTC_TIMESTAMP(6)"
	}
	return match[0]+fields+","+q[len(match[0]):parts[1]]+strings.Repeat("UTC_TIMESTAMP(6),",count)+q[parts[1]:]
}

func upsert(q string,version int) string {
	if !strings.HasPrefix(q,"INSERT INTO ixl_") || !strings.Contains(q,"ON DUPLICATE KEY UPDATE") {
		return q
	}
	if version < 40100 {
		if match := alias.FindStringIndex(q); match != nil {
			return "REPLACE"+q[len("INSERT"):match[0]]
		}
		base,_,_ := strings.Cut(q," ON DUPLICATE KEY UPDATE")
		return "INSERT IGNORE"+strings.TrimSpace(base)[len("INSERT"):]
	}
	if alias.MatchString(q) {
		q = alias.ReplaceAllString(q," ON DUPLICATE KEY UPDATE ")
		return replacement.ReplaceAllString(q,"VALUES($2)")
	}
	return q
}

func rewrite(q string,version int) string {
	q = strings.TrimSpace(q)
	if strings.HasPrefix(q,"CREATE ") || strings.HasPrefix(q,"ALTER ") || strings.HasPrefix(q,"DROP ") {
		return q
	}
	if version >= 80000 {
		return upsert(q,version)
	}
	q = upsert(legacyOps.Replace(timestamps(q)),version)
	if version < 40101 {
		return strings.ReplaceAll(q,"UTC_TIMESTAMP(6)",time.Now().UTC().Format("'2006-01-02 15:04:05'"))
	}
	return strings.ReplaceAll(q,"UTC_TIMESTAMP(6)","UTC_TIMESTAMP()")
}
