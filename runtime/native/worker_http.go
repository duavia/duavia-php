package main

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"net/url"
	"strings"
	"time"
)

var workerIPBlocks = []netip.Prefix{
	netip.MustParsePrefix("0.0.0.0/8"), netip.MustParsePrefix("100.64.0.0/10"), netip.MustParsePrefix("192.0.0.0/24"),
	netip.MustParsePrefix("192.0.2.0/24"), netip.MustParsePrefix("192.88.99.0/24"), netip.MustParsePrefix("198.18.0.0/15"),
	netip.MustParsePrefix("198.51.100.0/24"), netip.MustParsePrefix("203.0.113.0/24"), netip.MustParsePrefix("240.0.0.0/4"),
	netip.MustParsePrefix("168.63.129.16/32"), netip.MustParsePrefix("2001::/23"), netip.MustParsePrefix("2001:db8::/32"),
	netip.MustParsePrefix("2002::/16"), netip.MustParsePrefix("3fff::/20"),
}

type workerEndpoint uint8

const (
	workerExternal workerEndpoint = iota
	workerInternal
	workerSAP
)

func sapHTTPSPort(port string) bool {
	return port == "44300" || port == "44309"
}

func usesSAPPort(address string) bool {
	u, err := url.Parse(address)
	return err == nil && sapHTTPSPort(u.Port())
}

func workerIP(ctx context.Context, address string, endpoint workerEndpoint) (string, error) {
	u, err := url.Parse(address)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Fragment != "" ||
		strings.Contains(address, "\\") || strings.HasSuffix(u.Hostname(), ".") {
		return "", fault(422, "invalid-endpoint")
	}
	if port := u.Port(); endpoint != workerInternal && port != "" && port != "443" && !(endpoint == workerSAP && sapHTTPSPort(port)) {
		return "", fault(422, "invalid-endpoint")
	}
	ips, err := net.DefaultResolver.LookupNetIP(ctx, "ip", u.Hostname())
	if err != nil || len(ips) == 0 {
		return "", fault(503, "unknown-host")
	}
	for _, ip := range ips {
		ip = ip.Unmap()
		ok := ip.IsGlobalUnicast() && !ip.IsPrivate() && (!ip.Is6() || netip.MustParsePrefix("2000::/3").Contains(ip))
		for _, blocked := range workerIPBlocks {
			if blocked.Contains(ip) {
				ok = false
			}
		}
		if endpoint == workerInternal {
			ok = ip.IsPrivate() || ip.IsLoopback()
		}
		if !ok || ip.Zone() != "" {
			return "", fault(422, "private-network")
		}
	}
	return ips[0].Unmap().String(), nil
}

func (s *Server) workerHTTP(ctx context.Context, method, address string, headers M, body []byte, maximum int) (M, error) {
	return s.workerFetch(ctx, nil, method, address, headers, body, maximum, 5, 30, workerExternal)
}

func (s *Server) workerFetch(ctx context.Context, p *workerPipe, method, address string, headers M, body []byte, maximum, connect, timeout int, endpoint workerEndpoint) (M, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Duration(timeout+5)*time.Second)
	defer cancel()
	ip, err := workerIP(ctx, address, endpoint)
	if err != nil {
		return nil, err
	}
	msg := M{"action": "http", "url": address, "address": ip, "method": method, "headers": headers,
		"body": base64.StdEncoding.EncodeToString(body), "connect": connect, "timeout": timeout, "maximum": maximum}
	res, err := s.workerCommand(ctx, p, msg)
	if err != nil {
		return nil, err
	}
	switch res["error"] {
	case "tls":
		return res, fault(422, "tls-or-signature")
	case "too-large":
		return res, fault(422, "connector-response")
	case "":
	default:
		return res, fault(503, "network")
	}
	raw, err := base64.StdEncoding.DecodeString(str(res["body"]))
	if err != nil || len(raw) > maximum || num(res["status"]) < 100 || num(res["status"]) > 599 {
		return nil, workerProtocol
	}
	res["body"], res["status"], res["after"] = raw, num(res["status"]), num(res["after"])
	return res, nil
}

func workerSigned(keyID, key, method, address string, raw []byte, headers M) error {
	secret, err := base64.StdEncoding.DecodeString(key)
	if err != nil || len(secret) != 32 || keyID == "" {
		return fault(403, "signature-credential")
	}
	now := time.Now().Unix()
	digest := sha256.Sum256(raw)
	content := "sha-256=:" + base64.StdEncoding.EncodeToString(digest[:]) + ":"
	fields := `("@method" "@target-uri" "content-digest" "idempotency-key")`
	params := fmt.Sprintf(`%s;created=%d;expires=%d;nonce="%s";keyid="%s";alg="hmac-sha256"`, fields, now, now+120, uuid(), keyID)
	base := fmt.Sprintf("\"@method\": %s\n\"@target-uri\": %s\n\"content-digest\": %s\n\"idempotency-key\": %s\n\"@signature-params\": %s",
		method, address, content, str(headers["Idempotency-Key"]), params)
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(base))
	headers["Content-Digest"] = content
	headers["Signature-Input"] = "sig1=" + params
	headers["Signature"] = "sig1=:" + base64.StdEncoding.EncodeToString(mac.Sum(nil)) + ":"
	return nil
}

func workerFailure(err error) workerOutcome {
	var issue *Fault
	if errors.As(err, &issue) && issue.Status < 500 {
		state := "failed"
		if issue.Status == 403 || issue.Status == 409 {
			state = "blocked"
		}
		return workerOutcome{state, 0, issue.Code, 0}
	}
	return workerOutcome{"retry", 0, "network", 0}
}

func workerRejected(reply M) workerOutcome {
	status := num(reply["status"])
	state := "failed"
	if status == 408 || status == 429 || status >= 500 {
		state = "retry"
	}
	return workerOutcome{state, status, "http-" + str(status), num(reply["after"])}
}
