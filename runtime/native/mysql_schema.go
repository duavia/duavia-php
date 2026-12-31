package main

import (
	"strings"

	"github.com/duavia/duavia-core/runtime/native/mysqlcompat"
)

func (m *admMigration) legacy() bool {
	return m.version>0 && m.version<80000
}

func mysqlCollation(version int) string {
	if version>0 && version<80017 {return "utf8mb4_bin"}
	return "utf8mb4_0900_bin"
}

func mysqlDDL(ddl string,version int) string {
	if version==0 || version>=80000 {
		return strings.ReplaceAll(ddl,"utf8mb4_0900_bin",mysqlCollation(version))
	}
	return mysqlcompat.LegacyDDL(ddl,version)
}

func (m *admMigration) tableNames() ([]M,error) {
	if !m.legacy() {
		return rows(m.install,"SELECT TABLE_NAME AS name FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'")
	}
	tables,err:=rows(m.install,"SHOW TABLE STATUS")
	if err!=nil{return nil,err}
	out:=[]M{}
	for _,r:=range tables {
		t:=lowerKeys(r)
		if t["engine"]!=nil || t["type"]!=nil {
			out=append(out,M{"name":t["name"]})
		}
	}
	return out,nil
}

func mysqlRoles(db DB, cfg M) ([]M,error) {
	if mysqlVersion(cfg)>=80019 {
		return rows(db,"SELECT ROLE_NAME AS name,ROLE_HOST AS host FROM information_schema.ENABLED_ROLES")
	}
	row,err:=one(db,"SELECT CURRENT_ROLE() AS active_roles")
	if err!=nil{return nil,err}
	var result []M
	for _,name:=range strings.Split(str(row["active_roles"]),","){
		if name=="NONE"{continue}
		account,host,ok:=strings.Cut(strings.TrimSpace(name),"@")
		if !ok {return nil,fault(422,"invalid-credentials")}
		clean:=func(part string)string{return strings.ReplaceAll(strings.Trim(part,admQuote),admQuote+admQuote,admQuote)}
		result=append(result,M{"name":clean(account),"host":clean(host)})
	}
	return result,nil
}
