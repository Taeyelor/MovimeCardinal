package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"
)

const renderTimeout = 6 * time.Hour

type progressFunc func(percent int, detail string)

type rendition struct {
	height  int
	width   int
	audio   string
	hardsub bool
	scaling string
}

var renditions = []rendition{
	{height: 1080, width: 1920, audio: "128k", hardsub: true},
	{height: 720, width: 1280, audio: "96k", hardsub: false, scaling: ":flags=lanczos"},
}

type probeInfo struct {
	Streams []struct {
		CodecType string `json:"codec_type"`
		CodecName string `json:"codec_name"`
		Width     int    `json:"width"`
		Height    int    `json:"height"`
		PixFmt    string `json:"pix_fmt"`
	} `json:"streams"`
	Format struct {
		Duration string `json:"duration"`
	} `json:"format"`
}

var (
	fontOverride = regexp.MustCompile(`\\fn[^\\}]*`)
	scriptHeader = regexp.MustCompile(`^\[`)
)

func applyFont(document []byte) []byte {
	text := strings.ReplaceAll(string(document), "\r\n", "\n")
	lines := strings.Split(text, "\n")
	if last := len(lines) - 1; last >= 0 && lines[last] == "" {
		lines = lines[:last]
	}
	var fields []string
	inStyles := false
	output := make([]string, 0, len(lines))
	for _, line := range lines {
		trimmed := strings.TrimSpace(line)
		if scriptHeader.MatchString(trimmed) {
			inStyles = strings.EqualFold(trimmed, "[v4+ styles]") || strings.EqualFold(trimmed, "[v4 styles]")
		}
		label, content, _ := strings.Cut(line, ":")
		name := strings.ToLower(strings.TrimSpace(label))
		if inStyles && name == "format" {
			parts := strings.Split(content, ",")
			fields = fields[:0]
			for _, part := range parts {
				fields = append(fields, strings.ToLower(strings.TrimSpace(part)))
			}
		}
		if inStyles && name == "style" && len(fields) > 0 {
			values := strings.Split(content, ",")
			if len(values) == len(fields) {
				if index := fieldIndex(fields, "fontname"); index >= 0 {
					values[index] = "Vazirmatn"
				}
				if index := fieldIndex(fields, "encoding"); index >= 0 {
					values[index] = "-1"
				}
				line = label + ":" + strings.Join(values, ",")
			}
		}
		if name == "dialogue" {
			line = fontOverride.ReplaceAllString(line, `\fnVazirmatn`)
		}
		output = append(output, line)
	}
	return []byte(strings.Join(output, "\n") + "\n")
}

func fieldIndex(fields []string, name string) int {
	for index, field := range fields {
		if field == name {
			return index
		}
	}
	return -1
}

func (r *runner) probe(ctx context.Context, path string) (probeInfo, error) {
	var info probeInfo
	command := exec.CommandContext(ctx, r.tools.ffprobe,
		"-v", "error", "-show_streams", "-show_format", "-of", "json", path)
	content, err := command.Output()
	if err != nil {
		return info, fmt.Errorf("ffprobe %s: %w", filepath.Base(path), err)
	}
	if err := json.Unmarshal(content, &info); err != nil {
		return info, fmt.Errorf("ffprobe %s: %w", filepath.Base(path), err)
	}
	return info, nil
}

func mediaDuration(info probeInfo) float64 {
	value, err := strconv.ParseFloat(info.Format.Duration, 64)
	if err != nil || value < 0 {
		return 0
	}
	return value
}

func (r *runner) threadCount(settings renderSettings) int {
	threads := settings.Threads
	if r.threads > 0 {
		threads = r.threads
	}
	if limit := runtime.NumCPU(); limit > 0 && threads > limit {
		threads = limit
	}
	if threads < 1 {
		threads = 1
	}
	return threads
}

func (r *runner) encodeRenditions(ctx context.Context, target *job, directory string, report progressFunc) (map[int]string, error) {
	source := filepath.Join(directory, "source")
	settings := target.Settings
	if r.preset != "" {
		settings.Preset = r.preset
	}
	threads := r.threadCount(settings)
	info, err := r.probe(ctx, source)
	if err != nil {
		return nil, err
	}
	length := mediaDuration(info)
	if length <= 0 {
		return nil, fmt.Errorf("source duration is unknown")
	}
	outputs := map[int]string{}
	for index, item := range renditions {
		origin := source
		if index > 0 {
			origin = filepath.Join(directory, "1080.mp4")
		}
		filter := fmt.Sprintf("scale=%d:%d:force_original_aspect_ratio=decrease:force_divisible_by=2%s,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1",
			item.width, item.height, item.scaling, item.width, item.height)
		if item.hardsub {
			filter += ",ass=subtitle.ass:fontsdir=fonts"
		}
		output := filepath.Join(directory, fmt.Sprintf("%d.mp4", item.height))
		args := []string{"-nostdin", "-v", "error", "-progress", "pipe:1", "-nostats",
			"-i", origin, "-map", "0:v:0", "-map", "0:a:0", "-vf", filter}
		args = append(args, r.videoArgs(item, settings, threads)...)
		if item.hardsub {
			args = append(args, "-c:a", "aac", "-b:a", item.audio)
		} else {
			args = append(args, "-c:a", "copy")
		}
		args = append(args, "-movflags", "+faststart", output)
		report(index*50, fmt.Sprintf("%dp", item.height))
		if err := r.runFFmpeg(ctx, directory, args, length, index, item.height, report); err != nil {
			return nil, err
		}
		produced, err := r.probe(ctx, output)
		if err != nil {
			return nil, err
		}
		if err := validateRendition(produced, item); err != nil {
			return nil, err
		}
		outputs[item.height] = output
	}
	return outputs, nil
}

func (r *runner) videoArgs(item rendition, settings renderSettings, threads int) []string {
	crf := settings.CRF720
	bitrate := r.bitrate720
	if item.height == 1080 {
		crf = settings.CRF1080
		bitrate = r.bitrate1080
	}
	if r.encoder == "videotoolbox" {
		return []string{"-c:v", "hevc_videotoolbox", "-b:v", bitrate, "-allow_sw", "1",
			"-pix_fmt", "yuv420p", "-tag:v", "hvc1"}
	}
	return []string{"-c:v", "libx265", "-preset", settings.Preset, "-crf", strconv.Itoa(crf),
		"-x265-params", fmt.Sprintf("aq-mode=3:pools=%d:frame-threads=1", threads),
		"-pix_fmt", "yuv420p", "-tag:v", "hvc1"}
}

func validateRendition(info probeInfo, item rendition) error {
	var video, audio *struct {
		CodecType string `json:"codec_type"`
		CodecName string `json:"codec_name"`
		Width     int    `json:"width"`
		Height    int    `json:"height"`
		PixFmt    string `json:"pix_fmt"`
	}
	for index := range info.Streams {
		stream := &info.Streams[index]
		switch stream.CodecType {
		case "video":
			if video == nil {
				video = stream
			}
		case "audio":
			if audio == nil {
				audio = stream
			}
		}
	}
	if video == nil || video.Height != item.height || video.Width != item.width ||
		video.CodecName != "hevc" || video.PixFmt != "yuv420p" ||
		audio == nil || audio.CodecName != "aac" || mediaDuration(info) <= 0 {
		return fmt.Errorf("invalid %dp rendition", item.height)
	}
	return nil
}

func (r *runner) runFFmpeg(ctx context.Context, directory string, args []string, length float64, index, height int, report progressFunc) error {
	stepCtx, cancel := context.WithTimeout(ctx, renderTimeout)
	defer cancel()
	command := exec.CommandContext(stepCtx, r.tools.ffmpeg, args...)
	command.Dir = directory
	var failures bytes.Buffer
	command.Stderr = &failures
	stdout, err := command.StdoutPipe()
	if err != nil {
		return err
	}
	if err := command.Start(); err != nil {
		return fmt.Errorf("start ffmpeg: %w", err)
	}
	scanner := bufio.NewScanner(stdout)
	scanner.Buffer(make([]byte, 0, 64<<10), 1<<20)
	last := -1
	for scanner.Scan() {
		key, value, found := strings.Cut(scanner.Text(), "=")
		if !found || key != "out_time_us" || length <= 0 {
			continue
		}
		microseconds, err := strconv.ParseInt(strings.TrimSpace(value), 10, 64)
		if err != nil {
			continue
		}
		fraction := float64(microseconds) / 1000000 / length
		if fraction < 0 {
			fraction = 0
		}
		if fraction > 1 {
			fraction = 1
		}
		percent := int((float64(index) + fraction) * 50)
		if percent != last {
			report(percent, fmt.Sprintf("%dp", height))
			last = percent
		}
	}
	if err := command.Wait(); err != nil {
		if stepCtx.Err() != nil {
			return fmt.Errorf("%dp render timed out after %s", height, renderTimeout)
		}
		message := strings.TrimSpace(failures.String())
		if message == "" {
			message = err.Error()
		} else {
			lines := strings.Split(message, "\n")
			message = strings.TrimSpace(lines[len(lines)-1])
		}
		return fmt.Errorf("%dp: %s", height, message)
	}
	return nil
}
