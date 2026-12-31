import array
import json
import math
import queue
import threading
import time
from setup_model import TARGET as MODEL, model_ready


class Speech(threading.Thread):
    def __init__(self,device,state,status,gate=120):
        super().__init__(daemon=True)
        self.device=device
        self.state=state
        self.status=status
        self.gate=gate
        self.stop_event=threading.Event()
        self.audio=queue.Queue(maxsize=12)
        self.dropped=0
    def stop(self): self.stop_event.set()
    def callback(self,indata,frames,timing,status):
        if self.stop_event.is_set(): return
        try: self.audio.put_nowait(bytes(indata))
        except queue.Full:
            self.dropped+=1
            try: self.audio.get_nowait()
            except queue.Empty: pass
            try: self.audio.put_nowait(bytes(indata))
            except queue.Full: pass
    def run(self):
        try:
            import sounddevice as sd
            from vosk import Model,KaldiRecognizer,SetLogLevel
            SetLogLevel(-1)
            if not model_ready(MODEL): raise RuntimeError('Не найдена модель. Снова включите распознавание.')
            self.status('mic','Загрузка русской модели…')
            model=Model(str(MODEL))
            if self.stop_event.is_set(): return
            try:
                sd.check_input_settings(device=self.device,channels=1,dtype='int16',samplerate=16000)
                rate=16000
            except Exception:
                rate=int(sd.query_devices(self.device,'input')['default_samplerate'])
            if self.stop_event.is_set(): return
            rec=KaldiRecognizer(model,rate)
            rec.SetWords(False)
            voiced_until=0
            active=False
            last_partial=''
            last_check=0
            pre=__import__('collections').deque(maxlen=2)
            if self.stop_event.is_set(): return
            with sd.RawInputStream(device=self.device,samplerate=rate,blocksize=int(rate*.10),dtype='int16',channels=1,callback=self.callback,latency='high'):
                self.status('mic',f'Микрофон активен · {rate//1000} кГц · экономный режим')
                while not self.stop_event.is_set():
                    try: data=self.audio.get(timeout=.25)
                    except queue.Empty: continue
                    now=time.monotonic()
                    samples=array.array('h',data)[::8]
                    rms=math.sqrt(sum(x*x for x in samples)/max(1,len(samples)))
                    if rms>=self.gate: voiced_until=now+.9
                    if not active and now>voiced_until:
                        pre.append(data)
                        continue
                    if not active:
                        active=True
                        for old in pre: rec.AcceptWaveform(old)
                        pre.clear()
                    if rec.AcceptWaveform(data):
                        result=json.loads(rec.Result()).get('text','')
                        if result: self.emit(result,False)
                        last_partial=''
                    elif now-last_check>=.45:
                        last_check=now
                        result=json.loads(rec.PartialResult()).get('partial','')
                        if result and result!=last_partial:
                            last_partial=result
                            self.emit(result,True)
                    if now>voiced_until:
                        result=json.loads(rec.FinalResult()).get('text','')
                        if result: self.emit(result,False)
                        rec.Reset()
                        active=False
                        last_partial=''
        except Exception as e:
            self.status('mic','Ошибка микрофона: '+str(e))
            return
        finally:
            # PortAudio callback has ended. Discard buffered PCM immediately.
            while True:
                try: self.audio.get_nowait()
                except queue.Empty: break
        self.status('mic','Микрофон остановлен')
    def emit(self,result,partial):
        self.status('speech',result)
        match=self.state.match(result,partial)
        if match:
            self.status('match',f'{match[0].user}: {match[0].text} ({match[1]:.0%})')
