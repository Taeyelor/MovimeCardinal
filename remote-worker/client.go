package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"time"
)

type renderSettings struct {
	Preset  string `json:"preset"`
	CRF720  int    `json:"crf_720"`
	CRF1080 int    `json:"crf_1080"`
	Threads int    `json:"threads"`
}

type job struct {
	ID          int64          `json:"id"`
	Attempts    int            `json:"attempts"`
	EpisodeID   int            `json:"episode_id"`
	Attempt     int            `json:"attempt"`
	SourceBytes int64          `json:"source_bytes"`
	Settings    renderSettings `json:"settings"`
}

type apiError struct {
	Status  int
	Message string
}

func (e *apiError) Error() string {
	return fmt.Sprintf("server replied %d: %s", e.Status, e.Message)
}

func leaseLost(err error) bool {
	var api *apiError
	return errors.As(err, &api) && api.Status == http.StatusConflict
}

func notFound(err error) bool {
	var api *apiError
	return errors.As(err, &api) && api.Status == http.StatusNotFound
}

type client struct {
	base  string
	token string
	http  *http.Client
}

func newClient(base, token string, insecure bool) *client {
	transport := &http.Transport{
		Proxy:                 http.ProxyFromEnvironment,
		MaxIdleConns:          4,
		MaxIdleConnsPerHost:   2,
		IdleConnTimeout:       90 * time.Second,
		ResponseHeaderTimeout: 60 * time.Second,
		ExpectContinueTimeout: 5 * time.Second,
		ForceAttemptHTTP2:     true,
	}
	if insecure {
		transport.TLSClientConfig = &tls.Config{InsecureSkipVerify: true}
	}
	return &client{
		base:  base,
		token: token,
		http:  &http.Client{Transport: transport},
	}
}

func (c *client) request(ctx context.Context, method, path string, body io.Reader, length int64,
	headers map[string]string) (*http.Response, error) {
	request, err := http.NewRequestWithContext(ctx, method, c.base+path, body)
	if err != nil {
		return nil, err
	}
	if length > 0 {
		request.ContentLength = length
	}
	request.Header.Set("Authorization", "Bearer "+c.token)
	for name, value := range headers {
		request.Header.Set(name, value)
	}
	return c.http.Do(request)
}

func replyMessage(body io.Reader) string {
	var document struct {
		Error string `json:"error"`
	}
	content, err := io.ReadAll(io.LimitReader(body, 1<<16))
	if err != nil {
		return "no response body"
	}
	if json.Unmarshal(content, &document) == nil && document.Error != "" {
		return document.Error
	}
	if len(content) == 0 {
		return "no response body"
	}
	if len(content) > 200 {
		content = content[:200]
	}
	return string(content)
}

func (c *client) jsonCall(ctx context.Context, method, path string, payload, out any) error {
	var body io.Reader
	if payload != nil {
		encoded, err := json.Marshal(payload)
		if err != nil {
			return err
		}
		body = bytes.NewReader(encoded)
	}
	response, err := c.request(ctx, method, path, body, 0, map[string]string{"Content-Type": "application/json"})
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return &apiError{Status: response.StatusCode, Message: replyMessage(response.Body)}
	}
	if out == nil {
		io.Copy(io.Discard, response.Body)
		return nil
	}
	if err := json.NewDecoder(response.Body).Decode(out); err != nil {
		return fmt.Errorf("decode %s: %w", path, err)
	}
	return nil
}

func (c *client) claim(ctx context.Context) (*job, error) {
	var reply struct {
		Job *job `json:"job"`
	}
	if err := c.jsonCall(ctx, http.MethodPost, "/claim", map[string]any{}, &reply); err != nil {
		return nil, err
	}
	return reply.Job, nil
}

func (c *client) progress(ctx context.Context, target *job, percent int, detail string) error {
	payload := map[string]any{"attempts": target.Attempts, "percent": percent, "detail": detail}
	return c.jsonCall(ctx, http.MethodPost, fmt.Sprintf("/job/%d/progress", target.ID), payload, nil)
}

func (c *client) release(ctx context.Context, target *job) error {
	payload := map[string]any{"attempts": target.Attempts}
	return c.jsonCall(ctx, http.MethodPost, fmt.Sprintf("/job/%d/release", target.ID), payload, nil)
}

func (c *client) fail(ctx context.Context, target *job, message string) error {
	payload := map[string]any{"attempts": target.Attempts, "error": message}
	return c.jsonCall(ctx, http.MethodPost, fmt.Sprintf("/job/%d/fail", target.ID), payload, nil)
}

func (c *client) complete(ctx context.Context, target *job) error {
	payload := map[string]any{"attempts": target.Attempts}
	return c.jsonCall(ctx, http.MethodPost, fmt.Sprintf("/job/%d/complete", target.ID), payload, nil)
}

func (c *client) subtitle(ctx context.Context, target *job) ([]byte, error) {
	response, err := c.request(ctx, http.MethodGet,
		fmt.Sprintf("/job/%d/subtitle?attempts=%d", target.ID, target.Attempts), nil, 0, nil)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return nil, &apiError{Status: response.StatusCode, Message: replyMessage(response.Body)}
	}
	return io.ReadAll(io.LimitReader(response.Body, 4<<20))
}

func (c *client) source(ctx context.Context, target *job, offset int64) (*http.Response, error) {
	headers := map[string]string{}
	if offset > 0 {
		headers["Range"] = "bytes=" + strconv.FormatInt(offset, 10) + "-"
	}
	response, err := c.request(ctx, http.MethodGet,
		fmt.Sprintf("/job/%d/source?attempts=%d", target.ID, target.Attempts), nil, 0, headers)
	if err != nil {
		return nil, err
	}
	if response.StatusCode != http.StatusOK && response.StatusCode != http.StatusPartialContent {
		message := replyMessage(response.Body)
		response.Body.Close()
		return nil, &apiError{Status: response.StatusCode, Message: message}
	}
	return response, nil
}

func (c *client) upload(ctx context.Context, target *job, height int, content io.Reader, size int64) (string, error) {
	response, err := c.request(ctx, http.MethodPut,
		fmt.Sprintf("/job/%d/output/%d?attempts=%d", target.ID, height, target.Attempts),
		content, size, map[string]string{"Content-Type": "video/mp4"})
	if err != nil {
		return "", err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return "", &apiError{Status: response.StatusCode, Message: replyMessage(response.Body)}
	}
	var reply struct {
		SHA256 string `json:"sha256"`
	}
	if err := json.NewDecoder(response.Body).Decode(&reply); err != nil {
		return "", fmt.Errorf("decode upload reply: %w", err)
	}
	return reply.SHA256, nil
}

func serverBase(value string) (string, error) {
	trimmed := value
	for len(trimmed) > 0 && trimmed[len(trimmed)-1] == '/' {
		trimmed = trimmed[:len(trimmed)-1]
	}
	parsed, err := url.Parse(trimmed)
	if err != nil {
		return "", err
	}
	if parsed.Scheme != "https" && parsed.Scheme != "http" {
		return "", fmt.Errorf("use an http or https server address")
	}
	if parsed.Host == "" {
		return "", fmt.Errorf("the server address has no host")
	}
	return trimmed, nil
}
