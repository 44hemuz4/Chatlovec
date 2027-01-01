package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestMatchAndModeration(t *testing.T) {
	s := newState(defaults())
	s.add(Message{User: "nightbot", Text: "Когда уже апнешь титана"})
	s.add(Message{User: "u", ID: "one", Text: "Когда уже апнешь титана"})
	if len(s.messages) != 1 {
		t.Fatal("bot filter")
	}
	if m := s.match("Брат, когда уже апнешь титана, спрашивает человек", false); m == nil || m.ID != "one" {
		t.Fatal("exact match missing")
	}
	if s.match("Когда уже апнешь титана", false) != nil {
		t.Fatal("duplicate shown")
	}
	s.remove("one", "")
	if s.waitPayload(context.Background(), 0, 0).Message != nil {
		t.Fatal("deleted message visible")
	}
}
func TestAmbiguous(t *testing.T) {
	s := newState(defaults())
	for _, u := range []string{"a", "b"} {
		s.add(Message{User: u, Text: "Когда уже апнешь титана"})
	}
	if s.match("Когда уже апнешь титана", false) != nil {
		t.Fatal("ambiguity")
	}
	if score("да", "да") != 0 {
		t.Fatal("too short")
	}
}
func TestBounded(t *testing.T) {
	s := newState(defaults())
	for i := 0; i < 200; i++ {
		s.add(Message{User: "u", Text: "message"})
	}
	if len(s.messages) != 150 {
		t.Fatal("capacity")
	}
	for i := 0; i < 400; i++ {
		s.show(Message{ID: newID()})
	}
	if len(s.shown) != 300 {
		t.Fatal("shown capacity")
	}
}
func TestWait(t *testing.T) {
	s := newState(defaults())
	before := s.waitPayload(context.Background(), 0, 0)
	got := make(chan Payload, 1)
	go func() { got <- s.waitPayload(context.Background(), before.Version, time.Second) }()
	s.show(Message{ID: "test"})
	select {
	case p := <-got:
		if p.Message == nil {
			t.Fatal("not shown")
		}
	case <-time.After(time.Second):
		t.Fatal("not notified")
	}
	s.mu.Lock()
	s.until = time.Now().Add(20 * time.Millisecond)
	v := s.version
	s.mu.Unlock()
	p := s.waitPayload(context.Background(), v, time.Second)
	if p.Message != nil {
		t.Fatal("not expired")
	}
}
func TestIRC(t *testing.T) {
	tags, p, parts, msg := parseIRC("@display-name=Test\\sName;color=#123456;id=abc :test!t@h PRIVMSG #chan :привет : текст")
	if tags["display-name"] != "Test Name" || p != "test!t@h" || parts[0] != "PRIVMSG" || msg != "привет : текст" {
		t.Fatal(tags, p, parts, msg)
	}
}
func TestHTTP(t *testing.T) {
	a := newApp(t.TempDir())
	h := secure(a.handler())
	r := httptest.NewRequest(http.MethodPost, baseURL+"/api/action", strings.NewReader(`{"action":"demo"}`))
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != 403 {
		t.Fatal("unauthenticated action")
	}
	r = httptest.NewRequest(http.MethodGet, baseURL+"/overlay", nil)
	w = httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != 200 || !strings.Contains(w.Body.String(), "replaceChildren") {
		t.Fatal("overlay not served")
	}
}
func BenchmarkIdlePayload(b *testing.B) {
	s := newState(defaults())
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		s.waitPayload(context.Background(), 0, 0)
	}
}
