package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"sync"
	"syscall"
	"time"
)

var errEmptyQueue = errors.New("no render job is waiting")

type runner struct {
	client       *client
	tools        *tools
	workRoot     string
	encoder      string
	preset       string
	threads      int
	bitrate1080  string
	bitrate720   string
	pollInterval time.Duration
}

func main() {
	server := flag.String("server", envOr("CARDINAL_WORKER_SERVER", "https://vdd.helium.cloudtouch.ir/worker-api"),
		"base URL of the Cardinal worker API")
	tokenFile := flag.String("token-file", envOr("CARDINAL_WORKER_TOKEN_FILE", defaultTokenFile()),
		"file holding the worker token")
	token := flag.String("token", envOr("CARDINAL_REMOTE_WORKER_TOKEN", ""),
		"worker token (prefer the token file or the environment)")
	workDir := flag.String("workdir", envOr("CARDINAL_WORKER_WORKDIR", defaultWorkDir()),
		"directory for downloaded sources, subtitles and renditions")
	encoder := flag.String("encoder", envOr("CARDINAL_WORKER_ENCODER", "libx265"),
		"video encoder: libx265 or videotoolbox")
	preset := flag.String("preset", "", "override the x265 preset sent by the server")
	threads := flag.Int("threads", 0, "override the x265 pool size sent by the server")
	bitrate1080 := flag.String("bitrate-1080", "4M", "target bitrate for the videotoolbox 1080p encoder")
	bitrate720 := flag.String("bitrate-720", "2M", "target bitrate for the videotoolbox 720p encoder")
	idle := flag.Duration("idle", 10*time.Second, "delay between polls of an empty queue")
	once := flag.Bool("once", false, "process a single job and exit")
	insecure := flag.Bool("insecure-skip-verify", false, "skip TLS verification, for testing only")
	flag.Parse()

	if *encoder != "libx265" && *encoder != "videotoolbox" {
		fatal(fmt.Errorf("-encoder must be libx265 or videotoolbox"))
	}
	base, err := serverBase(*server)
	if err != nil {
		fatal(err)
	}
	if *token == "" {
		value, err := os.ReadFile(*tokenFile)
		if err != nil {
			fatal(fmt.Errorf("read the worker token: %w", err))
		}
		*token = string(trimToken(value))
	}
	if len(*token) < 32 {
		fatal(fmt.Errorf("the worker token must contain at least 32 characters"))
	}
	if err := os.MkdirAll(*workDir, 0o700); err != nil {
		fatal(err)
	}
	if absolute, err := filepath.Abs(*workDir); err != nil {
		fatal(err)
	} else {
		*workDir = absolute
	}
	built, err := installTools(*workDir)
	if err != nil {
		fatal(err)
	}
	logf("server %s", base)
	logf("working directory %s", *workDir)
	logf("encoder %s, preset %s, threads %d", *encoder, displayPreset(*preset), *threads)

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	service := &runner{
		client:       newClient(base, *token, *insecure),
		tools:        built,
		workRoot:     *workDir,
		encoder:      *encoder,
		preset:       *preset,
		threads:      *threads,
		bitrate1080:  *bitrate1080,
		bitrate720:   *bitrate720,
		pollInterval: *idle,
	}
	for {
		err := service.round(ctx)
		if err == nil {
			if *once {
				return
			}
			continue
		}
		if !errors.Is(err, errEmptyQueue) {
			logf("error: %s", err)
		}
		if *once {
			if errors.Is(err, errEmptyQueue) {
				return
			}
			fatal(err)
		}
		select {
		case <-ctx.Done():
			logf("stopped")
			return
		case <-time.After(service.pollInterval):
		}
	}
}

func (r *runner) round(ctx context.Context) error {
	claimed, err := r.client.claim(ctx)
	if err != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return err
	}
	if claimed == nil {
		return errEmptyQueue
	}
	logf("job %d: episode %d attempt %d", claimed.ID, claimed.EpisodeID, claimed.Attempt)
	err = r.process(ctx, claimed)
	switch {
	case err == nil:
		logf("job %d: renditions uploaded, waiting for review", claimed.ID)
	case errors.Is(err, errEmptyQueue):
		return err
	case ctx.Err() != nil:
		r.releaseJob(claimed, "worker interrupted")
		return err
	case leaseLost(err):
		logf("job %d: the server reassigned this job", claimed.ID)
	default:
		logf("job %d: %s", claimed.ID, err)
		r.failJob(claimed, err.Error())
	}
	return nil
}

func (r *runner) process(ctx context.Context, target *job) error {
	directory := filepath.Join(r.workRoot, fmt.Sprintf("job-%d", target.ID))
	if err := os.RemoveAll(directory); err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(directory, "fonts"), 0o700); err != nil {
		return err
	}
	defer os.RemoveAll(directory)

	jobCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	heartbeat := newReporter(r.client, target, cancel)
	go heartbeat.loop(jobCtx)
	defer heartbeat.wait()

	subtitle, err := r.client.subtitle(jobCtx, target)
	if err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(directory, "subtitle.ass"), applyFont(subtitle), 0o600); err != nil {
		return err
	}
	font, err := os.ReadFile(r.tools.font)
	if err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(directory, "fonts", "Vazirmatn.ttf"), font, 0o600); err != nil {
		return err
	}
	if err := r.downloadSource(jobCtx, target, filepath.Join(directory, "source"), heartbeat.report); err != nil {
		return err
	}
	outputs, err := r.encodeRenditions(jobCtx, target, directory, heartbeat.report)
	if err != nil {
		return err
	}
	for _, item := range renditions {
		if err := r.uploadRendition(jobCtx, target, item.height, outputs[item.height], heartbeat.report); err != nil {
			return err
		}
	}
	return r.client.complete(jobCtx, target)
}

func (r *runner) downloadSource(ctx context.Context, target *job, destination string, report progressFunc) error {
	part := destination + ".part"
	var lastErr error
	for attempt := 0; attempt < 6; attempt++ {
		if attempt > 0 {
			wait := time.Duration(attempt) * 2 * time.Second
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(wait):
			}
		}
		offset := int64(0)
		if info, err := os.Stat(part); err == nil {
			offset = info.Size()
		}
		response, err := r.client.source(ctx, target, offset)
		if err != nil {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			lastErr = err
			continue
		}
		if offset > 0 && response.StatusCode == 200 {
			if err := os.Remove(part); err != nil {
				response.Body.Close()
				return err
			}
			offset = 0
		}
		total := target.SourceBytes
		if total <= 0 {
			total = -1
		}
		file, err := os.OpenFile(part, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600)
		if err != nil {
			response.Body.Close()
			return err
		}
		written, copyErr := io.Copy(&progressWriter{file: file, offset: offset, total: total,
			report: report, last: -1, updated: time.Now()}, response.Body)
		response.Body.Close()
		if closeErr := file.Close(); copyErr == nil {
			copyErr = closeErr
		}
		if copyErr != nil {
			lastErr = copyErr
			if ctx.Err() != nil {
				return ctx.Err()
			}
			continue
		}
		if total > 0 && offset+written < total {
			lastErr = fmt.Errorf("the source download stopped at %d of %d bytes", offset+written, total)
			continue
		}
		if err := os.Rename(part, destination); err != nil {
			return err
		}
		report(0, "دریافت فایل منبع کامل شد")
		return nil
	}
	return fmt.Errorf("download the source: %w", lastErr)
}

func (r *runner) uploadRendition(ctx context.Context, target *job, height int, path string, report progressFunc) error {
	if path == "" {
		return fmt.Errorf("%dp rendition is missing", height)
	}
	var lastErr error
	for attempt := 0; attempt < 4; attempt++ {
		if attempt > 0 {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(time.Duration(attempt) * 3 * time.Second):
			}
		}
		file, err := os.Open(path)
		if err != nil {
			return err
		}
		info, err := file.Stat()
		if err != nil {
			file.Close()
			return err
		}
		report(100, fmt.Sprintf("بارگذاری %dp", height))
		digest := sha256.New()
		remote, err := r.client.upload(ctx, target, height, io.TeeReader(file, digest), info.Size())
		file.Close()
		if err == nil && remote == hex.EncodeToString(digest.Sum(nil)) {
			logf("job %d: %dp uploaded (%d bytes)", target.ID, height, info.Size())
			return nil
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if leaseLost(err) {
			return err
		}
		if err != nil {
			lastErr = err
		} else {
			lastErr = fmt.Errorf("%dp upload checksum mismatch", height)
		}
	}
	return fmt.Errorf("upload %dp: %w", height, lastErr)
}

func (r *runner) releaseJob(target *job, reason string) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if err := r.client.release(ctx, target); err != nil {
		logf("job %d: release failed: %s", target.ID, err)
		return
	}
	logf("job %d: released (%s)", target.ID, reason)
}

func (r *runner) failJob(target *job, message string) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if err := r.client.fail(ctx, target, message); err != nil {
		logf("job %d: cannot report the failure: %s", target.ID, err)
		return
	}
	logf("job %d: reported as failed", target.ID)
}

type progressWriter struct {
	file    *os.File
	offset  int64
	total   int64
	written int64
	last    int
	updated time.Time
	report  progressFunc
}

func (w *progressWriter) Write(chunk []byte) (int, error) {
	count, err := w.file.Write(chunk)
	w.written += int64(count)
	if w.total > 0 {
		fraction := float64(w.offset+w.written) / float64(w.total)
		if fraction > 1 {
			fraction = 1
		}
		percent := int(fraction * 100)
		if percent != w.last && time.Since(w.updated) > 2*time.Second {
			w.last = percent
			w.updated = time.Now()
			w.report(0, fmt.Sprintf("دریافت فایل منبع %d%%", percent))
		}
	}
	return count, err
}

type reporter struct {
	client  *client
	job     *job
	cancel  context.CancelFunc
	mutex   sync.Mutex
	percent int
	detail  string
	once    sync.Once
	signal  chan struct{}
	done    chan struct{}
}

func newReporter(client *client, target *job, cancel context.CancelFunc) *reporter {
	return &reporter{client: client, job: target, cancel: cancel,
		signal: make(chan struct{}), done: make(chan struct{})}
}

func (r *reporter) report(percent int, detail string) {
	r.mutex.Lock()
	r.percent, r.detail = percent, detail
	r.mutex.Unlock()
}

func (r *reporter) loop(ctx context.Context) {
	defer close(r.done)
	ticker := time.NewTicker(20 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-r.signal:
			return
		case <-ticker.C:
		}
		r.mutex.Lock()
		percent, detail := r.percent, r.detail
		r.mutex.Unlock()
		if err := r.client.progress(ctx, r.job, percent, detail); err != nil {
			if leaseLost(err) {
				logf("job %d: the lease is gone", r.job.ID)
				r.cancel()
				return
			}
			logf("job %d: heartbeat failed: %s", r.job.ID, err)
		}
	}
}

func (r *reporter) wait() {
	r.once.Do(func() { close(r.signal) })
	<-r.done
}

func trimToken(value []byte) []byte {
	trimmed := make([]byte, 0, len(value))
	for _, character := range value {
		if character != '\n' && character != '\r' && character != ' ' && character != '\t' {
			trimmed = append(trimmed, character)
		}
	}
	return trimmed
}

func displayPreset(value string) string {
	if value == "" {
		return "from the server"
	}
	return value
}

func envOr(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}

func defaultWorkDir() string {
	cache, err := os.UserCacheDir()
	if err != nil {
		return filepath.Join(os.TempDir(), "cardinal-worker")
	}
	return filepath.Join(cache, "cardinal-worker")
}

func defaultTokenFile() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return ".cardinal-worker-token"
	}
	return filepath.Join(home, ".cardinal-worker", "token")
}

func logf(format string, args ...any) {
	fmt.Printf("%s %s\n", time.Now().Format("15:04:05"), fmt.Sprintf(format, args...))
}

func fatal(err error) {
	fmt.Fprintf(os.Stderr, "cardinal-worker: %s\n", err)
	os.Exit(2)
}
