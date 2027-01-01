package main

import (
	"context"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
)

type Device struct {
	ID   int    `json:"id"`
	Name string `json:"name"`
}
type App struct {
 goUpdater GoUpdater
	mu                                         sync.Mutex
	state                                      *State
	root, token, chatStatus, micStatus, speech string
	chatCancel, micCancel                      context.CancelFunc
	chatDone, micDone                          chan struct{}
	devs                                       []Device
 modelStatus ModelStatus
 modelCancel context.CancelFunc
 modelDone chan struct{}
}

func newApp(root string) *App {
	c := defaults()
	// Preserve old numeric settings; old string-valued device names require reselection.
	loadJSON(root, "settings.json", &c)
	loadJSON(root, "settings-go.json", &c)
	c = validated(c)
	return &App{state: newState(c), root: root, token: newID(), chatStatus: "Чат отключён", micStatus: "Микрофон отключён", devs: devices()}
}
func validated(c Settings) Settings {
	c.Channel = strings.ToLower(strings.TrimSpace(c.Channel))
	if c.Theme != "neon" && c.Theme != "clean" && c.Theme != "stream" {
		c.Theme = "neon"
	}
	switch c.Position {
	case "bottom-left", "bottom-right", "top-left", "top-right":
	default:
		c.Position = "bottom-left"
	}
	if c.UI != "light" {
		c.UI = "dark"
	}
	c.Duration = clamp(c.Duration, 3, 30)
	c.Threshold = clamp(c.Threshold, 50, 99)
	c.Age = clamp(c.Age, 15, 300)
	c.Size = clamp(c.Size, 50, 150)
	c.Cooldown = clamp(c.Cooldown, 0, 30)
	c.Gate = clamp(c.Gate, 0, 5000)
	if c.Whisper == "" {
		c.Whisper = defaults().Whisper
	}
	if c.Model == "" {
		c.Model = defaults().Model
	}
	return c
}
func (a *App) demo() {
	a.state.show(Message{User: "Тест", Text: "Когда уже апнешь титана?", Color: "#a78bfa", ID: newID()})
}
func (a *App) stop() {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.chatCancel != nil {
		a.chatCancel()
	}
	if a.micCancel != nil {
		a.micCancel()
	}
 if a.modelCancel!=nil{a.modelCancel()}
}
func (a *App) wait() {
	a.mu.Lock()
	ch, mi, model := a.chatDone, a.micDone, a.modelDone
	a.mu.Unlock()
	end := time.After(8 * time.Second)
	for _, d := range []chan struct{}{ch, mi, model} {
		if d != nil {
			select {
			case <-d:
			case <-end:
				return
			}
		}
	}
}
func (a *App) chatStatusSet(s string) { a.mu.Lock(); a.chatStatus = s; a.mu.Unlock() }
func (a *App) micStatusSet(s string)  { a.mu.Lock(); a.micStatus = s; a.mu.Unlock() }
func (a *App) connect(c Settings, login, token string) error {
	if !channelRE.MatchString(c.Channel) || login != "" && !channelRE.MatchString(login) || strings.ContainsAny(token, "\r\n \t") || login != "" && token == "" || login == "" && token != "" {
		return fmt.Errorf("Проверьте канал, логин и токен; для анонимного входа оставьте оба поля пустыми")
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.chatDone != nil || a.goUpdater.installing() {
		return errBusy
	}
	ctx, cancel := context.WithCancel(context.Background())
	a.chatCancel = cancel
	done := make(chan struct{})
	a.chatDone = done
	a.state.remove("", "")
	go func() {
		defer func() {
			a.mu.Lock()
			a.chatDone = nil
			a.chatCancel = nil
			a.chatStatus = "Чат отключён"
			close(done)
			a.mu.Unlock()
		}()
		twitch(ctx, c.Channel, login, token, a.state, a.chatStatusSet)
	}()
	return nil
}
func (a *App) startMic(c Settings) error {
 a.mu.Lock()
 defer a.mu.Unlock()
 if a.micDone!=nil||a.modelDone!=nil||a.goUpdater.installing(){return errBusy}
 if !whisperReady(a.root,c.Whisper,c.Model){
  if c.Whisper!=whisperExe||c.Model!=whisperModel{return fmt.Errorf("Пользовательские пути Whisper недоступны. Укажите правильные пути или переустановите стандартную модель.")}
  return a.beginModelsLocked(c)
 }

	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	a.micCancel = cancel
	a.micDone = done
	go func() {
		defer func() { a.mu.Lock(); a.micDone = nil; a.micCancel = nil; close(done); a.mu.Unlock() }()
		if e := a.recognizeLoop(ctx, c); e != nil && ctx.Err() == nil {
			a.micStatusSet("Микрофон: " + e.Error())
		} else {
			a.micStatusSet("Микрофон отключён")
		}
	}()
	return nil
}
func (a *App) path(p string) string {return componentPath(a.root,p)}

func (a *App) beginModelsLocked(c Settings) error {
 if a.micDone!=nil||a.modelDone!=nil||a.goUpdater.installing(){return errBusy}
 ctx,cancel:=context.WithTimeout(context.Background(),30*time.Minute)
 done:=make(chan struct{})
 a.modelCancel=cancel;a.modelDone=done
 a.modelStatus=ModelStatus{Busy:true,Status:"Подготовка компонентов…"}
 c.Whisper=whisperExe;c.Model=whisperModel
 go func(){
  defer cancel()
  e:=installWhisper(ctx,a.root,func(s string){a.mu.Lock();a.modelStatus.Status=s;a.mu.Unlock()})
  a.mu.Lock();defer a.mu.Unlock()
  if e==nil{e=saveJSON(a.root,"settings-go.json",c);if e==nil{a.state.configure(c)}}
  a.modelStatus=ModelStatus{Status:"Модель установлена. Нажмите «Распознавать речь»."}
  if e!=nil{a.modelStatus.Status="Установка не завершена";a.modelStatus.Error=e.Error()}
  a.modelCancel=nil;a.modelDone=nil;close(done)
 }()
 return nil
}
func (a *App) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/", "/overlay", "/preview":
			b, _ := assets.ReadFile("web/overlay.html")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.Write(b)
		case "/control":
			dashboard(w, a.token)
		default:
			http.NotFound(w, r)
		}
	})
	mux.HandleFunc("/state", func(w http.ResponseWriter, r *http.Request) {
		since, _ := strconv.ParseUint(r.URL.Query().Get("since"), 10, 64)
		wait, _ := strconv.ParseFloat(r.URL.Query().Get("wait"), 64)
		if wait < 0 || wait > 4 {
			wait = 0
		}
		jsonOut(w, a.state.waitPayload(r.Context(), since, time.Duration(wait*float64(time.Second))))
	})
	mux.HandleFunc("/api/state", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Stream-Token") != a.token {
			http.Error(w, "Forbidden", 403)
			return
		}
		a.mu.Lock()
		chat, mic, speech, cr, mr, models := a.chatStatus, a.micStatus, a.speech, a.chatDone != nil, a.micDone != nil, a.modelStatus
		a.mu.Unlock()
		a.state.mu.Lock()
		cfg, rev := a.state.cfg, a.state.revision
		var msgs []Message
		since, _ := strconv.ParseUint(r.URL.Query().Get("since"), 10, 64)
		if since != rev || r.URL.Query().Get("since") == "" {
			msgs = append([]Message{}, a.state.messages...)
		}
		a.state.mu.Unlock()
		jsonOut(w, map[string]any{"config": cfg, "revision": rev, "messages": msgs, "chat": chat, "mic": mic, "speech": speech, "chatRunning": cr, "micRunning": mr, "devices": a.devs,"models":models,"update":a.goUpdater.snapshot(a.root),"updateResult":goUpdateResult(a.root)})
	})
	mux.HandleFunc("/api/action", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.Header.Get("X-Stream-Token") != a.token {
			http.Error(w, "Forbidden", 403)
			return
		}
		var v struct {
			Action, Text, ID, Login, Token, Channel string
			Config                         Settings
		}
		if e := readJSON(w, r, &v); e != nil {
			http.Error(w, "Invalid input", 400)
			return
		}
		var e error
		c := validated(v.Config)
		switch v.Action {
		case "save":
 a.mu.Lock()
 if a.modelDone!=nil{e=errBusy}else{e=saveJSON(a.root,"settings-go.json",c);if e==nil{a.state.configure(c)}}
 a.mu.Unlock()
 case "reinstall-model":
 a.mu.Lock();e=a.beginModelsLocked(c);a.mu.Unlock()
 case "cancel-model":
 a.mu.Lock();if a.modelCancel!=nil{a.modelCancel()};a.mu.Unlock()
		case "connect":
			e = a.connect(c, strings.ToLower(strings.TrimSpace(v.Login)), strings.TrimSpace(v.Token))
		case "disconnect":
			a.mu.Lock()
			if a.chatCancel != nil {
				a.chatCancel()
			}
			a.mu.Unlock()
		case "mic":
			e = a.startMic(c)
		case "mic-stop":
			a.mu.Lock()
			if a.micCancel != nil {
				a.micCancel()
			}
			a.mu.Unlock()
		case "demo":
			a.demo()
		case "hide":
			a.state.hide()
		case "show":
			if !a.state.showID(v.ID) {
				e = fmt.Errorf("Сообщение уже недоступно")
			}
		case "match":
			if a.state.match(v.Text, false) == nil {
				e = fmt.Errorf("Нет уверенного совпадения")
			}
		case "shortcut":
			e = shortcut(a.root, "ЧатЛовец Go")
  case "update","install-update":
 a.mu.Lock()
 install:=v.Action=="install-update"
 if install&&(a.micDone!=nil||a.modelDone!=nil){e=fmt.Errorf("Остановите активную задачу перед обновлением")}else{
  e=a.goUpdater.begin(a.root,"Chatlovec","ChatLovec-Go.exe",v.Channel,install)
 }
 a.mu.Unlock()
 case "cancel-update":a.goUpdater.stop()

		default:
			e = fmt.Errorf("Неизвестная команда")
		}
		if e != nil {
			jsonOut(w, map[string]string{"error": e.Error()})
			return
		}
		jsonOut(w, map[string]bool{"ok": true})
	})
	return mux
}
