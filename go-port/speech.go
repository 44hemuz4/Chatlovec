package main

import (
	"context"
	"encoding/binary"
	"fmt"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

func wav(path string, pcm []int16) error {
	f, e := os.Create(path)
	if e != nil {
		return e
	}
	defer f.Close()
	h := make([]byte, 44)
	copy(h, "RIFF")
	binary.LittleEndian.PutUint32(h[4:], uint32(36+len(pcm)*2))
	copy(h[8:], "WAVEfmt ")
	binary.LittleEndian.PutUint32(h[16:], 16)
	binary.LittleEndian.PutUint16(h[20:], 1)
	binary.LittleEndian.PutUint16(h[22:], 1)
	binary.LittleEndian.PutUint32(h[24:], 16000)
	binary.LittleEndian.PutUint32(h[28:], 32000)
	binary.LittleEndian.PutUint16(h[32:], 2)
	binary.LittleEndian.PutUint16(h[34:], 16)
	copy(h[36:], "data")
	binary.LittleEndian.PutUint32(h[40:], uint32(len(pcm)*2))
	if _, e = f.Write(h); e != nil {
		return e
	}
	var block [8192]byte
	for i := 0; i < len(pcm); {
		n := len(pcm) - i
		if n > len(block)/2 {
			n = len(block) / 2
		}
		for j := 0; j < n; j++ {
			binary.LittleEndian.PutUint16(block[j*2:], uint16(pcm[i+j]))
		}
		if _, e = f.Write(block[:n*2]); e != nil {
			return e
		}
		i += n
	}
	return nil
}

func (a *App) recognizeLoop(ctx context.Context, c Settings) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	const seconds = 4
	chunks := make(chan []int16, 1)
	recycle := make(chan []int16, 3)
	for i := 0; i < 3; i++ {
		recycle <- make([]int16, 0, seconds*16000)
	}
	done := make(chan error, 1)
	go func() { done <- capture(ctx, c.Device, seconds, chunks, recycle) }()
	a.micStatusSet("Микрофон активен · 4 с")
	previous := ""
	for {
		select {
		case <-ctx.Done():
			<-done
			return ctx.Err()
		case e := <-done:
			return e
		case pcm := <-chunks:
			var sum float64
			for i := 0; i < len(pcm); i += 8 {
				v := float64(pcm[i])
				sum += v * v
			}
			if len(pcm) > 0 && math.Sqrt(sum/float64((len(pcm)+7)/8)) >= float64(c.Gate) {
				text, e := a.transcribe(ctx, c, pcm)
				if e != nil && ctx.Err() == nil {
					cancel()
					<-done
					return e
				}
				if text != "" && ctx.Err() == nil {
					a.mu.Lock()
					a.speech = text
					a.mu.Unlock()
					a.state.match(previous+" "+text, false)
					previous = clip(text, 500)
				}
			} else {
				previous = ""
			}
			recycle <- pcm[:0]
		}
	}
}
func (a *App) transcribe(parent context.Context, c Settings, pcm []int16) (string, error) {
	dir, e := os.MkdirTemp("", "chatlovec-speech-")
	if e != nil {
		return "", e
	}
	defer os.RemoveAll(dir)
	input, out := filepath.Join(dir, "input.wav"), filepath.Join(dir, "result")
	if e = wav(input, pcm); e != nil {
		return "", e
	}
	ctx, cancel := context.WithTimeout(parent, 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, a.path(c.Whisper), "-m", a.path(c.Model), "-f", input, "-l", "ru", "-t", "2", "-ng", "-nt", "-otxt", "-of", out, "-np")
	cmd.Dir = a.root
	configureCommand(cmd)
	b, e := cmd.CombinedOutput()
	if e != nil {
		return "", fmt.Errorf("Whisper: %v / %s", e, clip(string(b), 250))
	}
	b, e = os.ReadFile(out + ".txt")
	return strings.TrimSpace(string(b)), e
}
