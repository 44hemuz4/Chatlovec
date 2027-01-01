package main
import("testing";"path/filepath")
func TestCustomWhisperPath(t *testing.T){a:=&App{root:t.TempDir()};custom:=filepath.Join(a.root,"custom.exe");if got:=a.path(custom);got!=custom{t.Fatalf("custom path: %q",got)}}
