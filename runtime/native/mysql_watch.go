package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"os"

	"golang.org/x/sys/unix"
)

type binlogNotice struct {
	reset bool
	err error
}

func readMysqlNotices(ctx context.Context,file *os.File,prefix string,events chan<- binlogNotice){
	buf:=make([]byte,65536)
	for ctx.Err()==nil {
		n,err:=file.Read(buf)
		notice:=binlogNotice{err:err}
		modified:=false
		for start:=0;start+unix.SizeofInotifyEvent<=n; {
			data:=buf[start:n]
			mask:=binary.NativeEndian.Uint32(data[4:])
			end:=unix.SizeofInotifyEvent+int(binary.NativeEndian.Uint32(data[12:]))
			if end>len(data){notice.reset=true;break}
			start+=end
			if mask&(unix.IN_DELETE_SELF|unix.IN_MOVE_SELF|unix.IN_UNMOUNT|unix.IN_IGNORED)!=0 {
				notice.err=fault(503,"mysql-binlog-dir")
				break
			}
			if mask&unix.IN_Q_OVERFLOW!=0 {
				notice.reset=true
				continue
			}
			name:=string(bytes.TrimRight(data[unix.SizeofInotifyEvent:end],"\x00"))
			if binlogPrefix(name)!=prefix {continue}
			modified=true
			if mask&(unix.IN_MOVED_TO|unix.IN_MOVED_FROM|unix.IN_DELETE|unix.IN_CREATE)!=0 {
				notice.reset=true
			}
		}
		if !modified && !notice.reset && notice.err==nil {continue}
		select {
		case <-ctx.Done():
			return
		case events<-notice:
		}
		if notice.err!=nil{return}
	}
}

func mysqlNotices(ctx context.Context,dir,prefix string)(*os.File,<-chan binlogNotice,error){
	fd,err:=unix.InotifyInit1(unix.IN_CLOEXEC|unix.IN_NONBLOCK)
	if err!=nil{return nil,nil,err}
	mask:=uint32(unix.IN_MODIFY|unix.IN_CLOSE_WRITE|unix.IN_CREATE|unix.IN_MOVED_TO|unix.IN_MOVED_FROM|
		unix.IN_DELETE|unix.IN_MOVE_SELF|unix.IN_DELETE_SELF|unix.IN_ONLYDIR|unix.IN_DONT_FOLLOW)
	if _,err=unix.InotifyAddWatch(fd,dir,mask);err!=nil{
		unix.Close(fd)
		return nil,nil,fault(503,"mysql-binlog-dir")
	}
	file:=os.NewFile(uintptr(fd),"mysql-binlog")
	events:=make(chan binlogNotice)
	go readMysqlNotices(ctx,file,prefix,events)
	return file,events,nil
}

func (s *Server) watchMysql(ctx context.Context)(err error){
	src:=obj(s.Config["source"])
	dir,err:=binlogDirectory()
	if err!=nil{return err}
	prefix:=binlogPrefix(str(src["binlogFile"]))
	if prefix=="" {return fault(503,"mysql-binlog-file")}
	run,cancel:=context.WithCancel(ctx)
	defer cancel()
	watch,events,err:=mysqlNotices(run,dir,prefix)
	if err!=nil{return err}
	defer watch.Close()
	tail:=mysqlTail{database:str(src["database"])}
	defer func(){if tail.file!=nil {tail.file.Close()}}()
	reset,refresh:=true,true
	for ctx.Err()==nil && s.running() {
		if reset {
			if err=tail.reset(dir,prefix);err!=nil{return err}
			refresh=true
		}
		if refresh {
			if err=s.workerSnapshot(ctx);err!=nil{return err}
			if yes(s.Config["legacyMysql"]) {s.wake.outbox.notify()}
		}
		reset,refresh=false,false
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-s.wake.source:
			refresh=true
		case notification:=<-events:
			if notification.err!=nil{return notification.err}
			if notification.reset {
				reset=true
			} else {
				refresh,err=tail.changed()
				if err!=nil{return err}
			}
		}
	}
	return nil
}
