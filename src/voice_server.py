# -*- coding: utf-8 -*-
"""VoiceServer — 2080ti 음성 서버(단일 실행파일).

구성
  * TTS(8791) + STT(8792) 를 **한 프로세스 안에서** 띄운다
    (onefile exe 는 자식 실행마다 압축을 다시 풀기 때문에 자식 spawn 을 쓰지 않는다)
  * 모델은 exe 옆 `models\\` 폴더에 분리(3.9GB) — exe 안에 넣지 않는다
  * 트레이 아이콘 우클릭:
        TTS 로그 창 / STT 로그 창 / 로그 폴더 / TTS health / 종료
    로그 창은 실시간(0.4초)으로 갱신되는 별도 창이다.

사용
    VoiceServer.exe            TTS + STT + 트레이
    VoiceServer.exe --tts      TTS만(디버그)
    VoiceServer.exe --stt      STT만(디버그)
    VoiceServer.exe --no-tray  트레이 없이
"""
import io
import json
import os
import sys
import time
import queue
import threading
import subprocess


def _app_home():
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for cand in (base, os.path.dirname(base), os.path.dirname(os.path.dirname(base))):
        if os.path.isdir(os.path.join(cand, "models")):
            return cand
    return base


HOME = _app_home()
LOG_DIR = os.path.join(HOME, "logs")
TTS_PORT = int(os.environ.get("TTS_PORT", "8791"))
STT_PORT = int(os.environ.get("STT_PORT", "8792"))

TTS_LOG = os.path.join(LOG_DIR, "tts_live.log")
STT_LOG = os.path.join(LOG_DIR, "stt_live.log")
CFG_PATH = os.path.join(HOME, "voice_server.json")

_state = {"tts": "starting", "stt": "starting", "gpu": "?"}


# ---------------------------------------------------------------- 설정(GPU 기억)
def _cfg():
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {}


def _save_cfg(d):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _list_gpus():
    """[(index, '이름 · VRAM')] — nvidia-smi 조회, 실패하면 0/1 기본값."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10,
            creationflags=(0x08000000 if os.name == "nt" else 0),
        ).stdout
        gpus = []
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2 and parts[0].isdigit():
                label = parts[1]
                if len(parts) >= 3:
                    label += " · " + parts[2]
                gpus.append((int(parts[0]), label))
        if gpus:
            return gpus
    except Exception:
        pass
    return [(0, "GPU 0"), (1, "GPU 1")]


def _gpu_arg():
    """--gpu N 우선, 없으면 설정 파일, 기본 1."""
    args = [a.lower() for a in sys.argv[1:]]
    for i, a in enumerate(args):
        if a == "--gpu" and i + 1 < len(args) and args[i + 1].isdigit():
            return int(args[i + 1])
    try:
        return int(_cfg().get("gpu", 1))
    except Exception:
        return 1


def _hard_exit(code=0):
    """죽은 CUDA 컨텍스트에서는 os._exit() 조차 끝나지 않는다(2026-12-12 실측).

    os._exit → ExitProcess 는 DLL detach 를 수행하는데, 깨진 nvcuda/cudart 의 DllMain 이
    거기서 멈춰 프로세스가 살아남는다 → 뮤텍스를 계속 쥐어 재시작 자식이
    'already running - exit' 로 죽고 자동복구가 실패한다.
    TerminateProcess 는 그 정리를 건너뛰고 즉시 끝낸다.
    """
    try:
        if os.name == "nt":
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.TerminateProcess(k32.GetCurrentProcess(), int(code))
    except Exception:
        pass
    try:
        os._exit(code)
    except Exception:
        pass


def _restart(new_gpu):
    """GPU 설정을 저장하고 자기 자신을 새로 띄운 뒤 종료."""
    cfg = _cfg()
    cfg["gpu"] = int(new_gpu)
    _save_cfg(cfg)
    try:
        if getattr(sys, "frozen", False):
            cmd = [sys.executable]
        else:
            cmd = [sys.executable, os.path.abspath(__file__)]
        flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED | NEW_PROCESS_GROUP
        _env = os.environ.copy(); _env["VOICE_RESTART"] = "1"; subprocess.Popen(cmd, cwd=HOME, creationflags=flags, close_fds=True, env=_env)
    except Exception as e:
        print("[tray] restart failed: %s: %s" % (type(e).__name__, e), flush=True)
    _hard_exit(0)


_FATAL_TIMES = []


def _fatal_restart():
    """CUDA 컨텍스트가 죽으면 재시작만이 답 — 자기 자신을 다시 띄우고 종료.

    10분 안에 3회를 넘으면 반복 사고로 보고 자동 재시작을 멈춘다(부팅 루프 방지).
    새 프로세스가 뜨면 죽은 컨텍스트가 물고 있던 VRAM 도 함께 풀린다.
    """
    now = time.time()
    _FATAL_TIMES[:] = [t for t in _FATAL_TIMES if now - t < 600]
    _FATAL_TIMES.append(now)
    if len(_FATAL_TIMES) > 3:
        print("[srv] CUDA 치명 오류 3회 초과 — 자동 재시작 중단(수동 점검 필요)", flush=True)
        _hard_exit(9)
    print("[srv] CUDA 치명 오류 — 프로세스 재시작", flush=True)
    _restart(_gpu_arg())


def _dbg(msg):
    try:
        print(msg, flush=True)
    except Exception:
        pass
_ui_q = queue.Queue()


# ---------------------------------------------------------------- 로그(모듈별 파일 직결)
def _mk_print(path):
    """모듈 네임스페이스의 print를 교체해 자기 로그 파일에만 쓰게 한다."""
    try:
        f = open(path, "a", encoding="utf-8", buffering=1)
    except Exception:
        f = None

    def _p(*args, **kw):
        msg = " ".join(str(a) for a in args)
        if f:
            try:
                f.write(msg + "\n")
            except Exception:
                pass
        try:
            o = sys.__stdout__
            if o:
                o.write(msg + "\n")
        except Exception:
            pass

    return _p


def _truncate(paths):
    """기동 때 로그를 '비우지' 않고 회전한다(이름만 바꾸고 새 파일 시작).

    ★ 예전에는 open("w") 로 0바이트 절단했는데, CUDA 치명 오류로 자기 재시작하면
      직전 [tts] FATAL 원문이 사라져 원인을 영영 못 찾았다(2026-12-12 실측).
      이제는 tts_live.<YYYYmmdd_HHMMSS>.log 로 보존한다.
      회전본은 지우지 않는다 — 정리는 사람 몫(운영 규칙: 삭제 금지).
    """
    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    for p_ in paths:
        try:
            if os.path.exists(p_) and os.path.getsize(p_) > 0:
                base, ext = os.path.splitext(p_)
                os.replace(p_, "%s.%s%s" % (base, stamp, ext))
            else:
                open(p_, "a", encoding="utf-8").close()
        except Exception:
            pass


# ---------------------------------------------------------------- 로그 창(UI: 좌 TTS / 우 STT)
def _ui_thread():
    try:
        import tkinter as tk
    except Exception as e:
        _dbg("[ui] tkinter 사용 불가: %s: %s" % (type(e).__name__, e))
        return

    root = tk.Tk()
    root.title("VoiceServer — TTS(좌) | STT(우)")
    try:
        _ico = os.path.join(HOME, "tray_icon.ico")
        if os.path.exists(_ico):
            root.iconbitmap(default=_ico)
    except Exception:
        pass
    root.geometry("1180x540")
    root.configure(bg="#15161a")
    root.withdraw()

    panes = {}
    pw = tk.PanedWindow(root, orient="horizontal", sashwidth=5, bg="#2a2c33", bd=0)
    pw.pack(fill="both", expand=True)

    for kind, title in (("tts", "TTS  :8791"), ("stt", "STT  :8792")):
        side = tk.Frame(pw, bg="#15161a")
        tk.Label(side, text=title, bg="#1d1f26", fg="#8fb8ff", anchor="w",
                 font=("Malgun Gothic", 9, "bold"), padx=6, pady=3).pack(fill="x")
        body = tk.Frame(side, bg="#15161a")
        body.pack(fill="both", expand=True)
        txt = tk.Text(body, bg="#0f1013", fg="#d8e0e8", insertbackground="#d8e0e8",
                      font=("Malgun Gothic", 9), wrap="char", bd=0)
        sb = tk.Scrollbar(body, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        pw.add(side, minsize=420)
        panes[kind] = {"text": txt, "pos": 0,
                       "path": TTS_LOG if kind == "tts" else STT_LOG}

    def tail(kind):
        w = panes[kind]
        path, pos = w["path"], w["pos"]
        try:
            size = os.path.getsize(path)
        except Exception:
            return
        if size < pos:
            pos = 0
            w["text"].delete("1.0", "end")
        if size > pos:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    f.seek(pos)
                    data = f.read()
                    pos = f.tell()
            except Exception:
                return
            if data:
                t = w["text"]
                t.insert("end", data)
                try:
                    n = int(t.index("end-1c").split(".")[0])
                    if n > 5000:
                        t.delete("1.0", "%d.0" % (n - 5000))
                except Exception:
                    pass
                t.see("end")
        w["pos"] = pos

    def tick():
        for k in ("tts", "stt"):
            tail(k)
        try:
            root.after(400, tick)
        except Exception:
            pass

    def on_close():
        try:
            root.withdraw()
        except Exception:
            pass

    root.protocol("WM_DELETE_WINDOW", on_close)

    def poll():
        try:
            while True:
                cmd = _ui_q.get_nowait()
                if cmd == "show":
                    try:
                        root.deiconify()
                        root.lift()
                        root.focus_force()
                    except Exception:
                        pass
                elif cmd == "quit":
                    try:
                        root.quit()
                    except Exception:
                        pass
                    return
        except queue.Empty:
            pass
        try:
            root.after(150, poll)
        except Exception:
            pass

    tick()
    poll()
    try:
        root.mainloop()
    except Exception:
        pass


# ---------------------------------------------------------------- tray
def _icon_image():
    from PIL import Image
    for name in ("tray_icon.ico", "TTS-STT.ico"):
        p = os.path.join(HOME, name)
        if os.path.exists(p):
            try:
                return Image.open(p)
            except Exception:
                pass
    from PIL import ImageDraw
    img = Image.new("RGBA", (64, 64), (24, 24, 28, 255))
    d = ImageDraw.Draw(img)
    d.ellipse((10, 14, 30, 50), fill=(120, 200, 255, 255))
    d.ellipse((34, 14, 54, 50), fill=(255, 140, 190, 255))
    return img


def _open_path(path):
    try:
        os.startfile(path)  # noqa: S606
    except Exception:
        subprocess.Popen(["explorer", path])


def _start_tray():
    try:
        import pystray
        from pystray import Menu, MenuItem
    except Exception as e:
        print("[tray] 사용 불가: %s: %s" % (type(e).__name__, e), flush=True)
        return

    gpus = _list_gpus()
    cur = _gpu_arg()

    def _title(_):
        return "TTS %s / STT %s  (GPU %s)" % (_state["tts"], _state["stt"], cur)

    def _mk_click(idx):
        def _click(icon, item):      # pystray 는 인자 2개(icon, item)를 요구
            _restart(idx)
        return _click

    def _mk_checked(idx):
        def _checked(item):          # 인자 1개(item)
            return _gpu_arg() == idx
        return _checked

    def _gpu_item(idx, label):
        return MenuItem(
            "GPU %d — %s" % (idx, label),
            _mk_click(idx),
            checked=_mk_checked(idx),
            radio=True,
        )

    gpu_menu = Menu(*[_gpu_item(i, lab) for i, lab in gpus])

    menu = Menu(
        MenuItem(_title, None, enabled=False),
        Menu.SEPARATOR,
        MenuItem("로그 창 열기 (TTS|STT)", lambda i, it: _ui_q.put("show"), default=True),
        MenuItem("GPU 선택", gpu_menu),
        Menu.SEPARATOR,
        MenuItem("로그 폴더 열기", lambda i, it: _open_path(LOG_DIR)),
        MenuItem("설정 파일 열기", lambda i, it: _open_path(CFG_PATH)),
        MenuItem("TTS health 열기", lambda i, it: __import__("webbrowser").open(
            "http://127.0.0.1:%d/health" % TTS_PORT)),
        Menu.SEPARATOR,
        MenuItem("종료", lambda i, it: _hard_exit(0)),
    )
    icon = pystray.Icon("VoiceServer", _icon_image(), "VoiceServer — GPU %d" % cur, menu)
    threading.Thread(target=icon.run, name="tray", daemon=True).start()
    print("[tray] started (gpu=%d choices=%s)" % (cur, [g[0] for g in gpus]), flush=True)


# ---------------------------------------------------------------- servers
def _run_tts():
    _state["tts"] = "loading"
    import tts_http_server as m
    m.print = _mk_print(TTS_LOG)
    m.set_fatal_hook(_fatal_restart)     # CUDA 사망 → 프로세스 자기 재시작
    _state["tts"] = "listening %d" % TTS_PORT
    m.main()


def _run_stt():
    _state["stt"] = "loading"
    import stt_http_server as m
    m.print = _mk_print(STT_LOG)
    _state["stt"] = "listening %d" % STT_PORT
    m.main()


def _install_streams():
    """windowed exe 는 sys.stdout/stderr 가 None 이라 라이브러리 print 한 줄에 죽는다."""
    class _Sink(io.TextIOBase):
        def __init__(self, path):
            self.f = None
            try:
                self.f = open(path, "a", encoding="utf-8", buffering=1)
            except Exception:
                pass

        def write(self, s):
            if self.f:
                try:
                    self.f.write(s)
                except Exception:
                    pass
            return len(s)

        def flush(self):
            if self.f:
                try:
                    self.f.flush()
                except Exception:
                    pass

        def isatty(self):
            return False

    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, "server.log")
    if sys.stdout is None:
        sys.stdout = _Sink(path)
    if sys.stderr is None:
        sys.stderr = _Sink(path)


_SINGLETON_HANDLE = None


def _single_instance() -> bool:
    # 트레이의 GPU 변경 재시작(_restart)이 띄우는 자식과
    # --tts/--stt 단일 모드는 중복이 아니므로 통과시킨다.

    if any(a.lower() in ("--tts", "--stt") for a in sys.argv[1:]):
        return True
    """중복 실행 방지 — 이미 실행 중이면 False.

    RDP/원격 로그온으로 세션이 여러 개면 시작프로그램이 세션마다 실행돼
    두 인스턴스가 같은 포트(8791/8792)를 동시에 잡는 사고가 난다(실측).
    그때 요청이 두 프로세스로 갈라져 200/500 이 섞여 나온다.
    """
    global _SINGLETON_HANDLE
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return True
    k32 = ctypes.windll.kernel32
    ERROR_ALREADY_EXISTS = 183
    for _ in range(60):            # 종료 중인 이전 인스턴스 배려(최대 10초)
        h = None
        for name in (r"Global\MichelVoiceServer_8791", r"Local\MichelVoiceServer_8791"):
            try:
                h = k32.CreateMutexW(None, wintypes.BOOL(False), name)
            except Exception:
                h = None
            if h:
                break
        if not h:                  # 권한 등으로 판단 불가 → 통과
            return True
        if k32.GetLastError() == ERROR_ALREADY_EXISTS:
            k32.CloseHandle(h)
            time.sleep(0.5)        # 이전 인스턴스 종료 대기 후 재시도
            continue
        _SINGLETON_HANDLE = h      # 핸들 유지(프로세스 종료까지)
        return True
    return False

def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    _install_streams()

    # ── 단일 인스턴스 가드 ─────────────────────────────────────
    if not _single_instance():
        print("[srv] already running - exit", flush=True)
        # 중복 실행은 조용히 종료한다(세션마다 뜨는 대화상자 방지).

        return

    # GPU 는 torch import 전에 확정한다 (설정 파일 → 기본 1)
    gpu = _gpu_arg()
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    _state["gpu"] = str(gpu)

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    _truncate([TTS_LOG, STT_LOG])

    args = [a.lower() for a in sys.argv[1:]]
    print("[srv] home=%s gpu=%s cfg=%s" % (HOME, gpu, CFG_PATH), flush=True)

    if "--tts" in args:
        _run_tts()
        return
    if "--stt" in args:
        _run_stt()
        return

    threading.Thread(target=_ui_thread, name="ui", daemon=True).start()
    if "--no-tray" not in args:
        _start_tray()

    t = threading.Thread(target=_run_stt, name="stt", daemon=True)
    t.start()
    time.sleep(2.0)
    _run_tts()


if __name__ == "__main__":
    main()
