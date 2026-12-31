package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"io"
	osexec "os/exec"
	"time"
)

type workerPipe struct {
	cmd    *osexec.Cmd
	writer io.WriteCloser
	reader *bufio.Scanner
	cancel context.CancelFunc
}

var workerProtocol = errors.New("connector-protocol")

func (s *Server) workerStart(ctx context.Context, config M) (*workerPipe, error) {
	ctx, cancel := context.WithCancel(ctx)
	p := &workerPipe{cmd: osexec.CommandContext(ctx, s.Binary), cancel: cancel}
	p.cmd.WaitDelay = 5 * time.Second
	input, err := p.cmd.StdinPipe()
	if err != nil {
		cancel()
		return nil, err
	}
	out, err := p.cmd.StdoutPipe()
	if err != nil {
		input.Close()
		cancel()
		return nil, err
	}
	p.writer = input
	p.reader = bufio.NewScanner(out)
	p.reader.Buffer(make([]byte, 4096), 64<<20)
	if err = p.cmd.Start(); err != nil {
		cancel()
		return nil, err
	}
	if err = p.send(config); err != nil {
		p.kill()
		return nil, err
	}
	return p, nil
}

func (p *workerPipe) kill() {
	p.cancel()
	if p.cmd.ProcessState == nil {
		p.writer.Close()
		p.cmd.Wait()
	}
}

func (p *workerPipe) done() error {
	p.writer.Close()
	timeout := time.AfterFunc(5*time.Second, p.cancel)
	defer timeout.Stop()
	return p.cmd.Wait()
}

func (p *workerPipe) send(v M) error {
	raw, err := json.Marshal(v)
	if err != nil || len(raw) >= 64<<20 {
		return workerProtocol
	}
	_, err = p.writer.Write(append(raw, '\n'))
	return err
}

func (p *workerPipe) read(types ...string) (M, error) {
	if !p.reader.Scan() {
		return nil, workerProtocol
	}
	v := obj(decode(string(p.reader.Bytes())))
	if v == nil {
		return nil, workerProtocol
	}
	if len(types) == 0 {
		return v, nil
	}
	for _, kind := range types {
		if v["type"] == kind {
			return v, nil
		}
	}
	return nil, workerProtocol
}

func (p *workerPipe) call(req M) (M, error) {
	if err := p.send(req); err != nil {
		return nil, err
	}
	return p.read()
}

func (s *Server) workerCommand(ctx context.Context, p *workerPipe, req M) (M, error) {
	if p != nil {
		return p.call(req)
	}
	req["mode"] = "delivery"
	child, err := s.workerStart(ctx, req)
	if err != nil {
		return nil, err
	}
	defer child.kill()
	result, err := child.read()
	if err != nil {
		return nil, err
	}
	return result, child.done()
}

func workerRun(ctx context.Context, work func(context.Context) error) (err error) {
	defer func() {
		if value := recover(); value != nil {
			if issue, ok := value.(*Fault); ok {
				err = issue
			} else {
				panic(value)
			}
		}
	}()
	return work(ctx)
}

func (s *Server) workers(ctx context.Context) {
	syncDelay:=5*time.Second
	if s.watchMysqlSource(){syncDelay=0}
	captureDelay:=time.Second
	if yes(s.Config["legacyMysql"]){captureDelay=time.Minute}
	for _, task := range []struct {
		work  func(context.Context) error
		delay time.Duration
		wake workerSignal
	}{
		{s.workerCapture,captureDelay,s.wake.outbox},
		{s.workerInbox, 250 * time.Millisecond,nil},
		{s.workerDispatch, 500 * time.Millisecond,nil},
		{s.workerExport, time.Second,nil},
		{s.workerSync,syncDelay,s.wake.source},
		{s.workerExpire, time.Minute,nil},
	} {
		go func() {
			for ctx.Err() == nil {
				delay := task.delay
				wake:=task.wake
				if s.running() && !s.exists("reconcile") {
					if err := workerRun(ctx, task.work); err != nil {
						delay = max(delay, 3*time.Second)
						if wake!=nil {delay=3*time.Second;wake=nil}
					}
				}
				var timer <-chan time.Time
				if delay!=0 {timer=time.After(delay)}
				select {
				case <-ctx.Done():
					return
				case <-wake:
				case <-timer:
				}
			}
		}()
	}
}
