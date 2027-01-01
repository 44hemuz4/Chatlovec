package main

import (
	"bufio"
	"context"
	"crypto/tls"
	"fmt"
	"math"
	"net"
	"regexp"
	"strings"
	"sync"
	"time"
	"unicode"
)

type Message struct {
	User       string `json:"user"`
	Text       string `json:"text"`
	Color      string `json:"color"`
	Badges     string `json:"badges"`
	ID         string `json:"id"`
	Emotes     string `json:"emotes"`
	at         time.Time
	normalized string
}
type Settings struct {
	Channel     string `json:"channel"`
	Device      int    `json:"device"`
	Duration    int    `json:"duration"`
	Threshold   int    `json:"threshold"`
	Age         int    `json:"age"`
	Theme       string `json:"theme"`
	Size        int    `json:"size"`
	Position    string `json:"position"`
	Cooldown    int    `json:"cooldown"`
	Emotes      bool   `json:"emotes"`
	Gate        int    `json:"gate"`
	UI          string `json:"ui_theme"`
	Whisper     string `json:"whisper"`
	Model       string `json:"model"`
	Hotkey      bool   `json:"hotkey"`
	LowPriority bool   `json:"low_priority"`
}

func defaults() Settings {
	return Settings{Device: -1, Hotkey: true, LowPriority: true, Duration: 7, Threshold: 82, Age: 90, Theme: "neon", Size: 100, Position: "bottom-left", Cooldown: 4, Emotes: true, Gate: 120, UI: "dark", Whisper: "whisper/whisper-cli.exe", Model: "whisper/ggml-base-q5_1.bin"}
}
func normalize(s string) string {
	return strings.Join(strings.FieldsFunc(strings.ReplaceAll(strings.ToLower(s), "ё", "е"), func(r rune) bool { return !unicode.IsLetter(r) && !unicode.IsDigit(r) }), " ")
}
func ratio(a, b string) float64 {
	x, y := []rune(a), []rune(b)
	if len(x)+len(y) == 0 {
		return 1
	}
	if len(y) > len(x) {
		x, y = y, x
	}
	row := make([]int, len(y)+1)
	for j := range row {
		row[j] = j
	}
	for i, r := range x {
		prev := row[0]
		row[0] = i + 1
		for j, t := range y {
			old := row[j+1]
			v := prev
			if r != t {
				v++
			}
			if row[j]+1 < v {
				v = row[j] + 1
			}
			if old+1 < v {
				v = old + 1
			}
			row[j+1] = v
			prev = old
		}
	}
	return 1 - float64(row[len(y)])/float64(max(len(x), len(y)))
}
func score(a, b string) float64 {
	aw, bw := strings.Fields(a), strings.Fields(b)
	if len(aw) > 45 {
		aw = aw[len(aw)-45:]
	}
	if len(aw) < 2 || len(bw) < 2 || len(bw) > 35 || len([]rune(b)) < 10 || (len(bw) == 2 && len([]rune(b)) < 14) {
		return 0
	}
	if strings.Contains(" "+strings.Join(aw, " ")+" ", " "+b+" ") {
		return 1
	}
	bs := map[string]bool{}
	for _, w := range bw {
		bs[w] = true
	}
	overlap := func(words []string) float64 {
		seen := map[string]bool{}
		for _, w := range words {
			if bs[w] {
				seen[w] = true
			}
		}
		return float64(len(seen)) / float64(len(bs))
	}
	if overlap(aw) < .34 {
		return 0
	}
	best := 0.0
	for n := max(2, len(bw)-1); n <= min(len(aw), len(bw)+2); n++ {
		for i := 0; i+n <= len(aw); i++ {
			w := aw[i : i+n]
			o := overlap(w)
			if o >= .34 {
				best = math.Max(best, .65*ratio(strings.Join(w, " "), b)+.35*o)
			}
		}
	}
	return best
}

type Payload struct {
	Version  uint64         `json:"version"`
	Message  *Message       `json:"message"`
	Settings map[string]any `json:"settings"`
}
type State struct {
	mu                sync.Mutex
	cfg               Settings
	messages          []Message
	shown             []string
	current           *Message
	until, last       time.Time
	version, revision uint64
	changed           chan struct{}
}

func newState(c Settings) *State {
	return &State{cfg: c, changed: make(chan struct{}), version: 1, messages: make([]Message, 0, 150)}
}
func (s *State) notify() { s.version++; close(s.changed); s.changed = make(chan struct{}) }
func (s *State) configure(c Settings) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cfg != c {
		s.cfg = c
		s.notify()
	}
}

var bots = map[string]bool{"nightbot": true, "streamelements": true, "streamlabs": true, "moobot": true, "fossabot": true, "sery_bot": true, "wizebot": true}
var colorRE = regexp.MustCompile("^#[0-9a-fA-F]{6}$")

func (s *State) add(m Message) {
	m.Text = clip(m.Text, 500)
	m.User = clip(m.User, 50)
	if m.Text == "" || m.User == "" || bots[strings.ToLower(m.User)] || strings.HasPrefix(m.Text, "!") || strings.HasPrefix(m.Text, "/") {
		return
	}
	if !colorRE.MatchString(m.Color) {
		m.Color = "#a78bfa"
	}
	if m.ID == "" {
		m.ID = newID()
	}
	m.at = time.Now()
	m.normalized = normalize(m.Text)
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, v := range s.messages {
		if v.ID == m.ID {
			return
		}
	}
	if len(s.messages) == 150 {
		copy(s.messages, s.messages[1:])
		s.messages = s.messages[:149]
	}
	s.messages = append(s.messages, m)
	s.revision++
}
func (s *State) hideLocked() {
	if s.current != nil {
		s.current = nil
		s.until = time.Time{}
		s.notify()
	}
}
func (s *State) hide() { s.mu.Lock(); defer s.mu.Unlock(); s.hideLocked() }
func (s *State) remove(id, user string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	match := func(m Message) bool {
		return id == "" && user == "" || id != "" && m.ID == id || user != "" && strings.EqualFold(m.User, user)
	}
	n := 0
	for _, m := range s.messages {
		if !match(m) {
			s.messages[n] = m
			n++
		}
	}
	if n != len(s.messages) {
		clear(s.messages[n:])
		s.messages = s.messages[:n]
		s.revision++
	}
	if id == "" && user == "" {
		s.shown = nil
	}
	if s.current != nil && match(*s.current) {
		s.hideLocked()
	}
}
func (s *State) showLocked(m Message) {
	s.current = &m
	s.until = time.Now().Add(time.Duration(s.cfg.Duration) * time.Second)
	s.last = time.Now()
	if len(s.shown) == 300 {
		copy(s.shown, s.shown[1:])
		s.shown = s.shown[:299]
	}
	s.shown = append(s.shown, m.ID)
	s.notify()
}
func (s *State) show(m Message) { s.mu.Lock(); defer s.mu.Unlock(); s.showLocked(m) }
func (s *State) showID(id string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, m := range s.messages {
		if m.ID == id {
			s.showLocked(m)
			return true
		}
	}
	return false
}
func (s *State) match(text string, partial bool) *Message {
	a := normalize(clip(text, 1200))
	s.mu.Lock()
	if time.Since(s.last) < time.Duration(s.cfg.Cooldown)*time.Second {
		s.mu.Unlock()
		return nil
	}
	cfg := s.cfg
	shown := map[string]bool{}
	for _, id := range s.shown {
		shown[id] = true
	}
	candidates := make([]Message, 0, len(s.messages))
	for _, m := range s.messages {
		if !shown[m.ID] && time.Since(m.at) <= time.Duration(cfg.Age)*time.Second {
			candidates = append(candidates, m)
		}
	}
	s.mu.Unlock()
	top, runner := -1.0, -1.0
	var best Message
	for _, m := range candidates {
		v := score(a, m.normalized)
		if v > top {
			runner, top, best = top, v, m
		} else if v > runner {
			runner = v
		}
	}
	threshold := float64(cfg.Threshold) / 100
	if partial {
		threshold = math.Min(.99, threshold+.08)
	}
	if top < threshold || top-runner < .055 {
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if time.Since(s.last) < time.Duration(s.cfg.Cooldown)*time.Second {
		return nil
	}
	for _, id := range s.shown {
		if id == best.ID {
			return nil
		}
	}
	for _, m := range s.messages {
		if m.ID == best.ID {
			s.showLocked(m)
			return &m
		}
	}
	return nil
}
func (s *State) waitPayload(ctx context.Context, since uint64, wait time.Duration) Payload {
	end := time.Now().Add(wait)
	for {
		s.mu.Lock()
		if s.current != nil && time.Now().After(s.until) {
			s.hideLocked()
		}
		c := s.cfg
		p := Payload{s.version, s.current, map[string]any{"duration": c.Duration, "threshold": float64(c.Threshold) / 100, "age": c.Age, "theme": c.Theme, "size": c.Size, "position": c.Position, "cooldown": c.Cooldown, "emotes": c.Emotes}}
		remaining := time.Until(end)
		if p.Version != since || remaining <= 0 || ctx.Err() != nil {
			s.mu.Unlock()
			return p
		}
		if s.current != nil {
			remaining = min(remaining, time.Until(s.until))
		}
		ch := s.changed
		s.mu.Unlock()
		timer := time.NewTimer(remaining)
		select {
		case <-ctx.Done():
		case <-timer.C:
		case <-ch:
		}
		timer.Stop()
	}
}

var unescape = strings.NewReplacer("\\s", " ", "\\:", ";", "\\r", "\r", "\\n", "\n", "\\\\", "\\")

func parseIRC(line string) (map[string]string, string, []string, string) {
	tags := map[string]string{}
	prefix := ""
	if strings.HasPrefix(line, "@") {
		raw, rest, _ := strings.Cut(line[1:], " ")
		line = rest
		for _, v := range strings.Split(raw, ";") {
			k, val, ok := strings.Cut(v, "=")
			if ok {
				tags[k] = unescape.Replace(val)
			}
		}
	}
	if strings.HasPrefix(line, ":") {
		prefix, line, _ = strings.Cut(line[1:], " ")
	}
	head, trail, _ := strings.Cut(line, " :")
	return tags, prefix, strings.Fields(head), trail
}

var channelRE = regexp.MustCompile("^[a-z0-9_]{1,25}$")

func twitch(ctx context.Context, channel, login, token string, state *State, status func(string)) {
	delay := 2 * time.Second
	for ctx.Err() == nil {
		status("Подключение к Twitch…")
		e := twitchSession(ctx, channel, login, token, state, func(s string) { delay = 2 * time.Second; status(s) })
		if ctx.Err() != nil {
			break
		}
		if e != nil {
			status("Чат: " + e.Error() + ". Переподключение…")
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(delay):
		}
		delay = min(30*time.Second, delay*2)
	}
}
func twitchSession(ctx context.Context, channel, login, token string, s *State, status func(string)) error {
	d := tls.Dialer{NetDialer: &net.Dialer{Timeout: 10 * time.Second}, Config: &tls.Config{ServerName: "irc.chat.twitch.tv", MinVersion: tls.VersionTLS12}}
	c, e := d.DialContext(ctx, "tcp", "irc.chat.twitch.tv:6697")
	if e != nil {
		return e
	}
	defer c.Close()
	stop := context.AfterFunc(ctx, func() { c.Close() })
	defer stop()
	send := func(line string) error {
		c.SetWriteDeadline(time.Now().Add(5 * time.Second))
		_, e := fmt.Fprint(c, line+"\r\n")
		return e
	}
	if token != "" {
		if !strings.HasPrefix(token, "oauth:") {
			token = "oauth:" + token
		}
		if e = send("PASS " + token); e != nil {
			return e
		}
	} else if login == "" {
		login = "justinfan" + fmt.Sprint(time.Now().UnixNano()%900000+10000)
	}
	for _, v := range []string{"NICK " + login, "CAP REQ :twitch.tv/tags twitch.tv/commands", "JOIN #" + channel} {
		if e = send(v); e != nil {
			return e
		}
	}
	scanner := bufio.NewScanner(c)
	scanner.Buffer(make([]byte, 8192), 64<<10)
	joined := false
	c.SetReadDeadline(time.Now().Add(25 * time.Second))
	for scanner.Scan() {
		line := scanner.Text()
		if strings.HasPrefix(line, "PING") {
			if e = send("PONG" + line[4:]); e != nil {
				return e
			}
			continue
		}
		tags, prefix, parts, trail := parseIRC(line)
		if len(parts) == 0 {
			continue
		}
		cmd := parts[0]
		if !joined && (cmd == "JOIN" || cmd == "366" || cmd == "ROOMSTATE" || cmd == "PRIVMSG") {
			joined = true
			status("Чат подключён: #" + channel)
		}
		if joined {
			c.SetReadDeadline(time.Now().Add(8 * time.Minute))
		}
		switch cmd {
		case "NOTICE":
			if strings.Contains(strings.ToLower(trail), "authentication") || strings.Contains(strings.ToLower(trail), "login") {
				return fmt.Errorf("Twitch отклонил вход")
			}
		case "RECONNECT":
			return fmt.Errorf("Twitch запросил переподключение")
		case "PRIVMSG":
			u := tags["display-name"]
			if u == "" {
				u, _, _ = strings.Cut(prefix, "!")
			}
			s.add(Message{User: u, Text: trail, Color: tags["color"], Badges: tags["badges"], ID: tags["id"], Emotes: tags["emotes"]})
		case "CLEARMSG":
			if tags["target-msg-id"] != "" {
				s.remove(tags["target-msg-id"], "")
			}
		case "CLEARCHAT":
			s.remove("", trail)
		}
	}
	if e = scanner.Err(); e != nil {
		return e
	}
	return fmt.Errorf("соединение закрыто")
}

func (s *State) showLatest() {
	s.mu.Lock()
	defer s.mu.Unlock()
	if n := len(s.messages); n > 0 {
		s.showLocked(s.messages[n-1])
	}
}
