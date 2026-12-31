package main

import (
	"context"
	"io"
	"os"
	osexec "os/exec"
	"path/filepath"
	"strings"
	"time"
)

func (w *workerMutation) post(ctx context.Context, target string, payload M) (any, error) {
	secret, err := w.s.open(str(w.route["token"]))
	if err != nil {
		return nil, err
	}
	maximum := 0
	if w.op == "create" {
		maximum = 4096
	}
	headers := M{"Authorization": "Bearer " + secret, "Content-Type": "application/json", "Idempotency-Key": w.request,
		"IXL-Correlation-Id": w.row["correlation_id"]}
	reply, err := w.s.workerFetch(ctx, nil, "POST", target, headers, []byte(jsonText(payload)), maximum, 5, 30, workerInternal)
	if err != nil {
		return nil, err
	}
	status := num(reply["status"])
	switch status {
	case 200, 201, 204:
		if w.op != "create" {
			return nil, nil
		}
		document := obj(decode(reply["body"]))
		if document == nil {
			return nil, fault(422, "business-response")
		}
		return document["local_id"], nil
	case 409, 412:
		return nil, fault(409, "business-http-"+str(status))
	}
	if status >= 500 || status == 429 || status == 408 {
		return nil, fault(503, "business-http-"+str(status))
	}
	return nil, fault(422, "business-http-"+str(status))
}

func (s *Server) workerPlugin(name string) (string, error) {
	if !apiName.MatchString(name) {
		return "", fault(422, "business-plugin")
	}
	path := filepath.Join(s.Home, "plugins", name)
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0022 != 0 || info.Mode().Perm()&0111 == 0 {
		return "", fault(422, "business-plugin")
	}
	return path, nil
}

func (w *workerMutation) plugin(ctx context.Context, target string, payload M) (any, error) {
	path, err := w.s.workerPlugin(target)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	cmd := osexec.CommandContext(ctx, path)
	cmd.WaitDelay = 2 * time.Second
	cmd.Dir = filepath.Dir(path)
	cmd.Stdin = strings.NewReader(jsonText(payload) + "\n")
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	timeout := context.AfterFunc(ctx, func() { stdout.Close() })
	defer timeout()
	raw, err := io.ReadAll(io.LimitReader(stdout, 4097))
	stdout.Close()
	if err != nil || len(raw) > 4096 {
		cancel()
	}
	wait := cmd.Wait()
	if len(raw) > 4096 {
		return nil, fault(422, "business-response")
	}
	if ctx.Err() != nil {
		return nil, fault(503, "business-plugin-timeout")
	}
	if err != nil || wait != nil {
		return nil, fault(422, "business-plugin-failed")
	}
	if w.op != "create" {
		return nil, nil
	}
	response := obj(decode(raw))
	if response == nil {
		return nil, fault(422, "business-response")
	}
	return response["local_id"], nil
}
