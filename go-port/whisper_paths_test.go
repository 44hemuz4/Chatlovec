package main

import (
 "os"
 "path/filepath"
 "testing"
)

func TestPortableWhisperPaths(t *testing.T) {
 a := &App{root: t.TempDir()}
 for _, p := range []string{defaults().Whisper, defaults().Model} {
  bundled := filepath.Join(a.root, "assets", filepath.FromSlash(p))
  if err := os.MkdirAll(filepath.Dir(bundled), 0755); err != nil { t.Fatal(err) }
  if err := os.WriteFile(bundled, []byte("fixture"), 0644); err != nil { t.Fatal(err) }
  if got := a.path(p); got != bundled { t.Fatalf("bundled path: %q, want %q", got, bundled) }
  manual := filepath.Join(a.root, filepath.FromSlash(p))
  if err := os.MkdirAll(filepath.Dir(manual), 0755); err != nil { t.Fatal(err) }
  if err := os.WriteFile(manual, []byte("fixture"), 0644); err != nil { t.Fatal(err) }
  if got := a.path(p); got != manual { t.Fatalf("manual path: %q, want %q", got, manual) }
 }
 custom := filepath.Join(a.root, "custom.exe")
 if got := a.path(custom); got != custom { t.Fatalf("custom path: %q", got) }
}
