//go:build windows

package main

import (
	"context"
	"fmt"
	"runtime"
	"syscall"
	"time"
	"unsafe"
)

var (
	winmm         = syscall.NewLazyDLL("winmm.dll")
	waveOpen      = winmm.NewProc("waveInOpen")
	wavePrepare   = winmm.NewProc("waveInPrepareHeader")
	waveAdd       = winmm.NewProc("waveInAddBuffer")
	waveStart     = winmm.NewProc("waveInStart")
	waveReset     = winmm.NewProc("waveInReset")
	waveUnprepare = winmm.NewProc("waveInUnprepareHeader")
	waveClose     = winmm.NewProc("waveInClose")
	waveNum       = winmm.NewProc("waveInGetNumDevs")
	waveCaps      = winmm.NewProc("waveInGetDevCapsW")
)

type waveFormat struct {
	Tag, Channels      uint16
	Rate, Avg          uint32
	Align, Bits, Extra uint16
}
type waveHeader struct {
	Data             uintptr
	Length, Recorded uint32
	User             uintptr
	Flags, Loops     uint32
	Next, Reserved   uintptr
}
type caps struct {
	Mid, Pid           uint16
	Version            uint32
	Name               [32]uint16
	Formats            uint32
	Channels, Reserved uint16
}

func devices() []Device {
	list := []Device{{-1, "Микрофон Windows по умолчанию"}}
	n, _, _ := waveNum.Call()
	for i := uintptr(0); i < n; i++ {
		var c caps
		r, _, _ := waveCaps.Call(i, uintptr(unsafe.Pointer(&c)), unsafe.Sizeof(c))
		if r == 0 {
			list = append(list, Device{int(i), syscall.UTF16ToString(c.Name[:])})
		}
	}
	return list
}
func capture(ctx context.Context, device, seconds int, out chan<- []int16, recycle chan []int16) error {
	var h uintptr
	f := waveFormat{1, 1, 16000, 32000, 2, 16, 0}
	dev := uintptr(uint32(device))
	r, _, _ := waveOpen.Call(uintptr(unsafe.Pointer(&h)), dev, uintptr(unsafe.Pointer(&f)), 0, 0, 0)
	if r != 0 {
		return fmt.Errorf("Не удалось открыть микрофон (WinMM %d). Проверьте разрешение на микрофон и выбранное устройство", r)
	}
	defer waveClose.Call(h)
	const count = 4
	const length = 3200
	headers := make([]waveHeader, count)
	buffers := make([][]int16, count)
	var pin runtime.Pinner
	defer pin.Unpin()
	prepared := 0
	defer func() {
		waveReset.Call(h)
		for i := 0; i < prepared; i++ {
			waveUnprepare.Call(h, uintptr(unsafe.Pointer(&headers[i])), unsafe.Sizeof(headers[i]))
		}
	}()
	for i := 0; i < count; i++ {
		buffers[i] = make([]int16, length)
		pin.Pin(&buffers[i][0])
		pin.Pin(&headers[i])
		headers[i].Data = uintptr(unsafe.Pointer(&buffers[i][0]))
		headers[i].Length = length * 2
		p := uintptr(unsafe.Pointer(&headers[i]))
		r, _, _ = wavePrepare.Call(h, p, unsafe.Sizeof(headers[i]))
		if r != 0 {
			return fmt.Errorf("Подготовка микрофона: %d", r)
		}
		prepared++
		r, _, _ = waveAdd.Call(h, p, unsafe.Sizeof(headers[i]))
		if r != 0 {
			return fmt.Errorf("Буфер микрофона: %d", r)
		}
	}
	r, _, _ = waveStart.Call(h)
	if r != 0 {
		return fmt.Errorf("Запуск микрофона: %d", r)
	}
	tick := time.NewTicker(60 * time.Millisecond)
	defer tick.Stop()
	target := seconds * 16000
	pcm := <-recycle
	idx := 0
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-tick.C:
		}
		for j := 0; j < count; j++ {
			i := idx
			if headers[i].Flags&1 == 0 {
				break
			}
			n := int(headers[i].Recorded / 2)
			if n > length {
				n = length
			}
			for _, sample := range buffers[i][:n] {
				pcm = append(pcm, sample)
				if len(pcm) == target {
					// Keep one pending segment, drop new blocks if inference is behind.
					select {
					case spare := <-recycle:
						select {
						case out <- pcm:
							pcm = spare[:0]
						default:
							recycle <- spare
							pcm = pcm[:0]
						}
					default:
						pcm = pcm[:0]
					}
				}
			}
			headers[i].Recorded = 0
			r, _, _ = waveAdd.Call(h, uintptr(unsafe.Pointer(&headers[i])), unsafe.Sizeof(headers[i]))
			if r != 0 {
				return fmt.Errorf("Повтор буфера микрофона: %d", r)
			}
			idx = (idx + 1) % count
		}
	}
}
