package main

import (
	"bufio"
	"database/sql"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/duavia/duavia-core/runtime/native/mysqlcompat"
)

var archiveName = regexp.MustCompile("^[a-zA-Z0-9_]+$")
var archiveValue = regexp.MustCompile("^[0-9A-Fa-f]+$")

func archiveQuote(name string) string {
	need(archiveName.MatchString(name))
	return "\x60"+name+"\x60"
}

func (cfg settings) archiveDB() *sql.DB {
	regular(filepath.Join(state,"paused"))
	db:=cfg.connect()
	var name string
	check(db.QueryRow("SELECT DATABASE()").Scan(&name))
	need(name==cfg.Database)
	return db
}

func (cfg settings) dumpTables(file *os.File,tables []string) {
	db:=cfg.archiveDB()
	defer db.Close()
	tx,err:=db.Begin()
	check(err)
	defer tx.Rollback()
	output:=bufio.NewWriterSize(file,65536)
	for _,name:=range tables {
		dumpTable(tx,archiveQuote(name),output)
	}
	check(output.Flush())
	check(tx.Commit())
}

func dumpTable(tx *sql.Tx,table string,output *bufio.Writer) {
	meta,err:=tx.Query("SELECT * FROM "+table+" LIMIT 0")
	check(err)
	names,err:=meta.Columns()
	check(err)
	check(meta.Close())
	need(len(names)>0)
	fields:=make([]string,len(names))
	columns:=make([]any,len(names))
	values:=make([]sql.NullString,len(names))
	for i,name:=range names {
		names[i]=archiveQuote(name)
		fields[i]=fmt.Sprintf("HEX(CONCAT('',%s)) AS c%d",names[i],i)
		columns[i]=&values[i]
	}
	rows,err:=tx.Query("SELECT "+strings.Join(fields,",")+" FROM "+table)
	check(err)
	defer rows.Close()
	prefix:="INSERT INTO "+table+" ("+strings.Join(names,",")+") VALUES ("
	write:=func(value string){_,err:=output.WriteString(value);check(err)}
	for rows.Next(){
		check(rows.Scan(columns...))
		write(prefix)
		for j,value:=range values {
			if j!=0 {write(",")}
			switch {
			case !value.Valid:
				write("NULL")
			case value.String=="":
				write("''")
			default:
				need(len(value.String)%2==0 && archiveValue.MatchString(value.String))
				write("CONCAT('',X'")
				write(value.String)
				write("')")
			}
		}
		write(");\n")
	}
	check(rows.Err())
}

func (cfg settings) restoreTables(file *os.File) {
	db:=cfg.archiveDB()
	defer db.Close()
	path:=filepath.Join(os.Getenv("DUAVIA_SQL"),"legacy.sql")
	text:=mysqlcompat.LegacyDDL(string(read(path)),cfg.MySQLVersion)
	for _,part:=range strings.Split(text,";") {
		ddl:=strings.TrimSpace(part)
		if ddl=="" {continue}
		need(strings.HasPrefix(ddl,"CREATE TABLE ixl_"))
		_,err:=db.Exec(strings.Replace(ddl,"CREATE TABLE ","CREATE TABLE IF NOT EXISTS ",1))
		check(err)
	}
	_,tables:=schema(true)
	tx,err:=db.Begin()
	check(err)
	defer tx.Rollback()
	for i:=len(tables)-1;i>=0;i-- {
		_,err:=tx.Exec("DELETE FROM "+archiveQuote(tables[i]))
		check(err)
	}
	input:=bufio.NewReader(file)
	for {
		line,err:=input.ReadString('\n')
		if err==io.EOF {
			need(line=="")
			break
		}
		check(err)
		need(strings.HasPrefix(line,"INSERT INTO \x60ixl_") && strings.HasSuffix(line,");\n"))
		result,err:=tx.Exec(line[:len(line)-2])
		check(err)
		count,err:=result.RowsAffected()
		check(err)
		need(count==1)
	}
	check(tx.Commit())
}
