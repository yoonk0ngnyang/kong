#!/usr/bin/env python3
"""업무 알림이 (Work Reminder)

날짜/요일/매월 규칙으로 업무를 등록해 두면, 주말과 공휴일을 뺀 **영업일**에만
지정한 시각에 데스크톱 알림을 띄워 줍니다.
표준 라이브러리만 사용하므로 Python 3.8+ 만 있으면 Windows / macOS / Linux 어디서든 동작합니다.

사용 예:
    python work_reminder.py add "부가세 신고" --date 2026-12-24
    python work_reminder.py add "주간 보고" --weekday 월 --time 09:30
    python work_reminder.py add "급여 정산" --monthly 25          # 25일이 휴일이면 직전 영업일
    python work_reminder.py add "메일 확인" --daily --time 08:50   # 모든 영업일
    python work_reminder.py                    # 오늘 할 업무 보기
    python work_reminder.py week               # 이번 주 업무
    python work_reminder.py run                # 켜 두면 시각에 맞춰 알림
"""
from __future__ import annotations

import argparse
import base64
import calendar
import json
import platform
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

APP_DIR = Path.home() / ".work_reminder"
TASKS_PATH = APP_DIR / "tasks.json"
SENT_PATH = APP_DIR / "sent.json"

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

# ── 대한민국 관공서 공휴일 (대체공휴일·선거일 포함) ─────────────────────────────
# 출처: 우주항공청 월력요항, 인사혁신처 「관공서의 공휴일에 관한 규정」
# 2026년부터 노동절(5/1)·제헌절(7/17)이 공휴일로 지정됨.
# 표에 없는 해나 회사 휴무일은 `holiday add` 로 직접 추가하세요.
KR_HOLIDAYS: dict[str, str] = {
    # 2026
    "2026-01-01": "신정",
    "2026-02-16": "설날 연휴", "2026-02-17": "설날", "2026-02-18": "설날 연휴",
    "2026-03-01": "삼일절", "2026-03-02": "대체공휴일(삼일절)",
    "2026-05-01": "노동절",
    "2026-05-05": "어린이날",
    "2026-05-24": "부처님오신날", "2026-05-25": "대체공휴일(부처님오신날)",
    "2026-06-03": "전국동시지방선거",
    "2026-06-06": "현충일",
    "2026-07-17": "제헌절",
    "2026-08-15": "광복절", "2026-08-17": "대체공휴일(광복절)",
    "2026-09-24": "추석 연휴", "2026-09-25": "추석", "2026-09-26": "추석 연휴",
    "2026-10-03": "개천절", "2026-10-05": "대체공휴일(개천절)",
    "2026-10-09": "한글날",
    "2026-12-25": "성탄절",
    # 2027
    "2027-01-01": "신정",
    "2027-02-06": "설날 연휴", "2027-02-07": "설날", "2027-02-08": "설날 연휴",
    "2027-02-09": "대체공휴일(설날)",
    "2027-03-01": "삼일절",
    "2027-05-01": "노동절", "2027-05-03": "대체공휴일(노동절)",
    "2027-05-05": "어린이날",
    "2027-05-13": "부처님오신날",
    "2027-06-06": "현충일",
    "2027-07-17": "제헌절", "2027-07-19": "대체공휴일(제헌절)",
    "2027-08-15": "광복절", "2027-08-16": "대체공휴일(광복절)",
    "2027-09-14": "추석 연휴", "2027-09-15": "추석", "2027-09-16": "추석 연휴",
    "2027-10-03": "개천절", "2027-10-04": "대체공휴일(개천절)",
    "2027-10-09": "한글날", "2027-10-11": "대체공휴일(한글날)",
    "2027-12-25": "성탄절", "2027-12-27": "대체공휴일(성탄절)",
}
KNOWN_YEARS = {int(k[:4]) for k in KR_HOLIDAYS}

SHIFT_LABEL = {"before": "직전 영업일로", "after": "다음 영업일로", "skip": "건너뜀"}


# ── 저장소 ────────────────────────────────────────────────────────────────
def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except json.JSONDecodeError:
        print(f"⚠ {path} 파일이 손상되어 읽지 못했습니다.", file=sys.stderr)
        return default


def save_json(path: Path, data) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_store() -> dict:
    store = load_json(TASKS_PATH, {})
    store.setdefault("next_id", 1)
    store.setdefault("tasks", [])
    store.setdefault("holidays", {})   # 회사 휴무일 등 사용자 추가 휴일
    store.setdefault("workdays", {})   # 공휴일이지만 출근하는 날 (예: 회사 지정 근무일)
    return store


# ── 영업일 계산 ───────────────────────────────────────────────────────────
def holiday_name(d: date, store: dict) -> str | None:
    key = d.isoformat()
    if key in store["workdays"]:
        return None
    if key in store["holidays"]:
        return store["holidays"][key]
    if key in KR_HOLIDAYS:
        return KR_HOLIDAYS[key]
    if d.weekday() >= 5:
        return f"{WEEKDAYS[d.weekday()]}요일"
    return None


def is_business_day(d: date, store: dict) -> bool:
    return holiday_name(d, store) is None


def shift_date(d: date, how: str, store: dict) -> date | None:
    """휴일이면 규칙(before/after/skip)에 따라 옮긴 날짜를 돌려줌."""
    if is_business_day(d, store):
        return d
    if how == "skip":
        return None
    step = -1 if how == "before" else 1
    for _ in range(30):
        d += timedelta(days=step)
        if is_business_day(d, store):
            return d
    return None


def month_day(year: int, month: int, day: int) -> date:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, last if day == -1 or day > last else day)


def raw_dates_near(task: dict, target: date) -> list[date]:
    """target 전후 기간에서 규칙상 '원래' 날짜들(휴일 보정 전)."""
    kind = task["type"]
    lo, hi = target - timedelta(days=20), target + timedelta(days=20)
    if kind == "once":
        return [date.fromisoformat(s) for s in task["dates"]
                if lo <= date.fromisoformat(s) <= hi]
    if kind == "daily":
        return [target]
    if kind == "weekly":
        out, d = [], lo
        while d <= hi:
            if d.weekday() in task["weekdays"]:
                out.append(d)
            d += timedelta(days=1)
        return out
    if kind == "monthly":
        out = []
        for offset in (-1, 0, 1):
            y, m = target.year, target.month + offset
            if m == 0:
                y, m = y - 1, 12
            elif m == 13:
                y, m = y + 1, 1
            for day in task["days"]:
                out.append(month_day(y, m, day))
        return out
    return []


def task_on(task: dict, target: date, store: dict) -> bool:
    if not task.get("active", True):
        return False
    if task.get("start") and target < date.fromisoformat(task["start"]):
        return False
    if task.get("end") and target > date.fromisoformat(task["end"]):
        return False
    if task["type"] == "daily":
        return is_business_day(target, store)
    return any(shift_date(d, task.get("shift", "before"), store) == target
               for d in raw_dates_near(task, target))


def tasks_on(target: date, store: dict) -> list[dict]:
    found = [t for t in store["tasks"] if task_on(t, target, store)]
    return sorted(found, key=lambda t: (t.get("time", "09:00"), t["id"]))


# ── 표시 ─────────────────────────────────────────────────────────────────
def fmt_date(d: date) -> str:
    return f"{d.month}/{d.day}({WEEKDAYS[d.weekday()]})"


def describe(task: dict) -> str:
    kind = task["type"]
    if kind == "once":
        rule = "지정일 " + ", ".join(task["dates"])
    elif kind == "daily":
        rule = "매 영업일"
    elif kind == "weekly":
        rule = "매주 " + ",".join(WEEKDAYS[i] for i in task["weekdays"])
    else:
        rule = "매월 " + ",".join("말일" if x == -1 else f"{x}일" for x in task["days"])
    if kind != "daily":
        rule += f" · 휴일이면 {SHIFT_LABEL[task.get('shift', 'before')]}"
    if task.get("start") or task.get("end"):
        rule += f" · 기간 {task.get('start') or '…'} ~ {task.get('end') or '…'}"
    if not task.get("active", True):
        rule += " · [일시정지]"
    return rule


def print_day(d: date, store: dict, header: bool = True) -> None:
    name = holiday_name(d, store)
    items = tasks_on(d, store)
    if header:
        label = f"{d.isoformat()} {WEEKDAYS[d.weekday()]}요일"
        print(f"📅 {label}" + (f"  — 🏖 {name} (쉬는 날)" if name else ""))
    if name:
        return
    if not items:
        print("   할 업무가 없습니다.")
        return
    done = done_ids(d)
    for t in items:
        mark = "✅" if t["id"] in done else "⬜"
        memo = f"  ({t['memo']})" if t.get("memo") else ""
        print(f"   {mark} {t.get('time', '09:00')}  #{t['id']} {t['title']}{memo}")


def warn_unknown_year(d: date) -> None:
    if d.year not in KNOWN_YEARS:
        print(f"⚠ {d.year}년 공휴일 정보가 내장되어 있지 않습니다. 주말만 제외됩니다. "
              f"`holiday add` 로 공휴일을 추가하세요.", file=sys.stderr)


# ── 알림 ─────────────────────────────────────────────────────────────────
def _xml_escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def _notify_windows(title: str, body: str) -> bool:
    ps = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast scenario="reminder"><visual><binding template="ToastGeneric"><text>{_xml_escape(title).replace("'", "''")}</text><text>{_xml_escape(body).replace("'", "''")}</text></binding></visual><actions><action content="확인" arguments="dismiss" activationType="system"/></actions></toast>')
$app = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""
    encoded = base64.b64encode(ps.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                           capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _notify_mac(title: str, body: str) -> bool:
    def q(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    script = f"display notification {q(body)} with title {q(title)} sound name \"Glass\""
    try:
        return subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _notify_linux(title: str, body: str) -> bool:
    if not shutil.which("notify-send"):
        return False
    try:
        return subprocess.run(["notify-send", "-u", "critical", "-a", "업무 알림이", title, body],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _popup(title: str, body: str) -> bool:
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        messagebox.showinfo(title, body, parent=root)
        root.destroy()
        return True
    except Exception:
        return False


def system_notify(title: str, body: str) -> bool:
    """운영체제 알림만 띄움 (팝업 창 없이). 성공하면 True."""
    func = {"Windows": _notify_windows, "Darwin": _notify_mac}.get(platform.system(), _notify_linux)
    return func(title, body)


def notify(title: str, body: str, popup: bool = False) -> None:
    print(f"\a🔔 [{datetime.now():%H:%M}] {title}\n   {body}")
    if popup and _popup(title, body):
        return
    if not system_notify(title, body) and not popup:
        _popup(title, body)


# ── 명령 ─────────────────────────────────────────────────────────────────
def parse_date(s: str) -> date:
    s = s.strip()
    if s in ("오늘", "today"):
        return date.today()
    if s in ("내일", "tomorrow"):
        return date.today() + timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    for sep in ("-", "/", "."):  # 연도 생략 → 올해(이미 지났으면 내년)
        parts = s.split(sep)
        if len(parts) == 2 and all(p.isdigit() for p in parts):
            y = date.today().year
            for year in (y, y + 1):
                try:
                    d = date(year, int(parts[0]), int(parts[1]))
                except ValueError:  # 2/29 처럼 올해 없는 날
                    continue
                if d >= date.today():
                    return d
    raise argparse.ArgumentTypeError(f"날짜 형식을 알 수 없습니다: {s} (예: 2026-12-24, 12/24)")


def parse_weekdays(s: str) -> list[int]:
    out = []
    eng = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    for part in s.replace(" ", "").replace("요일", "").split(","):
        if part in WEEKDAYS:
            out.append(WEEKDAYS.index(part))
        elif part[:3].lower() in eng:
            out.append(eng.index(part[:3].lower()))
        else:
            raise SystemExit(f"요일을 알 수 없습니다: {part} (예: 월,수,금)")
    return sorted(set(out))


def parse_month_days(s: str) -> list[int]:
    out = []
    for part in s.replace(" ", "").replace("일", "").split(","):
        if part in ("말", "말일", "-1", "last"):
            out.append(-1)
        elif part.isdigit() and 1 <= int(part) <= 31:
            out.append(int(part))
        else:
            raise SystemExit(f"날짜를 알 수 없습니다: {part} (예: 10,25 또는 말)")
    return sorted(set(out))


def parse_time(s: str) -> str:
    try:
        return datetime.strptime(s.strip(), "%H:%M").strftime("%H:%M")
    except ValueError:
        raise SystemExit(f"시각 형식은 HH:MM 입니다: {s}")


def find_task(store: dict, task_id: int) -> dict:
    for t in store["tasks"]:
        if t["id"] == task_id:
            return t
    raise SystemExit(f"#{task_id} 업무가 없습니다. `list` 로 번호를 확인하세요.")


def cmd_add(a, store) -> None:
    kinds = [bool(a.date), bool(a.weekday), bool(a.monthly), a.daily]
    if sum(kinds) != 1:
        raise SystemExit("--date / --weekday / --monthly / --daily 중 하나만 지정하세요.")
    task = {"id": store["next_id"], "title": a.title, "time": parse_time(a.time),
            "active": True, "created": date.today().isoformat()}
    if a.memo:
        task["memo"] = a.memo
    if a.date:
        dates = sorted({parse_date(x) for x in a.date.split(",")})
        task.update(type="once", dates=[d.isoformat() for d in dates])
    elif a.weekday:
        task.update(type="weekly", weekdays=parse_weekdays(a.weekday))
    elif a.monthly:
        task.update(type="monthly", days=parse_month_days(a.monthly))
    else:
        task.update(type="daily")
    if task["type"] != "daily":
        task["shift"] = a.shift or ("skip" if task["type"] == "weekly" else "before")
    if a.start:
        task["start"] = parse_date(a.start).isoformat()
    if a.end:
        task["end"] = parse_date(a.end).isoformat()

    store["tasks"].append(task)
    store["next_id"] += 1
    save_json(TASKS_PATH, store)
    print(f"➕ #{task['id']} '{task['title']}' 등록 — {describe(task)}, {task['time']} 알림")

    upcoming = next_dates(task, store)
    if upcoming:
        print("   다음 알림일: " + ", ".join(fmt_date(x) for x in upcoming))
    else:
        print("   ⚠ 앞으로 알림이 울릴 영업일이 없습니다.")
    if task["type"] == "once":
        for s in task["dates"]:
            d = date.fromisoformat(s)
            warn_unknown_year(d)
            if not is_business_day(d, store):
                moved = shift_date(d, task["shift"], store)
                print(f"   ℹ {fmt_date(d)} 은(는) {holiday_name(d, store)} → "
                      + (f"{fmt_date(moved)} 에 알림" if moved else "알림 없음"))


def cmd_list(a, store) -> None:
    if not store["tasks"]:
        print("등록된 업무가 없습니다. 예) python work_reminder.py add \"주간 보고\" --weekday 월")
        return
    for t in sorted(store["tasks"], key=lambda t: t["id"]):
        memo = f"  ({t['memo']})" if t.get("memo") else ""
        print(f"#{t['id']:<3} {t.get('time', '09:00')}  {t['title']}{memo}\n      {describe(t)}")


def cmd_remove(a, store) -> None:
    t = find_task(store, a.id)
    store["tasks"].remove(t)
    save_json(TASKS_PATH, store)
    print(f"🗑 #{t['id']} '{t['title']}' 삭제")


def cmd_pause(a, store, active: bool) -> None:
    t = find_task(store, a.id)
    t["active"] = active
    save_json(TASKS_PATH, store)
    print(f"{'▶ 재개' if active else '⏸ 일시정지'}: #{t['id']} '{t['title']}'")


def done_ids(d: date) -> set[int]:
    return set(load_json(SENT_PATH, {}).get("done", {}).get(d.isoformat(), []))


def set_done(task_id: int, d: date, done: bool = True) -> None:
    sent = load_json(SENT_PATH, {})
    key = d.isoformat()
    lst = sent.setdefault("done", {}).setdefault(key, [])
    if done and task_id not in lst:
        lst.append(task_id)
        notified = sent.setdefault("sent", {}).setdefault(key, [])
        if task_id not in notified:
            notified.append(task_id)  # 완료한 업무는 그날 더 알리지 않음
    elif not done and task_id in lst:
        lst.remove(task_id)
    save_json(SENT_PATH, sent)


def next_dates(task: dict, store: dict, count: int = 5, start: date | None = None) -> list[date]:
    out, d = [], start or date.today()
    for _ in range(400):
        if task_on(task, d, store):
            out.append(d)
            if len(out) == count:
                break
        d += timedelta(days=1)
    return out


def cmd_done(a, store) -> None:
    t = find_task(store, a.id)
    if not task_on(t, date.today(), store):
        raise SystemExit(f"#{t['id']} '{t['title']}' 은(는) 오늘 할 업무가 아닙니다.")
    set_done(t["id"], date.today())
    print(f"✅ 오늘 '{t['title']}' 완료 처리")


def cmd_today(a, store) -> None:
    d = parse_date(a.date) if getattr(a, "date", None) else date.today()
    warn_unknown_year(d)
    print_day(d, store)
    if not is_business_day(d, store):
        nxt = shift_date(d, "after", store)
        if nxt:
            print(f"\n다음 영업일 {fmt_date(nxt)}:")
            print_day(nxt, store, header=False)


def cmd_week(a, store) -> None:
    today = date.today()
    start = today - timedelta(days=today.weekday())
    if a.next:
        start += timedelta(days=7)
    for i in range(7):
        d = start + timedelta(days=i)
        if d.weekday() >= 5 and not tasks_on(d, store):
            continue
        print_day(d, store)
    warn_unknown_year(start)


def cmd_month(a, store) -> None:
    today = date.today()
    y, m = today.year, today.month
    if a.ym:
        y, m = (int(x) for x in a.ym.replace("/", "-").split("-"))
    warn_unknown_year(date(y, m, 1))
    print(f"🗓 {y}년 {m}월 업무")
    for day in range(1, calendar.monthrange(y, m)[1] + 1):
        d = date(y, m, day)
        name = holiday_name(d, store)
        items = tasks_on(d, store)
        if name and d.weekday() < 5:
            print(f"  {fmt_date(d):<9} 🏖 {name}")
        elif items:
            print(f"  {fmt_date(d):<9} " + " / ".join(f"{t['time']} {t['title']}" for t in items))


def cmd_holiday(a, store) -> None:
    if a.action == "list":
        year = int(a.year) if a.year else date.today().year
        print(f"🏖 {year}년 휴일 (주말 제외)")
        merged = {**{k: v for k, v in KR_HOLIDAYS.items()}, **store["holidays"]}
        for k in sorted(merged):
            if k.startswith(str(year)) and k not in store["workdays"]:
                tag = " [사용자 추가]" if k in store["holidays"] else ""
                print(f"  {fmt_date(date.fromisoformat(k)):<9} {merged[k]}{tag}")
        for k in sorted(store["workdays"]):
            if k.startswith(str(year)):
                print(f"  {fmt_date(date.fromisoformat(k)):<9} 💼 근무일로 지정: {store['workdays'][k]}")
        if year not in KNOWN_YEARS:
            print(f"  ⚠ {year}년 공휴일은 내장되어 있지 않습니다.")
        return
    if not a.date:
        raise SystemExit("날짜를 지정하세요. 예) holiday add 2026-12-31 \"회사 창립기념일\"")
    d = parse_date(a.date).isoformat()
    if a.action == "add":
        store["holidays"][d] = a.name or "회사 휴무일"
        store["workdays"].pop(d, None)
        print(f"🏖 {d} 휴일 추가: {store['holidays'][d]}")
    elif a.action == "work":
        store["workdays"][d] = a.name or "출근일"
        store["holidays"].pop(d, None)
        print(f"💼 {d} 근무일로 지정 (공휴일이어도 알림이 옵니다)")
    elif a.action == "remove":
        removed = store["holidays"].pop(d, None) or store["workdays"].pop(d, None)
        print(f"↩ {d} 사용자 설정 삭제" if removed else f"{d} 에 사용자 설정이 없습니다.")
    save_json(TASKS_PATH, store)


def due_now(store: dict, sent: dict, now: datetime) -> list[dict]:
    key = now.date().isoformat()
    already = set(sent.get("sent", {}).get(key, []))
    hhmm = now.strftime("%H:%M")
    return [t for t in tasks_on(now.date(), store)
            if t["id"] not in already and t.get("time", "09:00") <= hhmm]


def send_due(store: dict, popup: bool, now: datetime | None = None, notifier=None) -> int:
    """시각이 된 오늘 업무를 알림. notifier(title, body, items) 를 주면 그걸로 알림 (GUI 용)."""
    now = now or datetime.now()
    sent = load_json(SENT_PATH, {})
    key = now.date().isoformat()
    items = due_now(store, sent, now)
    if not items:
        return 0
    if len(items) == 1:
        t = items[0]
        title = f"📌 오늘의 업무: {t['title']}"
        body = t.get("memo") or f"{fmt_date(now.date())} {t['time']} 업무입니다."
    else:
        title = f"📌 오늘의 업무 {len(items)}건"
        body = "\n".join(f"• {t['time']} {t['title']}" for t in items)
    if notifier:
        notifier(title, body, items)
    else:
        notify(title, body, popup)
    sent.setdefault("sent", {}).setdefault(key, []).extend(t["id"] for t in items)
    cutoff = (now.date() - timedelta(days=60)).isoformat()   # 오래된 기록 정리
    for section in ("sent", "done"):
        sent[section] = {k: v for k, v in sent.get(section, {}).items() if k >= cutoff}
    save_json(SENT_PATH, sent)
    return len(items)


def cmd_check(a, store) -> None:
    """지금까지 시각이 된 오늘 업무를 한 번 알리고 종료 (작업 스케줄러/cron 용)."""
    if send_due(store, a.popup) == 0:
        print("지금 알릴 업무가 없습니다.")


def cmd_run(a, store) -> None:
    print(f"⏰ 업무 알림이 실행 중 (Ctrl+C 로 종료) — 데이터: {APP_DIR}")
    warn_unknown_year(date.today())
    print_day(date.today(), store)
    while True:
        try:
            send_due(load_store(), a.popup)  # 다른 창에서 추가한 업무도 반영
        except Exception as e:  # 알림 실패로 프로그램이 죽지 않도록
            print(f"⚠ 알림 오류: {e}", file=sys.stderr)
        try:
            time.sleep(a.interval)
        except KeyboardInterrupt:
            print("\n종료합니다.")
            return


def cmd_test(a, store) -> None:
    notify("🔔 업무 알림이 테스트", "알림이 이렇게 표시됩니다.", a.popup)


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass

    p = argparse.ArgumentParser(description="주말·공휴일을 뺀 영업일에 오늘 할 업무를 알려 줍니다.")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("add", help="업무 등록")
    s.add_argument("title", help="업무 이름")
    s.add_argument("--date", help="특정 날짜 (여러 개는 쉼표: 2026-12-10,2026-12-24 / 12/24 / 내일)")
    s.add_argument("--weekday", help="매주 요일 (예: 월 / 월,수,금)")
    s.add_argument("--monthly", help="매월 날짜 (예: 25 / 10,25 / 말)")
    s.add_argument("--daily", action="store_true", help="모든 영업일")
    s.add_argument("--time", default="09:00", help="알림 시각 HH:MM (기본 09:00)")
    s.add_argument("--shift", choices=["before", "after", "skip"],
                   help="날짜가 휴일일 때: before=직전 영업일, after=다음 영업일, skip=건너뜀 "
                        "(기본: 지정일·매월은 before, 매주는 skip)")
    s.add_argument("--start", help="이 날짜부터 적용")
    s.add_argument("--end", help="이 날짜까지 적용")
    s.add_argument("--memo", help="알림에 함께 표시할 메모")

    sub.add_parser("list", help="등록된 업무 전체")
    for name, h in (("remove", "업무 삭제"), ("pause", "업무 일시정지"), ("resume", "업무 다시 켜기"),
                    ("done", "오늘 업무 완료 표시")):
        s = sub.add_parser(name, help=h)
        s.add_argument("id", type=int, help="업무 번호 (list 에서 확인)")

    s = sub.add_parser("today", help="오늘(또는 지정일) 할 업무 (기본 명령)")
    s.add_argument("date", nargs="?", help="다른 날짜 보기 (예: 2026-12-24, 내일)")
    s = sub.add_parser("week", help="이번 주 업무")
    s.add_argument("--next", action="store_true", help="다음 주")
    s = sub.add_parser("month", help="한 달 업무 + 휴일")
    s.add_argument("ym", nargs="?", help="연-월 (예: 2027-01)")

    s = sub.add_parser("holiday", help="휴일 보기/추가 (회사 휴무일, 출근하는 공휴일 등)")
    s.add_argument("action", choices=["list", "add", "remove", "work"],
                   help="list=보기, add=휴일 추가, work=근무일로 지정, remove=사용자 설정 삭제")
    s.add_argument("date", nargs="?", help="날짜 (list 일 때는 연도)")
    s.add_argument("name", nargs="?", help="이름 (예: 회사 창립기념일)")

    for name, h in (("run", "켜 두면 시각에 맞춰 알림 (상시 실행)"),
                    ("check", "알릴 업무를 한 번만 확인 (작업 스케줄러/cron 용)"),
                    ("test", "알림 테스트")):
        s = sub.add_parser(name, help=h)
        s.add_argument("--popup", action="store_true", help="알림 대신 확인 버튼이 있는 팝업 창")
        if name == "run":
            s.add_argument("--interval", type=int, default=30, help="확인 간격(초, 기본 30)")

    a = p.parse_args(argv)
    if a.cmd == "holiday" and a.action == "list":
        a.year = a.date
    store = load_store()
    handlers = {
        "add": cmd_add, "list": cmd_list, "remove": cmd_remove, "done": cmd_done,
        "pause": lambda a, s: cmd_pause(a, s, False), "resume": lambda a, s: cmd_pause(a, s, True),
        "today": cmd_today, "week": cmd_week, "month": cmd_month, "holiday": cmd_holiday,
        "run": cmd_run, "check": cmd_check, "test": cmd_test,
    }
    handlers.get(a.cmd or "today", cmd_today)(a, store)


if __name__ == "__main__":
    main()
