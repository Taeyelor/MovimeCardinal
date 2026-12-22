package main

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (function roundTripFunc) RoundTrip(request *http.Request) (*http.Response, error) {
	return function(request)
}

func TestUploadSendsContentLength(t *testing.T) {
	content := strings.NewReader("hardsub payload")
	size := int64(content.Len())
	var length int64
	worker := newClient("https://worker.example/worker-api", "00000000000000000000000000000000", false)
	worker.http = &http.Client{Transport: roundTripFunc(func(request *http.Request) (*http.Response, error) {
		length = request.ContentLength
		io.Copy(io.Discard, request.Body)
		return &http.Response{
			StatusCode: http.StatusOK,
			Header:     make(http.Header),
			Body:       io.NopCloser(strings.NewReader(`{"sha256":"c0ffee"}`)),
		}, nil
	})}
	digest, err := worker.upload(context.Background(), &job{ID: 4, Attempts: 2}, 1080,
		content, size)
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if digest != "c0ffee" {
		t.Fatalf("checksum = %q, want c0ffee", digest)
	}
	if length != size {
		t.Fatalf("ContentLength = %d, want %d; a chunked upload is rejected by the gateway", length, size)
	}
}
