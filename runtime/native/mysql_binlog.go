package main

import (
	"database/sql"
	"io"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"

	"golang.org/x/sys/unix"
)

const mysqlBinlogDir = "DUAVIA_MYSQL_BINLOG_DIR"

var binlogFilename = regexp.MustCompile("^[A-Za-z0-9_-][A-Za-z0-9_.-]*[.][0-9]+$")

func requiresBinlog(source M) bool {
	switch source["driver"] {
	case "mysql-odbc":
		return true
	case "mysql":
		version:=num(source["mysqlVersion"])
		return yes(source["internal"]) || version>0 && version<80000 || str(source["binlogFile"])!="" || os.Getenv(mysqlBinlogDir)!=""
	}
	return false
}

func (s *Server) watchMysqlSource() bool {
	return requiresBinlog(obj(s.Config["source"]))
}

func binlogDirectory() (string,error) {
	path:=os.Getenv(mysqlBinlogDir)
	if !filepath.IsAbs(path) {return "",fault(422,"mysql-binlog-dir")}
	path=filepath.Clean(path)
	st,err:=os.Lstat(path)
	if err!=nil || !st.IsDir(){return "",fault(422,"mysql-binlog-dir")}
	return path,nil
}

func openBinlog(path,name string)(*os.File,error){
	invalid:=fault(422,"mysql-binlog-file")
	if !binlogFilename.MatchString(name) || len(name)>255 {return nil,invalid}
	filename:=filepath.Join(path,name)
	fd,err:=unix.Open(filename,unix.O_RDONLY|unix.O_CLOEXEC|unix.O_NOFOLLOW|unix.O_NONBLOCK,0)
	if err!=nil{return nil,invalid}
	file:=os.NewFile(uintptr(fd),filename)
	state,err:=file.Stat()
	if err==nil && state.Mode().IsRegular(){
		var magic [4]byte
		if _,err=io.ReadFull(file,magic[:]);err==nil && string(magic[:])=="\xfebin" {
			return file,nil
		}
	}
	file.Close()
	return nil,invalid
}

func (s *Server) checkBinlog(cfg M) error {
	source:=maps.Clone(obj(cfg["source"]))
	if source["driver"]!="mysql" && !requiresBinlog(source){return nil}
	var err error
	var db *sql.DB
	if yes(source["internal"]) {
		db,err=s.connect(cfg,obj(cfg["cdc"]))
	} else if source["driver"]=="mysql" {
		probe:=maps.Clone(source)
		probe["probe"]=true
		probe["mysqlCa"]=source["ca"]
		settings:=mysqlClient(probe,probe)
		settings.Collation="latin1_swedish_ci"
		db,err=mysqlPool(settings)
	} else {
		db,err=s.source(source)
	}
	if err != nil {return sourceFailure(err, source, "source-connect")}
	defer db.Close()
	version,err:=mysqlSourceVersion(db,yes(source["internal"]))
	if err != nil {return sourceFailure(err, source, "source-query")}
	source["mysqlVersion"]=version.major*10000+version.minor*100+version.revision
	cfg["source"]=source
	if !requiresBinlog(source) {return nil}
	dir,err:=binlogDirectory()
	if err!=nil{return err}
	current,err:=one(db,binaryLogStatus(source))
	if err != nil {return sourceFailure(err, source, "source-query")}
	if current==nil{return fault(422,"binlog-disabled")}
	name:=str(lowerKeys(current)["file"])
	file,err:=openBinlog(dir,name)
	if err!=nil{return err}
	file.Close()
	source["binlogFile"]=name
	if !yes(source["internal"]){source["database"]=version.schema}
	return nil
}

func binlogPrefix(name string)string{
	if !binlogFilename.MatchString(name) {return ""}
	return name[:strings.LastIndexByte(name,'.')+1]
}

func newestBinlog(dir,prefix string)(string,error){
	files,err:=os.ReadDir(dir)
	if err!=nil{return "",fault(422,"mysql-binlog-dir")}
	name:=""
	var last uint64
	for _,entry:=range files {
		if prefix!=binlogPrefix(entry.Name()) || !entry.Type().IsRegular(){continue}
		n,e:=strconv.ParseUint(strings.TrimPrefix(entry.Name(),prefix),10,64)
		if e==nil && (name=="" || n>last){
			last,name=n,entry.Name()
		}
	}
	if name=="" {return "",fault(422,"mysql-binlog-file")}
	return name,nil
}
