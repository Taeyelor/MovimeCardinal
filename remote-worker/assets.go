package main

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
)

//go:embed assets/ffmpeg-darwin-arm64.gz
var ffmpegArchive []byte

//go:embed assets/ffprobe-darwin-arm64.gz
var ffprobeArchive []byte

//go:embed assets/Vazirmatn-Regular.ttf
var fontFile []byte

type tools struct {
	ffmpeg  string
	ffprobe string
	font    string
}

func installTools(root string) (*tools, error) {
	if runtime.GOOS != "darwin" || runtime.GOARCH != "arm64" {
		return nil, fmt.Errorf("this build targets macOS on Apple Silicon, not %s/%s", runtime.GOOS, runtime.GOARCH)
	}
	if absolute, err := filepath.Abs(root); err == nil {
		root = absolute
	}
	sum := sha256.Sum256(ffmpegArchive)
	directory := filepath.Join(root, "tools-"+hex.EncodeToString(sum[:8]))
	items := []struct {
		name    string
		archive []byte
	}{{"ffmpeg", ffmpegArchive}, {"ffprobe", ffprobeArchive}}
	for _, item := range items {
		path := filepath.Join(directory, item.name)
		if info, err := os.Stat(path); err == nil && info.Size() > 0 && info.Mode()&0o111 != 0 {
			continue
		}
		if err := os.MkdirAll(directory, 0o700); err != nil {
			return nil, err
		}
		if err := extract(item.archive, path); err != nil {
			return nil, fmt.Errorf("extract %s: %w", item.name, err)
		}
	}
	font := filepath.Join(root, "Vazirmatn-Regular.ttf")
	if err := writeFile(font, fontFile); err != nil {
		return nil, fmt.Errorf("write font: %w", err)
	}
	return &tools{
		ffmpeg:  filepath.Join(directory, "ffmpeg"),
		ffprobe: filepath.Join(directory, "ffprobe"),
		font:    font,
	}, nil
}

func extract(archive []byte, target string) error {
	reader, err := gzip.NewReader(bytes.NewReader(archive))
	if err != nil {
		return err
	}
	defer reader.Close()
	return writeStream(target, reader)
}

func writeFile(target string, content []byte) error {
	if info, err := os.Stat(target); err == nil && info.Size() == int64(len(content)) {
		return nil
	}
	return writeStream(target, bytes.NewReader(content))
}

func writeStream(target string, source io.Reader) error {
	temporary, err := os.CreateTemp(filepath.Dir(target), ".cardinal-*")
	if err != nil {
		return err
	}
	defer os.Remove(temporary.Name())
	if _, err := io.Copy(temporary, source); err != nil {
		temporary.Close()
		return err
	}
	if err := temporary.Close(); err != nil {
		return err
	}
	if err := os.Chmod(temporary.Name(), 0o700); err != nil {
		return err
	}
	return os.Rename(temporary.Name(), target)
}
