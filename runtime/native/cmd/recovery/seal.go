package main

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"encoding/base64"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

type vault struct {
	id     string
	cipher cipher.AEAD
}

func keyring(key []byte) vault {
	need(len(key) == 32)
	block, err := aes.NewCipher(key)
	check(err)
	aead, err := cipher.NewGCM(block)
	check(err)
	return vault{identifier(key), aead}
}

func (v vault) seal(plain []byte) string {
	nonce := make([]byte, v.cipher.NonceSize())
	_, err := rand.Read(nonce)
	check(err)
	raw := v.cipher.Seal(nonce, nonce, plain, []byte("duavia."+v.id))
	return v.id + "." + base64.URLEncoding.EncodeToString(raw)
}

func (v vault) open(encoded string) []byte {
	id, body, ok := strings.Cut(encoded, ".")
	aad := "duavia"
	if ok {
		need(v.id == id)
		aad += "." + id
	} else {
		body = id
	}
	raw, err := base64.URLEncoding.DecodeString(body)
	check(err)
	n := v.cipher.NonceSize()
	need(len(raw) >= n+v.cipher.Overhead())
	plain, err := v.cipher.Open(nil, raw[:n], raw[n:], []byte(aad))
	check(err)
	return plain
}

func (r *rotation) plain(input string) []byte {
	if strings.HasPrefix(input, r.next.id+".") {
		return r.next.open(input)
	}
	return r.old.open(input)
}

func (r *rotation) load(name string) []byte {
	return r.plain(strings.TrimSpace(string(read(filepath.Join(state, name)))))
}

func (r *rotation) files(write bool) {
	names := []string{"metadata", "install-source"}
	entries, err := os.ReadDir(state)
	check(err)
	for _, entry := range entries {
		name := entry.Name()
		if name == "enrollment" || name == "install-step" || name == "openai" || strings.HasPrefix(name, "review-") || strings.HasPrefix(name, "plan-") {
			names = append(names, name)
		}
	}
	slices.Sort(names)
	for _, name := range append(names, "config") {
		path := filepath.Join(state, name)
		input := strings.TrimSpace(string(read(path)))
		plain := r.plain(input)
		if !write {
			continue
		}
		if !strings.HasPrefix(input, r.next.id+".") {
			store(path, []byte(r.next.seal(plain)), 0600, false)
		}
		need(equal(plain, r.next.open(strings.TrimSpace(string(read(path))))))
	}
	if write {
		syncDir(state)
	}
}
