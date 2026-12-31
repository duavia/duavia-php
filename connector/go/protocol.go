package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"unicode/utf8"
)

var errProtocol = errors.New("invalid connector message")

const maxLine = 64 << 20

type protocol struct {
	input  *bufio.Scanner
	output *json.Encoder
}

func newProtocol(in io.Reader, out io.Writer) *protocol {
	input := bufio.NewScanner(in)
	input.Buffer(make([]byte, 4096), maxLine+2)
	encoder := json.NewEncoder(out)
	encoder.SetEscapeHTML(false)
	return &protocol{input: input, output: encoder}
}

func (p *protocol) receive(reply any) error {
	if !p.input.Scan() || len(p.input.Bytes()) > maxLine {
		return errProtocol
	}
	raw := bytes.TrimSpace(p.input.Bytes())
	if len(raw) == 0 || raw[0] != '{' || !utf8.Valid(raw) || json.Unmarshal(raw, reply) != nil {
		return errProtocol
	}
	return nil
}

func (p *protocol) send(message any) error {
	if p.output.Encode(message) != nil {
		return errors.New("connector output interrupted")
	}
	return nil
}

func (p *protocol) call(message, reply any) error {
	if err := p.send(message); err != nil {
		return err
	}
	return p.receive(reply)
}

func (p *protocol) confirm(message any) error {
	var response struct {
		OK bool `json:"ok"`
	}
	if err := p.call(message, &response); err != nil {
		return err
	}
	if !response.OK {
		return errProtocol
	}
	return nil
}
