package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"strconv"
	"strings"
	"time"
)

type httpResult struct {
	Status  int               `json:"status"`
	Body    []byte            `json:"body"`
	Headers map[string]string `json:"headers"`
	Cookies []string          `json:"cookies"`
	Error   string            `json:"error"`
	After   int64             `json:"after"`
}

var errTLS = errors.New("certificate or handshake failure")

func retryAfter(value string) int64 {
	if len(value) <= 10 {
		if seconds, err := strconv.ParseUint(value, 10, 64); err == nil {
			return int64(seconds)
		}
	}
	when, err := http.ParseTime(value)
	if err != nil {
		return 0
	}
	return max(0, when.Unix()-time.Now().Unix())
}

func pinnedTransport(host, address string, connect time.Duration) *http.Transport {
	return &http.Transport{
		DisableCompression: true,
		DisableKeepAlives:  true,
		DialTLSContext: func(ctx context.Context, network, endpoint string) (net.Conn, error) {
			ctx, cancel := context.WithTimeout(ctx, connect)
			defer cancel()
			_, port, err := net.SplitHostPort(endpoint)
			if err != nil {
				return nil, err
			}
			var dialer net.Dialer
			conn, err := dialer.DialContext(ctx, network, net.JoinHostPort(address, port))
			if err != nil {
				return nil, err
			}
			secure := tls.Client(conn, &tls.Config{ServerName: host, MinVersion: tls.VersionTLS12})
			if err := secure.HandshakeContext(ctx); err != nil {
				conn.Close()
				if ctx.Err() != nil {
					return nil, ctx.Err()
				}
				return nil, errTLS
			}
			return secure, nil
		},
	}
}

func sendHTTP(job deliveryRequest) httpResult {
	result := httpResult{Headers: map[string]string{}, Cookies: []string{}, Body: []byte{}, Error: "network"}
	ip, err := netip.ParseAddr(job.Address)
	if err != nil || ip.Zone() != "" || job.Method == "" || job.Connect <= 0 || job.Timeout <= 0 || job.Maximum < 0 {
		return result
	}
	timeout := time.Duration(job.Timeout * float64(time.Second))
	connect := time.Duration(job.Connect * float64(time.Second))
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, job.Method, job.URL, bytes.NewReader(job.Body))
	if err != nil || req.URL.Scheme != "https" || req.URL.Hostname() == "" || req.URL.User != nil || req.URL.Fragment != "" {
		return result
	}
	for key, value := range job.Headers {
		if strings.EqualFold(key, "Host") {
			req.Host = value
		} else {
			req.Header.Set(key, value)
		}
	}
	transport := pinnedTransport(req.URL.Hostname(), ip.String(), min(connect, timeout))
	defer transport.CloseIdleConnections()
	response, err := transport.RoundTrip(req)
	if err != nil {
		if errors.Is(err, errTLS) {
			result.Error = "tls"
		}
		return result
	}
	defer response.Body.Close()
	result.Status = response.StatusCode
	result.After = retryAfter(response.Header.Get("Retry-After"))
	for key, values := range response.Header {
		if strings.EqualFold(key, "Set-Cookie") {
			result.Cookies = append(result.Cookies, values...)
		} else {
			result.Headers[strings.ToLower(key)] = strings.Join(values, ", ")
		}
	}
	if job.Maximum > 0 {
		meta, err := json.Marshal(result)
		if err != nil || len(meta) >= maxLine {
			return httpResult{Error: "too-large", Status: result.Status, Body: []byte{}, Headers: map[string]string{}, Cookies: []string{}}
		}
		limit := min(job.Maximum, int64((maxLine-len(meta)-1)/4*3))
		raw, err := io.ReadAll(io.LimitReader(response.Body, limit+1))
		if err != nil {
			result.Status = 0
			return result
		}
		if int64(len(raw)) > limit {
			result.Error = "too-large"
			return result
		}
		result.Body = raw
	}
	result.Error = ""
	return result
}
