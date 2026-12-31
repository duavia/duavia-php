package main

import (
	"database/sql"
	"sync"
)

type workerSignal chan struct{}

func (c workerSignal) notify() {
	select {
	case c <- struct{}{}:
	default:
	}
}

type workerSignals struct {
	outbox, dispatch, source workerSignal
	mu sync.Mutex
	ready map[[2]string]bool
}

func newWorkerSignals() workerSignals {
	return workerSignals{outbox:make(workerSignal,1),dispatch:make(workerSignal,1),source:make(workerSignal,1),ready:map[[2]string]bool{}}
}

func (w *workerSignals) schedule(pair [2]string){
	w.mu.Lock()
	w.ready[pair]=true
	w.dispatch.notify()
	w.mu.Unlock()
}

func (w *workerSignals) scheduled() map[[2]string]bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	list:=w.ready
	w.ready=map[[2]string]bool{}
	return list
}

func (s *Server) workersChanged() {
	if s.watchMysqlSource(){s.wake.source.notify()}
	if yes(s.Config["legacyMysql"]){s.wake.outbox.notify()}
}

type workerTx struct {
	*sql.Tx
	outbox, inbox bool
	delivery map[[2]string]bool
}

func (s *Server) workerTransaction(db *sql.DB, work func(*workerTx) error) error {
	var pending workerTx
	err:=transaction(db,func(tx *sql.Tx) error {
		pending.Tx=tx
		return work(&pending)
	})
	if err!=nil{return err}
	if pending.outbox && yes(s.Config["legacyMysql"]) {
		s.wake.outbox.notify()
	}
	for pair:=range pending.delivery {
		s.wake.schedule(pair)
	}
	if pending.inbox && s.watchMysqlSource() {
		s.wake.source.notify()
	}
	return nil
}
