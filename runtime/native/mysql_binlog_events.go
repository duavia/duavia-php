package main

import (
	"encoding/binary"
	"io"
	"os"
	"regexp"
	"strings"
)

type mysqlTail struct {
	file *os.File
	offset int64
	database string
	header,queryHeader int
}

func (tail *mysqlTail) reset(dir,prefix string)error{
	name,err:=newestBinlog(dir,prefix)
	if err!=nil{return err}
	file,err:=openBinlog(dir,name)
	if err!=nil{return err}
	if tail.file!=nil {tail.file.Close()}
	tail.file=file
	tail.header,tail.queryHeader=19,11
	var first [21]byte
	if n,_:=file.ReadAt(first[:],4);n>=5 {
		switch first[4] {
		case 15:
			tail.queryHeader=13
		case 1:
			if n==21 && binary.LittleEndian.Uint16(first[13:])==1 {tail.header=13}
		}
	}
	tail.offset,err=file.Seek(0,io.SeekEnd)
	return err
}

var internalStatement=regexp.MustCompile("(?i)^\\s*(INSERT\\s+(IGNORE\\s+)?INTO|REPLACE\\s+INTO|UPDATE|DELETE\\s+FROM|CREATE\\s+TABLE(\\s+IF\\s+NOT\\s+EXISTS)?|ALTER\\s+TABLE|DROP\\s+TABLE)\\s+([A-Za-z0-9_.\x60-]+\\.)?\x60?ixl_[A-Za-z0-9_]+\\b")
var transactionStatement=regexp.MustCompile("(?i)^\\s*(BEGIN|COMMIT|ROLLBACK|SET|SAVEPOINT|RELEASE\\s+SAVEPOINT)\\b")

func (tail *mysqlTail) queryChange(payload []byte) bool {
	start:=tail.queryHeader
	if len(payload)<start{return true}
	if start==13 {start+=int(binary.LittleEndian.Uint16(payload[11:]))}
	start+=int(payload[8])+1
	if start>=len(payload){return true}
	query:=payload[start:]
	return !transactionStatement.Match(query) && !internalStatement.Match(query)
}

func (tail *mysqlTail) tableChange(payload []byte) bool {
	if len(payload)<10{return true}
	size:=int(payload[8])
	start:=10+size
	if start>=len(payload){return true}
	length:=int(payload[start])
	if start+length>=len(payload){return true}
	db:=string(payload[9:9+size])
	table:=string(payload[start+1:start+1+length])
	return (tail.database=="" || strings.EqualFold(db,tail.database)) && !strings.HasPrefix(strings.ToLower(table),"ixl_")
}

func (tail *mysqlTail) changed() (bool,error){
	state,err:=tail.file.Stat()
	if err!=nil{return false,err}
	end:=state.Size()
	if end<tail.offset {
		tail.offset=end
		return true,nil
	}
	var header [19]byte
	changed:=false
	for tail.offset+int64(tail.header)<=end {
		if _,err=tail.file.ReadAt(header[:tail.header],tail.offset);err!=nil{return false,err}
		kind:=header[4]
		size:=int64(binary.LittleEndian.Uint32(header[9:]))
		if size<int64(tail.header){
			tail.offset=end
			return true,nil
		}
		if size>end-tail.offset {return true,nil}
		payloadStart:=tail.offset+int64(tail.header)
		tail.offset+=size
		if changed && kind!=15 {continue}
		switch kind {
		case 1,3,5,13,14,16,20,21,22,23,24,25,27,28,29,30,31,32,33,34,35,39:
			continue
		case 15:
			tail.queryHeader=13
		case 2,19:
			limit:=int64(66048)
			if kind==19 {limit=528}
			payload:=make([]byte,min(limit,tail.offset-payloadStart))
			if _,err=tail.file.ReadAt(payload,payloadStart);err!=nil{return false,err}
			if kind==2 && !tail.queryChange(payload) || kind==19 && !tail.tableChange(payload){continue}
		}
		changed=true
	}
	return changed,nil
}
