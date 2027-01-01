//go:build !windows

package main

import (
	"context"
	"errors"
)

func devices() []Device { return []Device{{-1, "Default"}} }
func capture(ctx context.Context, device, seconds int, out chan<- []int16, recycle chan []int16) error {
	return errors.New("Микрофон поддерживается на Windows")
}
