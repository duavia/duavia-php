package main

import (
	"database/sql"
	"maps"
	"strings"

	"github.com/duavia/duavia-core/runtime/native/mysqlcompat"
)

func mysqlVersion(cfg M) int {
	if version:=num(cfg["mysqlVersion"]); version>0 {
		return version
	}
	return 80400
}

func oldMysql() bool {
	version:=activeVersion.Load()
	return version>0 && version<80000
}

func mysql40() bool {
	version:=activeVersion.Load()
	return version>0 && version<40100
}

func binaryLogStatus(cfg M) string {
	if mysqlVersion(cfg)<80200 {
		return "SHOW MASTER STATUS"
	}
	return "SHOW BINARY LOG STATUS"
}

func mysqlOrigin(cfg M) string {
	return digest(mysqlcompat.Origin(str(cfg["host"]), str(cfg["port"]), str(cfg["mysqlSocket"]), str(cfg["database"])))
}

func (s *Server) selectMysql(config,login M,ready bool) (M,error) {
	if _, local := config["mysqlSocket"]; ready && local && !validMySQLSocket(config) {
		return nil, fault(422, "mysql-socket")
	}
	cfg:=maps.Clone(config)
	probe:=maps.Clone(cfg)
	probe["probe"]=true
	db,err:=mysqlcompat.Open(mysqlClient(probe,login),str(cfg["mysqlDsn"]),0)
	if err!=nil{return nil,err}
	defer db.Close()
	v,err:=mysqlSourceVersion(db,true)
	if err!=nil{return nil,err}
	admCheck(v.schema==cfg["database"],"mysql-source")
	admCheck(v.major==4 || v.major==5 || v.major==8 || v.major==9,"mysql-version")
	version:=v.major*10000+v.minor*100+v.revision
	legacy:=version<80000
	admCheck(legacy || str(cfg["mysqlDsn"])=="","source-dsn")
	admCheck(version>=40103 || str(cfg["mysqlDsn"])!="","source-dsn")
	if ready && yes(config["legacyMysql"])!=legacy {
		return nil,fault(409,"source-changed")
	}
	cfg["mysqlVersion"],cfg["legacyMysql"]=version,legacy
	if legacy && (cfg["source"]==nil || yes(obj(cfg["source"])["internal"])) {
		account:=obj(cfg["runtime"])
		source:=M{"internal":true,"driver":"mysql","writes":true,"legacyMysql":true,"mysqlVersion":version,
			"database":cfg["database"], "user":account["user"],"password":account["password"]}
		if socket := str(cfg["mysqlSocket"]); socket != "" {
			source["mysqlSocket"] = socket
		} else {
			source["host"], source["port"], source["ca"] = cfg["host"], cfg["port"], cfg["mysqlCa"]
		}
		if str(cfg["mysqlDsn"])!="" {
			source["driver"],source["dsn"]="mysql-odbc",cfg["mysqlDsn"]
		}
		cfg["source"]=source
	}
	return cfg,nil
}

func mysqlServer(db DB, cfg M) (M,error) {
	server,err:=one(db,"SELECT VERSION() AS release_name,DATABASE() AS source_db")
	if err!=nil{return nil,err}
	admCheck(server["source_db"]==cfg["database"],"mysql-source")
	if yes(cfg["legacyMysql"]) {
		server["source_uuid"]=mysqlOrigin(cfg)
		server["legacyMysql"]=true
		return server,nil
	}
	values,err:=rows(db,"SHOW GLOBAL VARIABLES WHERE Variable_name IN ('server_uuid','server_id','log_bin','binlog_format','binlog_row_image','transaction_isolation','log_bin_trust_function_creators')")
	if err!=nil{return nil,err}
	vars:=M{}
	for _,r:=range values {
		row:=lowerKeys(r)
		vars[strings.ToLower(str(row["variable_name"]))]=row["value"]
	}
	server["source_uuid"],server["source_id"]=vars["server_uuid"],num(vars["server_id"])
	server["isolation_level"]=vars["transaction_isolation"]
	server["bin_format"],server["row_image"]=vars["binlog_format"],vars["binlog_row_image"]
	if vars["log_bin"]=="ON" {server["binary_log"]=1}
	if vars["log_bin_trust_function_creators"]=="ON" {server["trusted_triggers"]=1}
	if mysqlVersion(cfg)>=90000 {
		if vars["binlog_format"]==nil {server["bin_format"]="ROW"}
		if vars["binlog_row_image"]==nil {server["row_image"]="FULL"}
		if vars["log_bin_trust_function_creators"]==nil {server["trusted_triggers"]=1}
	}
	admCheck(str(server["source_uuid"])!="","mysql-source")
	return server,nil
}

func mysqlLegacyAccounts(accounts map[string]*sql.DB,cfg M) error {
	for _,db:=range accounts {
		info,err:=mysqlSourceVersion(db,true)
		if err!=nil{return err}
		admCheck(info.schema==cfg["database"] && info.major*10000+info.minor*100+info.revision==mysqlVersion(cfg),"mysql-source")
	}
	return nil
}

func mysqlGrants(db DB,config M)(admGrants,error){
	database:=str(config["database"])
	query:="SHOW GRANTS"
	if mysqlVersion(config)<40102 {
		account,err:=one(db,"SELECT CURRENT_USER() AS account")
		if err!=nil{return nil,err}
		user,host,ok:=strings.Cut(str(account["account"]),"@")
		admCheck(ok && !strings.ContainsAny(user+host,"'\\\x00"),"invalid-credentials")
		query+=" FOR '"+user+"'@'"+host+"'"
	}
	rows,err:=rows(db,query)
	if err!=nil{return nil,err}
	grants:=admGrants{}
	for _,row:=range rows {
		for _,raw:=range row {
			privileges,tail,ok:=strings.Cut(strings.TrimPrefix(str(raw),"GRANT ")," ON ")
			if !ok {continue}
			scope,_,ok:=strings.Cut(tail," TO ")
			if !ok {continue}
			scope=strings.NewReplacer("`","","\\_","_").Replace(scope)
			dot:=strings.LastIndexByte(scope,'.')
			if dot<0 || scope[:dot]!="*" && scope[:dot]!=database {continue}
			name:=scope[dot+1:]
			if grants[name]==nil {grants[name]=map[string]bool{}}
			if privileges=="ALL PRIVILEGES" {privileges="SELECT,INSERT,UPDATE,DELETE,CREATE,DROP"}
			for _,priv:=range strings.Split(privileges,","){
				grants[name][strings.TrimSpace(priv)]=true
			}
		}
	}
	return grants,nil
}
