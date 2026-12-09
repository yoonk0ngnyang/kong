#!/usr/bin/env python3
"""업무 알림이 GUI

달력에서 영업일·공휴일과 업무를 한눈에 보고, 버튼으로 업무를 추가/수정하고,
켜 두면 업무 시각에 알림 창을 띄워 줍니다.
데이터는 명령줄 버전(work_reminder.py)과 같은 ~/.work_reminder/ 를 사용합니다.

    python work_reminder_gui.py            # 실행 (Windows 는 pythonw 로 실행하면 콘솔 창이 안 뜸)
    python work_reminder_gui.py --minimized  # 최소화 상태로 시작 (자동 실행용)
"""
from __future__ import annotations

import calendar
import os
import platform
import socket
import sys
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import font as tkfont
from tkinter import colorchooser, messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
import work_reminder as core  # noqa: E402

WEEKDAYS = core.WEEKDAYS
SHIFT_CHOICES = [("before", "직전 영업일에 알림"), ("after", "다음 영업일에 알림"), ("skip", "알리지 않음")]
TYPE_CHOICES = [("once", "특정 날짜"), ("weekly", "매주"), ("monthly", "매월"), ("daily", "매 영업일")]
# 업무 색상 빠른 선택: (글자색, 배경색)
COLOR_PRESETS = [
    ("#202124", ""), ("#d93025", "#fdeceb"), ("#e8710a", "#fef1e6"), ("#b06000", "#fef7d6"),
    ("#188038", "#e6f4ea"), ("#1a73e8", "#e8f0fe"), ("#9334e6", "#f3e8fd"), ("#ffffff", "#5f6368"),
]
SINGLE_INSTANCE_PORT = 47653
CHECK_INTERVAL_MS = 30_000

C = {  # 색상
    "accent": "#2f6fdf", "accent_bg": "#e6efff", "holiday": "#d93025", "holiday_bg": "#fdeceb",
    "weekend_bg": "#f4f5f7", "cell_bg": "#ffffff", "muted": "#9aa0a6", "line": "#dadce0",
    "today": "#2f6fdf", "done": "#188038", "text": "#202124",
}


# ── 공통 ─────────────────────────────────────────────────────────────────
def load_store() -> dict:
    store = core.load_store()
    store.setdefault("settings", {"toast": True, "window": True, "sound": True})
    return store


def save_store(store: dict) -> None:
    core.save_json(core.TASKS_PATH, store)


def parse_dates(text: str) -> list[date]:
    out = []
    for part in text.replace(" ", "").split(","):
        if part:
            try:
                out.append(core.parse_date(part))
            except Exception as e:
                raise ValueError(str(e)) from None
    return sorted(set(out))


def friendly_error(e: BaseException) -> str:
    return str(e.code if isinstance(e, SystemExit) else e)


def task_colors(task: dict, default_fg: str = "#202124", default_bg: str = "#ffffff") -> tuple[str, str]:
    """업무에 지정된 (글자색, 배경색). 지정 안 했으면 기본값."""
    return task.get("fg") or default_fg, task.get("bg") or default_bg


def short(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


# ── 자동 실행 등록 ──────────────────────────────────────────────────────────
def _autostart_path() -> Path:
    system = platform.system()
    if system == "Windows":
        return (Path(os.environ.get("APPDATA", Path.home())) / "Microsoft" / "Windows" / "Start Menu"
                / "Programs" / "Startup" / "work_reminder_autostart.vbs")
    if system == "Darwin":
        return Path.home() / "Library" / "LaunchAgents" / "com.kong.workreminder.plist"
    return Path.home() / ".config" / "autostart" / "work-reminder.desktop"


def autostart_enabled() -> bool:
    return _autostart_path().exists()


def set_autostart(enable: bool) -> None:
    path = _autostart_path()
    if not enable:
        path.unlink(missing_ok=True)
        return
    frozen = getattr(sys, "frozen", False)  # exe 로 실행 중이면 exe 하나만 실행하면 됨
    exe = sys.executable
    if platform.system() == "Windows" and not frozen:
        pyw = Path(exe).with_name("pythonw.exe")
        exe = str(pyw if pyw.exists() else exe)
    args = [exe] if frozen else [exe, str(Path(__file__).resolve())]
    args.append("--minimized")
    path.parent.mkdir(parents=True, exist_ok=True)
    system = platform.system()
    if system == "Windows":
        cmd = " ".join(f'""{a}""' if " " in a or not a.startswith("--") else a for a in args)
        vbs = f'CreateObject("WScript.Shell").Run "{cmd}", 0, False\r\n'
        path.write_text(vbs, encoding="utf-16")  # BOM 포함 → 한글 경로도 동작
    elif system == "Darwin":
        items = "".join(f"<string>{a}</string>" for a in args)
        path.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.kong.workreminder</string>
  <key>ProgramArguments</key><array>{items}</array>
  <key>RunAtLoad</key><true/>
</dict></plist>
""", encoding="utf-8")
    else:
        path.write_text(f"""[Desktop Entry]
Type=Application
Name=업무 알림이
Exec={" ".join(a if a.startswith("--") else f'"{a}"' for a in args)}
X-GNOME-Autostart-enabled=true
""", encoding="utf-8")


# ── 업무 추가/수정 창 ───────────────────────────────────────────────────────
class TaskDialog(tk.Toplevel):
    def __init__(self, app: "App", task: dict | None = None, default_date: date | None = None):
        super().__init__(app.root)
        self.app, self.task = app, task
        self.title("업무 수정" if task else "업무 추가")
        self.transient(app.root)
        self.resizable(False, False)
        self.configure(padx=18, pady=14)

        t = task or {}
        self.v_title = tk.StringVar(value=t.get("title", ""))
        self.v_type = tk.StringVar(value=t.get("type", "once"))
        once_default = ", ".join(t.get("dates", [])) or (default_date or date.today()).isoformat()
        self.v_dates = tk.StringVar(value=once_default)
        wd = set(t.get("weekdays", [])) if t.get("type") == "weekly" else {
            (default_date or date.today()).weekday()} - {5, 6}
        self.v_week = [tk.BooleanVar(value=i in wd) for i in range(7)]
        days = t.get("days", []) if t.get("type") == "monthly" else []
        self.v_mdays = tk.StringVar(value=",".join(str(x) for x in days if x != -1)
                                    or ("" if -1 in days else str((default_date or date.today()).day)))
        self.v_mlast = tk.BooleanVar(value=-1 in days)
        hh, mm = t.get("time", "09:00").split(":")
        self.v_hour, self.v_min = tk.StringVar(value=hh), tk.StringVar(value=mm)
        self.v_shift = tk.StringVar()
        self.v_start = tk.StringVar(value=t.get("start", ""))
        self.v_end = tk.StringVar(value=t.get("end", ""))
        self.v_memo = tk.StringVar(value=t.get("memo", ""))
        self.v_preview = tk.StringVar()

        row = 0
        ttk.Label(self, text="업무 이름").grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
        e = ttk.Entry(self, textvariable=self.v_title, width=36)
        e.grid(row=row, column=1, columnspan=3, sticky="we", pady=4)
        e.focus_set()

        row += 1
        ttk.Label(self, text="언제").grid(row=row, column=0, sticky="nw", pady=4, padx=(0, 12))
        tf = ttk.Frame(self)
        tf.grid(row=row, column=1, columnspan=3, sticky="w", pady=4, padx=(0, 12))
        for val, label in TYPE_CHOICES:
            ttk.Radiobutton(tf, text=label, value=val, variable=self.v_type,
                            command=self._on_type).pack(side="left", padx=(0, 10))

        row += 1
        self.rule_box = ttk.Frame(self)
        self.rule_box.grid(row=row, column=1, columnspan=3, sticky="we", pady=(0, 6))
        self.f_once = ttk.Frame(self.rule_box)
        ttk.Entry(self.f_once, textvariable=self.v_dates, width=36).pack(anchor="w")
        ttk.Label(self.f_once, text="예) 2026-12-24   여러 날은 쉼표로: 12/10, 12/24",
                  foreground=C["muted"]).pack(anchor="w")
        self.f_week = ttk.Frame(self.rule_box)
        for i, name in enumerate(WEEKDAYS):
            ttk.Checkbutton(self.f_week, text=name, variable=self.v_week[i],
                            command=self._update_preview).pack(side="left", padx=(0, 6))
        self.f_month = ttk.Frame(self.rule_box)
        ttk.Label(self.f_month, text="매월").pack(side="left")
        ttk.Entry(self.f_month, textvariable=self.v_mdays, width=10).pack(side="left", padx=4)
        ttk.Label(self.f_month, text="일").pack(side="left")
        ttk.Checkbutton(self.f_month, text="말일", variable=self.v_mlast,
                        command=self._update_preview).pack(side="left", padx=10)
        ttk.Label(self.f_month, text="(여러 날: 10,25)", foreground=C["muted"]).pack(side="left")
        self.f_daily = ttk.Frame(self.rule_box)
        ttk.Label(self.f_daily, text="주말·공휴일을 뺀 모든 날 알림", foreground=C["muted"]).pack(anchor="w")

        row += 1
        ttk.Label(self, text="알림 시각").grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
        tm = ttk.Frame(self)
        tm.grid(row=row, column=1, columnspan=3, sticky="w", pady=4, padx=(0, 12))
        ttk.Spinbox(tm, textvariable=self.v_hour, values=[f"{h:02d}" for h in range(24)],
                    width=4, wrap=True).pack(side="left")
        ttk.Label(tm, text=" : ").pack(side="left")
        ttk.Spinbox(tm, textvariable=self.v_min, values=[f"{m:02d}" for m in range(0, 60, 5)],
                    width=4, wrap=True).pack(side="left")

        row += 1
        self.shift_label = ttk.Label(self, text="휴일이면")
        self.shift_label.grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
        self.shift_combo = ttk.Combobox(self, state="readonly", width=20,
                                        values=[lbl for _, lbl in SHIFT_CHOICES])
        self.shift_combo.grid(row=row, column=1, columnspan=3, sticky="w", pady=4, padx=(0, 12))
        self.shift_combo.bind("<<ComboboxSelected>>", self._on_shift)
        self._shift_touched = bool(t.get("shift"))
        self._set_shift(t.get("shift") or self._default_shift())

        row += 1
        ttk.Label(self, text="메모").grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
        ttk.Entry(self, textvariable=self.v_memo, width=36).grid(row=row, column=1, columnspan=3,
                                                                 sticky="we", pady=4)
        row += 1
        ttk.Label(self, text="색상").grid(row=row, column=0, sticky="nw", pady=4, padx=(0, 12))
        self.v_fg = tk.StringVar(value=t.get("fg", ""))
        self.v_bg = tk.StringVar(value=t.get("bg", ""))
        cf = ttk.Frame(self)
        cf.grid(row=row, column=1, columnspan=3, sticky="w", pady=4)
        top = ttk.Frame(cf)
        top.pack(anchor="w")
        self.color_preview = tk.Label(top, padx=10, pady=3, font=app.f_bold, relief="solid", bd=1)
        self.color_preview.pack(side="left")
        ttk.Button(top, text="글자색…", command=lambda: self._pick_color("fg")).pack(side="left", padx=(10, 4))
        ttk.Button(top, text="배경색…", command=lambda: self._pick_color("bg")).pack(side="left", padx=4)
        ttk.Button(top, text="기본", command=lambda: self._set_colors("", "")).pack(side="left", padx=4)
        presets = ttk.Frame(cf)
        presets.pack(anchor="w", pady=(6, 0))
        for fg, bg in COLOR_PRESETS:
            sw = tk.Label(presets, text="가", width=3, fg=fg, bg=bg or "#ffffff", font=app.f_bold,
                          relief="solid", bd=1, cursor="hand2")
            sw.pack(side="left", padx=(0, 4))
            sw.bind("<Button-1>", lambda e, f=fg, b=bg: self._set_colors(f, b))
        self.v_title.trace_add("write", lambda *_: self._update_color_preview())
        self._update_color_preview()

        row += 1
        ttk.Label(self, text="적용 기간").grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
        pf = ttk.Frame(self)
        pf.grid(row=row, column=1, columnspan=3, sticky="w", pady=4, padx=(0, 12))
        ttk.Entry(pf, textvariable=self.v_start, width=12).pack(side="left")
        ttk.Label(pf, text=" ~ ").pack(side="left")
        ttk.Entry(pf, textvariable=self.v_end, width=12).pack(side="left")
        ttk.Label(pf, text="  (비우면 제한 없음)", foreground=C["muted"]).pack(side="left")

        row += 1
        pv = tk.Label(self, textvariable=self.v_preview, justify="left", anchor="w", wraplength=380,
                      bg=C["accent_bg"], fg=C["text"], padx=10, pady=8)
        pv.grid(row=row, column=0, columnspan=4, sticky="we", pady=(10, 6))

        row += 1
        bf = ttk.Frame(self)
        bf.grid(row=row, column=0, columnspan=4, sticky="e", pady=(6, 0))
        ttk.Button(bf, text="취소", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(bf, text="저장", style="Accent.TButton", command=self._save).pack(side="right")

        for v in (self.v_dates, self.v_mdays, self.v_start, self.v_end, self.v_title):
            v.trace_add("write", lambda *_: self._update_preview())
        self.bind("<Return>", lambda e: self._save())
        self.bind("<Escape>", lambda e: self.destroy())
        self._on_type()
        self.app.center(self)
        self.grab_set()

    def _set_colors(self, fg: str, bg: str) -> None:
        self.v_fg.set("" if fg == "#202124" and not bg else fg)
        self.v_bg.set(bg)
        self._update_color_preview()

    def _pick_color(self, which: str) -> None:
        var = self.v_fg if which == "fg" else self.v_bg
        cur = var.get() or ("#202124" if which == "fg" else "#ffffff")
        _rgb, hexcolor = colorchooser.askcolor(color=cur, parent=self,
                                               title="글자색 선택" if which == "fg" else "배경색 선택")
        if hexcolor:
            var.set(hexcolor)
            self._update_color_preview()

    def _update_color_preview(self) -> None:
        fg, bg = self.v_fg.get() or C["text"], self.v_bg.get() or "#ffffff"
        self.color_preview.configure(text=short(self.v_title.get().strip() or "미리보기", 14), fg=fg, bg=bg)

    def _on_shift(self, _e=None) -> None:
        self._shift_touched = True
        self._update_preview()

    def _default_shift(self) -> str:
        return "skip" if self.v_type.get() == "weekly" else "before"

    def _set_shift(self, key: str) -> None:
        self.shift_combo.set(dict(SHIFT_CHOICES)[key])

    def _get_shift(self) -> str:
        label = self.shift_combo.get()
        return next(k for k, v in SHIFT_CHOICES if v == label)

    def _on_type(self) -> None:
        for f in (self.f_once, self.f_week, self.f_month, self.f_daily):
            f.pack_forget()
        kind = self.v_type.get()
        {"once": self.f_once, "weekly": self.f_week, "monthly": self.f_month,
         "daily": self.f_daily}[kind].pack(anchor="w")
        self.shift_combo.configure(state="disabled" if kind == "daily" else "readonly")
        if not self._shift_touched:
            self._set_shift(self._default_shift())
        self._update_preview()

    def _build(self, allow_empty_title: bool = False) -> dict:
        """입력값 → 업무 dict. 잘못된 값이면 ValueError."""
        title = self.v_title.get().strip() or ("(이름 없음)" if allow_empty_title else "")
        if not title:
            raise ValueError("업무 이름을 입력하세요.")
        kind = self.v_type.get()
        try:
            hhmm = core.parse_time(f"{int(self.v_hour.get()):02d}:{int(self.v_min.get()):02d}")
        except (ValueError, SystemExit):
            raise ValueError("알림 시각을 확인하세요.") from None
        task = {"title": title, "type": kind, "time": hhmm}
        if kind == "once":
            dates = parse_dates(self.v_dates.get())
            if not dates:
                raise ValueError("날짜를 입력하세요.")
            task["dates"] = [d.isoformat() for d in dates]
        elif kind == "weekly":
            wd = [i for i, v in enumerate(self.v_week) if v.get()]
            if not wd:
                raise ValueError("요일을 하나 이상 고르세요.")
            task["weekdays"] = wd
        elif kind == "monthly":
            days = []
            if self.v_mdays.get().strip():
                try:
                    days = core.parse_month_days(self.v_mdays.get())
                except SystemExit as e:
                    raise ValueError(friendly_error(e)) from None
            if self.v_mlast.get():
                days.append(-1)
            if not days:
                raise ValueError("매월 며칠인지 입력하세요.")
            task["days"] = sorted(set(days))
        if kind != "daily":
            task["shift"] = self._get_shift()
        for key, var in (("start", self.v_start), ("end", self.v_end)):
            if var.get().strip():
                task[key] = parse_dates(var.get())[0].isoformat()
        if self.v_memo.get().strip():
            task["memo"] = self.v_memo.get().strip()
        if self.v_fg.get():
            task["fg"] = self.v_fg.get()
        if self.v_bg.get():
            task["bg"] = self.v_bg.get()
        return task

    def _update_preview(self) -> None:
        try:
            task = self._build(allow_empty_title=True)
        except Exception as e:
            self.v_preview.set(f"⚠ {friendly_error(e)}")
            return
        store = load_store()
        nxt = core.next_dates({**task, "id": 0, "active": True}, store)
        if not nxt:
            self.v_preview.set("⚠ 앞으로 알림이 울릴 영업일이 없습니다.")
            return
        lines = "다음 알림일: " + ", ".join(core.fmt_date(d) for d in nxt)
        if task["type"] == "once":
            for s in task["dates"]:
                d = date.fromisoformat(s)
                if not core.is_business_day(d, store):
                    moved = core.shift_date(d, task["shift"], store)
                    lines += (f"\n· {core.fmt_date(d)} 은(는) {core.holiday_name(d, store)} → "
                              + (f"{core.fmt_date(moved)} 에 알림" if moved else "알림 없음"))
        self.v_preview.set(lines)

    def _save(self) -> None:
        self._shift_touched = True
        try:
            task = self._build()
        except Exception as e:
            messagebox.showwarning("입력 확인", friendly_error(e), parent=self)
            return
        store = load_store()
        if self.task:
            old = next((t for t in store["tasks"] if t["id"] == self.task["id"]), None)
            if old is None:
                messagebox.showerror("오류", "이 업무가 이미 삭제되었습니다.", parent=self)
                return
            keep = {k: old[k] for k in ("id", "active", "created") if k in old}
            old.clear()
            old.update(keep, **task)
        else:
            task.update(id=store["next_id"], active=True, created=date.today().isoformat())
            store["tasks"].append(task)
            store["next_id"] += 1
        save_store(store)
        self.destroy()
        self.app.refresh()


# ── 알림 창 ──────────────────────────────────────────────────────────────
class ReminderWindow(tk.Toplevel):
    def __init__(self, app: "App", items: list[dict], test: bool = False):
        super().__init__(app.root)
        self.app = app
        self.title("🔔 업무 알림")
        self.configure(bg="#ffffff", padx=20, pady=16)
        self.attributes("-topmost", True)
        self.resizable(False, False)
        today = date.today()
        tk.Label(self, text=f"📌 오늘 할 업무 ({core.fmt_date(today)})", bg="#ffffff", fg=C["accent"],
                 font=app.f_title).pack(anchor="w", pady=(0, 10))
        for t in items:
            row = tk.Frame(self, bg="#ffffff")
            row.pack(fill="x", pady=3)
            txt = f"{t['time']}  {t['title']}"
            fg, bg = task_colors(t)
            tk.Label(row, text=txt, bg=bg, fg=fg, font=app.f_bold, anchor="w", padx=4
                     ).pack(side="left")
            btn = ttk.Button(row, text="완료", state="disabled" if test else "normal")
            btn.configure(command=lambda tid=t["id"], b=btn: self._done(tid, b))
            btn.pack(side="right", padx=(16, 0))
            if t.get("memo"):
                tk.Label(self, text="    " + t["memo"], bg="#ffffff", fg=C["muted"], anchor="w"
                         ).pack(fill="x")
        ttk.Button(self, text="확인", style="Accent.TButton", command=self.destroy).pack(anchor="e", pady=(14, 0))
        app.center(self)
        self.lift()
        self.focus_force()

    def _done(self, task_id: int, btn: ttk.Button) -> None:
        core.set_done(task_id, date.today())
        btn.configure(text="✔ 완료됨", state="disabled")
        self.app.refresh()


# ── 메인 창 ──────────────────────────────────────────────────────────────
class App:
    def __init__(self, root: tk.Tk, minimized: bool = False):
        self.root = root
        root.title("업무 알림이")
        root.geometry("1160x780")
        root.minsize(940, 600)
        self._setup_style()
        self.store = load_store()
        self.view_month = date.today().replace(day=1)
        self.selected = date.today()

        self._build_header()
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._build_calendar_tab()
        self._build_tasks_tab()
        self._build_holiday_tab()
        self._build_settings_tab()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh()
        if minimized:
            root.iconify()
        root.after(1500, self.check_reminders)

    # 스타일 ------------------------------------------------------------
    def _setup_style(self) -> None:
        families = set(tkfont.families(self.root))
        for fam in ("Malgun Gothic", "맑은 고딕", "Apple SD Gothic Neo", "AppleGothic",
                    "Noto Sans CJK KR", "NanumGothic", "Noto Sans KR", "WenQuanYi Zen Hei"):
            if fam in families:
                break
        else:
            fam = tkfont.nametofont("TkDefaultFont").actual("family")
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            tkfont.nametofont(name).configure(family=fam, size=10)
        self.f_small = tkfont.Font(family=fam, size=9)
        self.f_small_strike = tkfont.Font(family=fam, size=9, overstrike=1)
        self.f_bold = tkfont.Font(family=fam, size=10, weight="bold")
        self.f_bold_strike = tkfont.Font(family=fam, size=10, weight="bold", overstrike=1)
        self.f_title = tkfont.Font(family=fam, size=14, weight="bold")
        self.f_big = tkfont.Font(family=fam, size=18, weight="bold")

        style = ttk.Style(self.root)
        if "clam" in style.theme_names() and platform.system() == "Linux":
            style.theme_use("clam")
        style.configure("Accent.TButton", font=self.f_bold)
        style.configure("Treeview", rowheight=26)
        style.configure("TNotebook.Tab", padding=(14, 6))

    def center(self, win: tk.Toplevel) -> None:
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        if self.root.state() == "iconic" or not self.root.winfo_viewable():
            x = (win.winfo_screenwidth() - w) // 2
            y = (win.winfo_screenheight() - h) // 3
        else:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 3
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    # 헤더 --------------------------------------------------------------
    def _build_header(self) -> None:
        bar = ttk.Frame(self.root, padding=(14, 12, 14, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="🔔 업무 알림이", font=self.f_big).pack(side="left")
        self.v_status = tk.StringVar()
        ttk.Label(bar, textvariable=self.v_status, foreground="#5f6368").pack(side="left", padx=16)
        ttk.Button(bar, text="＋ 업무 추가", style="Accent.TButton",
                   command=lambda: TaskDialog(self, default_date=self.selected)).pack(side="right")

    # 달력 탭 ------------------------------------------------------------
    def _build_calendar_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="  📅 달력  ")
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=0, minsize=300)
        tab.rowconfigure(0, weight=1)

        left = ttk.Frame(tab)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        nav = ttk.Frame(left)
        nav.pack(fill="x", pady=(0, 8))
        ttk.Button(nav, text="◀", width=3, command=lambda: self.move_month(-1)).pack(side="left")
        self.v_month = tk.StringVar()
        ttk.Label(nav, textvariable=self.v_month, font=self.f_title, width=12, anchor="center"
                  ).pack(side="left", padx=6)
        ttk.Button(nav, text="▶", width=3, command=lambda: self.move_month(1)).pack(side="left")
        ttk.Button(nav, text="오늘", command=self.go_today).pack(side="left", padx=10)
        legend = ttk.Frame(nav)
        legend.pack(side="right")
        for color, label in ((C["holiday_bg"], "공휴일"), (C["weekend_bg"], "주말"), (C["accent_bg"], "선택")):
            tk.Label(legend, text="  ", bg=color, relief="solid", bd=1).pack(side="left", padx=(8, 3))
            ttk.Label(legend, text=label, foreground="#5f6368").pack(side="left")

        self.grid_frame = tk.Frame(left, bg=C["line"])
        self.grid_frame.pack(fill="both", expand=True)
        for c in range(7):
            self.grid_frame.columnconfigure(c, weight=1, uniform="day")
            color = C["holiday"] if c == 6 else (C["accent"] if c == 5 else C["text"])
            tk.Label(self.grid_frame, text=WEEKDAYS[c], bg="#fafafa", fg=color, font=self.f_bold,
                     pady=4).grid(row=0, column=c, sticky="nsew", padx=(0, 1), pady=(0, 1))
        self.cells = []
        for r in range(6):
            self.grid_frame.rowconfigure(r + 1, weight=1, uniform="week")
            for c in range(7):
                cell = tk.Frame(self.grid_frame, bg=C["cell_bg"], padx=4, pady=1,
                                highlightthickness=2, highlightbackground=C["cell_bg"])
                cell.grid(row=r + 1, column=c, sticky="nsew", padx=(0, 1), pady=(0, 1))
                cell.grid_propagate(False)
                day = tk.Label(cell, anchor="w", font=self.f_bold, bg=C["cell_bg"])
                day.pack(fill="x")
                lines = []
                for _ in range(4):  # 한 칸에 최대 4줄 (업무 3개 + "외 N건")
                    lb = tk.Label(cell, anchor="w", font=self.f_small, bg=C["cell_bg"], padx=2, pady=0)
                    lb.pack(fill="x")
                    lines.append(lb)
                self.cells.append((cell, day, lines))

        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="nsew")
        self.v_sel_title = tk.StringVar()
        ttk.Label(right, textvariable=self.v_sel_title, font=self.f_title).pack(anchor="w")
        self.v_sel_sub = tk.StringVar()
        self.sel_sub = ttk.Label(right, textvariable=self.v_sel_sub, foreground="#5f6368")
        self.sel_sub.pack(anchor="w", pady=(2, 10))
        self.day_list = ttk.Frame(right)
        self.day_list.pack(fill="both", expand=True)
        ttk.Button(right, text="＋ 이 날짜에 업무 추가",
                   command=lambda: TaskDialog(self, default_date=self.selected)).pack(fill="x", pady=(8, 0))

    def move_month(self, step: int) -> None:
        y, m = self.view_month.year, self.view_month.month + step
        y, m = (y - 1, 12) if m == 0 else (y + 1, 1) if m == 13 else (y, m)
        self.view_month = date(y, m, 1)
        self.render_calendar()

    def go_today(self) -> None:
        self.selected = date.today()
        self.view_month = self.selected.replace(day=1)
        self.render_calendar()
        self.render_day()

    def select(self, d: date) -> None:
        self.selected = d
        if (d.year, d.month) != (self.view_month.year, self.view_month.month):
            self.view_month = d.replace(day=1)
        self.render_calendar()
        self.render_day()

    def render_calendar(self) -> None:
        store, vm, today = self.store, self.view_month, date.today()
        self.v_month.set(f"{vm.year}년 {vm.month}월")
        first = vm - timedelta(days=vm.weekday())
        for i, (cell, day, line_labels) in enumerate(self.cells):
            d = first + timedelta(days=i)
            in_month = d.month == vm.month
            hname = core.holiday_name(d, store)
            is_red = hname is not None and d.weekday() < 5 or d.weekday() == 6
            bg = (C["accent_bg"] if d == self.selected else C["holiday_bg"] if hname and d.weekday() < 5
                  else C["weekend_bg"] if d.weekday() >= 5 else C["cell_bg"])
            fg_day = C["holiday"] if is_red else (C["accent"] if d.weekday() == 5 else C["text"])
            if not in_month:
                fg_day = C["muted"]
            # 줄마다 (글자, 글자색, 배경색, 폰트)
            lines = []
            if hname and (d.weekday() < 5 or d.isoformat() in core.KR_HOLIDAYS
                          or d.isoformat() in store["holidays"]):
                lines.append(("🏖 " + short(hname, 9), C["holiday"] if in_month else C["muted"], bg, self.f_small))
            if not hname:
                items = core.tasks_on(d, store)
                done = core.done_ids(d)
                for t in items[:3]:
                    fg, tbg = task_colors(t, C["text"], bg)
                    if not in_month:
                        fg, tbg = C["muted"], bg
                    is_done = t["id"] in done
                    lines.append((short(t["title"], 10), fg, tbg,
                                  self.f_small_strike if is_done else self.f_small))
                if len(items) > 3:
                    lines.append((f"  외 {len(items) - 3}건", C["muted"], bg, self.f_small))
            border = C["today"] if d == today else bg
            cell.configure(bg=bg, highlightbackground=border, highlightcolor=border)
            day.configure(text=f"{d.day}" + ("  오늘" if d == today else ""), fg=fg_day, bg=bg)
            for j, lb in enumerate(line_labels):
                text, fg, lbg, fnt = lines[j] if j < len(lines) else ("", C["text"], bg, self.f_small)
                lb.configure(text=text, fg=fg, bg=lbg, font=fnt)
            for w in (cell, day, *line_labels):
                w.bind("<Button-1>", lambda e, dd=d: self.select(dd))
                w.bind("<Double-Button-1>", lambda e, dd=d: TaskDialog(self, default_date=dd))

    def render_day(self) -> None:
        d, store = self.selected, self.store
        for w in self.day_list.winfo_children():
            w.destroy()
        self.v_sel_title.set(f"{d.month}월 {d.day}일 {WEEKDAYS[d.weekday()]}요일")
        hname = core.holiday_name(d, store)
        if hname:
            self.v_sel_sub.set(f"🏖 {hname} — 쉬는 날이라 알림이 없습니다.")
            self.sel_sub.configure(foreground=C["holiday"])
            if d.weekday() < 5 or d.isoformat() in store["holidays"]:
                ttk.Button(self.day_list, text="이 날 출근해요 (근무일로 지정)",
                           command=lambda: self.holiday_action("work", d)).pack(anchor="w")
            return
        items = core.tasks_on(d, store)
        done = core.done_ids(d)
        self.v_sel_sub.set(f"영업일 · 업무 {len(items)}건" + (f" · 완료 {len(done & {t['id'] for t in items})}건" if items else ""))
        self.sel_sub.configure(foreground="#5f6368")
        if not items:
            ttk.Label(self.day_list, text="할 업무가 없습니다.\n달력 날짜를 두 번 클릭하면\n업무를 추가할 수 있어요.",
                      foreground=C["muted"]).pack(anchor="w")
        for t in items:
            box = tk.Frame(self.day_list, bg="#ffffff", highlightthickness=1, highlightbackground=C["line"],
                           padx=8, pady=6)
            box.pack(fill="x", pady=3)
            var = tk.BooleanVar(value=t["id"] in done)
            cb = tk.Checkbutton(box, variable=var, bg="#ffffff", activebackground="#ffffff",
                                command=lambda tid=t["id"], v=var: self.toggle_done(tid, v.get()))
            cb.grid(row=0, column=0, rowspan=2, sticky="n")
            fg, tbg = task_colors(t)
            title = tk.Label(box, text=f"{t['time']}  {t['title']}", bg=tbg, fg=fg, anchor="w", padx=4,
                             font=self.f_bold_strike if var.get() else self.f_bold)
            title.grid(row=0, column=1, sticky="w")
            sub = core.describe(t).split(" · ")[0] + (f" · {t['memo']}" if t.get("memo") else "")
            tk.Label(box, text=sub, bg="#ffffff", fg="#5f6368", anchor="w", padx=4,
                     font=self.f_small_strike if var.get() else self.f_small,
                     wraplength=220, justify="left").grid(row=1, column=1, sticky="w")
            box.columnconfigure(1, weight=1)
            for w in (box, title):
                w.bind("<Double-Button-1>", lambda e, tt=t: TaskDialog(self, task=tt))

    def toggle_done(self, task_id: int, done: bool) -> None:
        core.set_done(task_id, self.selected, done)
        self.refresh()

    # 업무 목록 탭 --------------------------------------------------------
    def _build_tasks_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="  📋 업무 목록  ")
        cols = ("time", "title", "rule", "next", "state")
        tree = ttk.Treeview(tab, columns=cols, show="headings", selectmode="browse")
        for col, label, width in (("time", "시각", 60), ("title", "업무", 220), ("rule", "규칙", 330),
                                  ("next", "다음 알림일", 240), ("state", "상태", 70)):
            tree.heading(col, text=label)
            tree.column(col, width=width, anchor="center" if col in ("time", "state") else "w")
        tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(tab, orient="vertical", command=tree.yview)
        sb.pack(side="left", fill="y")
        tree.configure(yscrollcommand=sb.set)
        tree.tag_configure("paused", foreground=C["muted"])
        tree.bind("<Double-1>", lambda e: self.edit_selected())
        self.task_tree = tree

        side = ttk.Frame(tab, padding=(12, 0, 0, 0))
        side.pack(side="left", fill="y")
        for text, cmd in (("＋ 추가", lambda: TaskDialog(self, default_date=self.selected)),
                          ("✎ 수정", self.edit_selected), ("⏸ 일시정지 / 재개", self.toggle_pause),
                          ("🗑 삭제", self.delete_selected)):
            ttk.Button(side, text=text, command=cmd, width=16).pack(fill="x", pady=3)
        ttk.Label(side, text="두 번 클릭해도\n수정할 수 있어요.", foreground=C["muted"]).pack(pady=12)

    def _selected_task(self) -> dict | None:
        sel = self.task_tree.selection()
        if not sel:
            messagebox.showinfo("업무 선택", "목록에서 업무를 먼저 선택하세요.", parent=self.root)
            return None
        tid = int(sel[0])
        return next((t for t in self.store["tasks"] if t["id"] == tid), None)

    def edit_selected(self) -> None:
        t = self._selected_task()
        if t:
            TaskDialog(self, task=t)

    def toggle_pause(self) -> None:
        t = self._selected_task()
        if not t:
            return
        store = load_store()
        for x in store["tasks"]:
            if x["id"] == t["id"]:
                x["active"] = not x.get("active", True)
        save_store(store)
        self.refresh()

    def delete_selected(self) -> None:
        t = self._selected_task()
        if t and messagebox.askyesno("삭제", f"'{t['title']}' 업무를 삭제할까요?", parent=self.root):
            store = load_store()
            store["tasks"] = [x for x in store["tasks"] if x["id"] != t["id"]]
            save_store(store)
            self.refresh()

    def render_tasks(self) -> None:
        tree = self.task_tree
        sel = tree.selection()
        tree.delete(*tree.get_children())
        for t in sorted(self.store["tasks"], key=lambda t: (t.get("time", ""), t["id"])):
            active = t.get("active", True)
            nxt = core.next_dates({**t, "active": True}, self.store, 3) if active else []
            rule = core.describe(t).replace(" · [일시정지]", "")
            tags = ("paused",)
            if active:
                tags = (f"c{t['id']}",)
                fg, bg = task_colors(t)
                tree.tag_configure(tags[0], foreground=fg, background=bg)
            tree.insert("", "end", iid=str(t["id"]), tags=tags, values=(
                t.get("time", "09:00"), t["title"] + (f"  ({t['memo']})" if t.get("memo") else ""), rule,
                ", ".join(core.fmt_date(d) for d in nxt) or ("-" if active else ""),
                "켜짐" if active else "일시정지"))
        if sel and tree.exists(sel[0]):
            tree.selection_set(sel[0])

    # 휴일 탭 -------------------------------------------------------------
    def _build_holiday_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="  🏖 휴일  ")
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="연도").pack(side="left")
        self.v_hyear = tk.StringVar(value=str(date.today().year))
        sp = ttk.Spinbox(top, from_=2024, to=2035, textvariable=self.v_hyear, width=6,
                         command=self.render_holidays)
        sp.pack(side="left", padx=6)
        sp.bind("<Return>", lambda e: self.render_holidays())
        self.v_hwarn = tk.StringVar()
        ttk.Label(top, textvariable=self.v_hwarn, foreground=C["holiday"]).pack(side="left", padx=10)

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        tree = ttk.Treeview(body, columns=("date", "name", "kind"), show="headings", selectmode="browse")
        for col, label, width in (("date", "날짜", 140), ("name", "이름", 260), ("kind", "구분", 140)):
            tree.heading(col, text=label)
            tree.column(col, width=width)
        tree.tag_configure("work", foreground=C["accent"])
        tree.tag_configure("user", foreground=C["done"])
        tree.pack(side="left", fill="both", expand=True)
        hsb = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
        hsb.pack(side="left", fill="y")
        tree.configure(yscrollcommand=hsb.set)
        self.hol_tree = tree

        form = ttk.LabelFrame(body, text="휴일 직접 관리", padding=12)
        form.pack(side="left", fill="y", padx=(12, 0))
        ttk.Label(form, text="날짜 (예: 2026-12-31)").pack(anchor="w")
        self.v_hdate = tk.StringVar(value=date.today().isoformat())
        ttk.Entry(form, textvariable=self.v_hdate, width=22).pack(anchor="w", pady=(2, 8))
        ttk.Label(form, text="이름").pack(anchor="w")
        self.v_hname = tk.StringVar(value="회사 휴무일")
        ttk.Entry(form, textvariable=self.v_hname, width=22).pack(anchor="w", pady=(2, 10))
        ttk.Button(form, text="🏖 휴일로 추가", command=lambda: self.holiday_action("add")).pack(fill="x", pady=2)
        ttk.Button(form, text="💼 근무일로 지정", command=lambda: self.holiday_action("work")).pack(fill="x", pady=2)
        ttk.Button(form, text="↩ 선택한 사용자 설정 삭제", command=self.holiday_remove).pack(fill="x", pady=(14, 2))
        ttk.Label(form, text="· 회사 창립일, 임시공휴일 등은\n  '휴일로 추가'\n· 공휴일이지만 출근하면\n  '근무일로 지정'\n"
                             "  (그날도 알림이 옵니다)", foreground="#5f6368", justify="left").pack(anchor="w", pady=12)
        tree.bind("<<TreeviewSelect>>", self._on_holiday_select)

    def _on_holiday_select(self, _e=None) -> None:
        sel = self.hol_tree.selection()
        if sel:
            self.v_hdate.set(sel[0])

    def holiday_action(self, action: str, d: date | None = None) -> None:
        try:
            d = d or core.parse_date(self.v_hdate.get())
        except Exception as e:
            messagebox.showwarning("입력 확인", friendly_error(e), parent=self.root)
            return
        key = d.isoformat()
        store = load_store()
        name = self.v_hname.get().strip()
        if action == "add":
            store["holidays"][key] = name or "회사 휴무일"
            store["workdays"].pop(key, None)
        else:
            store["workdays"][key] = "출근일"
            store["holidays"].pop(key, None)
        save_store(store)
        self.refresh()

    def holiday_remove(self) -> None:
        sel = self.hol_tree.selection()
        key = sel[0] if sel else self.v_hdate.get().strip()
        store = load_store()
        if store["holidays"].pop(key, None) is None and store["workdays"].pop(key, None) is None:
            messagebox.showinfo("휴일", "기본 공휴일은 삭제할 수 없습니다.\n출근하는 날이면 '근무일로 지정'을 쓰세요.",
                                parent=self.root)
            return
        save_store(store)
        self.refresh()

    def render_holidays(self) -> None:
        try:
            year = int(self.v_hyear.get())
        except ValueError:
            return
        store, tree = self.store, self.hol_tree
        tree.delete(*tree.get_children())
        keys = sorted(k for k in {**core.KR_HOLIDAYS, **store["holidays"], **store["workdays"]}
                      if k.startswith(str(year)))
        for k in keys:
            d = date.fromisoformat(k)
            if k in store["workdays"]:
                name, kind, tag = core.KR_HOLIDAYS.get(k, store["workdays"][k]), "💼 근무일로 지정", "work"
            elif k in store["holidays"]:
                name, kind, tag = store["holidays"][k], "사용자 추가", "user"
            else:
                name, kind, tag = core.KR_HOLIDAYS[k], "공휴일" + (" (주말)" if d.weekday() >= 5 else ""), ""
            tree.insert("", "end", iid=k, tags=(tag,), values=(f"{k} ({WEEKDAYS[d.weekday()]})", name, kind))
        self.v_hwarn.set("" if year in core.KNOWN_YEARS else
                         f"⚠ {year}년 공휴일은 내장되어 있지 않습니다. 오른쪽에서 직접 추가하세요.")

    # 설정 탭 -------------------------------------------------------------
    def _build_settings_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=20)
        self.nb.add(tab, text="  ⚙ 설정  ")
        s = self.store["settings"]
        self.v_toast = tk.BooleanVar(value=s.get("toast", True))
        self.v_window = tk.BooleanVar(value=s.get("window", True))
        self.v_sound = tk.BooleanVar(value=s.get("sound", True))
        self.v_auto = tk.BooleanVar(value=autostart_enabled())
        box = ttk.LabelFrame(tab, text="알림 방법", padding=12)
        box.pack(fill="x")
        ttk.Checkbutton(box, text="운영체제 알림 (Windows 토스트 / macOS 알림 센터)", variable=self.v_toast,
                        command=self.save_settings).pack(anchor="w", pady=2)
        ttk.Checkbutton(box, text="화면 맨 앞에 알림 창 띄우기 ([완료] 버튼 포함)", variable=self.v_window,
                        command=self.save_settings).pack(anchor="w", pady=2)
        ttk.Checkbutton(box, text="알림음", variable=self.v_sound, command=self.save_settings).pack(anchor="w", pady=2)
        ttk.Button(box, text="🔔 알림 테스트", command=self.test_notify).pack(anchor="w", pady=(10, 0))

        box2 = ttk.LabelFrame(tab, text="실행", padding=12)
        box2.pack(fill="x", pady=12)
        ttk.Checkbutton(box2, text="컴퓨터를 켜면 자동으로 실행 (최소화 상태로 시작)", variable=self.v_auto,
                        command=self.toggle_autostart).pack(anchor="w")
        ttk.Label(box2, text="창을 닫으면 알림이 오지 않습니다. 알림을 받으려면 창을 최소화해 두세요.",
                  foreground="#5f6368").pack(anchor="w", pady=(8, 0))
        ttk.Label(tab, text=f"데이터 위치: {core.APP_DIR}", foreground=C["muted"]).pack(anchor="w", pady=8)

    def save_settings(self) -> None:
        store = load_store()
        store["settings"] = {"toast": self.v_toast.get(), "window": self.v_window.get(), "sound": self.v_sound.get()}
        save_store(store)
        self.store = store

    def toggle_autostart(self) -> None:
        try:
            set_autostart(self.v_auto.get())
        except OSError as e:
            messagebox.showerror("자동 실행", f"설정하지 못했습니다: {e}", parent=self.root)
            self.v_auto.set(autostart_enabled())

    def test_notify(self) -> None:
        sample = [{"id": -1, "time": datetime.now().strftime("%H:%M"), "title": "알림 테스트",
                   "memo": "업무 시각이 되면 이렇게 알려 드려요."}]
        self.show_notification("🔔 업무 알림이 테스트", "업무 시각이 되면 이렇게 알려 드려요.", sample, test=True)

    # 알림 ---------------------------------------------------------------
    def show_notification(self, title: str, body: str, items: list[dict], test: bool = False) -> None:
        s = load_store()["settings"]
        if s.get("sound", True):
            self.root.bell()
        toast_ok = False
        if s.get("toast", True):
            try:
                toast_ok = core.system_notify(title, body)
            except Exception:
                toast_ok = False
        if s.get("window", True) or not toast_ok:
            ReminderWindow(self, items, test=test)

    def check_reminders(self) -> None:
        try:
            self.store = load_store()
            if core.send_due(self.store, popup=False, notifier=self.show_notification):
                self.refresh()
            elif date.today() != getattr(self, "_last_day", date.today()):
                self.go_today()  # 자정이 지나면 오늘로 이동
            self._last_day = date.today()
        except Exception as e:
            print(f"알림 확인 오류: {e}", file=sys.stderr)
        self.root.after(CHECK_INTERVAL_MS, self.check_reminders)

    # 공통 ---------------------------------------------------------------
    def refresh(self) -> None:
        self.store = load_store()
        today = date.today()
        hname = core.holiday_name(today, self.store)
        if hname:
            nxt = core.shift_date(today, "after", self.store)
            self.v_status.set(f"오늘 {core.fmt_date(today)} · 🏖 {hname} (쉬는 날)"
                              + (f" · 다음 영업일 {core.fmt_date(nxt)}" if nxt else ""))
        else:
            items = core.tasks_on(today, self.store)
            done = core.done_ids(today) & {t["id"] for t in items}
            self.v_status.set(f"오늘 {core.fmt_date(today)} · 업무 {len(items)}건 · 완료 {len(done)}건")
        self.render_calendar()
        self.render_day()
        self.render_tasks()
        self.render_holidays()

    def on_close(self) -> None:
        ans = messagebox.askyesnocancel(
            "업무 알림이",
            "창을 닫으면 알림을 받을 수 없습니다.\n\n[예] 최소화하고 계속 알림 받기\n[아니요] 완전히 종료",
            parent=self.root)
        if ans is None:
            return
        if ans:
            self.root.iconify()
        else:
            self.root.destroy()


def main() -> None:
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:  # 두 번 실행되어 알림이 중복되는 것을 막음
        lock.bind(("127.0.0.1", SINGLE_INSTANCE_PORT))
    except OSError:
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("업무 알림이", "이미 실행 중입니다. 작업 표시줄에서 창을 찾아 주세요.")
        return
    if platform.system() == "Windows":
        try:  # 고해상도 화면에서 글자가 흐릿하지 않게
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root, minimized="--minimized" in sys.argv)
    root.mainloop()
    lock.close()


if __name__ == "__main__":
    main()
