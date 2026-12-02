#!/usr/bin/env python3
"""다운로드 폴더 자동 정리기 (Download Organizer)

다운로드 폴더의 파일을 확장자별 카테고리 폴더로 옮겨 줍니다.
표준 라이브러리만 사용하므로 Python 3.8+ 만 있으면 Windows / macOS / Linux 어디서든 동작합니다.

사용 예:
    python download_organizer.py                 # 한 번 정리
    python download_organizer.py --dry-run       # 무엇이 옮겨질지 미리 보기
    python download_organizer.py --watch         # 계속 감시하며 새 파일 자동 정리
    python download_organizer.py --undo          # 마지막 정리 되돌리기
    python download_organizer.py --init-config   # 설정 파일 생성 후 직접 수정
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

APP_DIR = Path.home() / ".download_organizer"
CONFIG_PATH = APP_DIR / "config.json"
HISTORY_PATH = APP_DIR / "history.json"

DEFAULT_CATEGORIES: dict[str, list[str]] = {
    "이미지": ["jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "heic", "heif", "tiff", "ico", "raw"],
    "문서": ["pdf", "doc", "docx", "hwp", "hwpx", "txt", "rtf", "odt", "md", "pages", "epub"],
    "스프레드시트": ["xls", "xlsx", "csv", "tsv", "ods", "numbers"],
    "프레젠테이션": ["ppt", "pptx", "key", "odp"],
    "압축파일": ["zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz", "alz", "egg"],
    "설치파일": ["exe", "msi", "dmg", "pkg", "deb", "rpm", "appimage", "apk"],
    "동영상": ["mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v"],
    "음악": ["mp3", "wav", "flac", "aac", "ogg", "m4a", "wma"],
    "코드": ["py", "js", "ts", "html", "css", "json", "xml", "yml", "yaml", "java", "c", "cpp", "h", "sh", "ipynb", "sql"],
    "폰트": ["ttf", "otf", "woff", "woff2"],
    "디스크이미지": ["iso", "img"],
    "토렌트": ["torrent"],
}

DEFAULT_CONFIG = {
    "source": str(Path.home() / "Downloads"),
    # 카테고리 폴더를 만들 위치. 비워 두면 source 안에 만듭니다.
    "destination": "",
    # 날짜별 하위 폴더 (예: 이미지/2026-12). "" 이면 사용 안 함.
    "date_subfolder": "",
    "other_folder": "기타",
    # 폴더(디렉터리)도 "폴더" 카테고리로 옮길지
    "move_directories": False,
    # 이 시간(초) 이내에 수정된 파일은 아직 다운로드 중일 수 있으므로 건너뜀
    "min_age_seconds": 10,
    "watch_interval_seconds": 5,
    "ignore_extensions": ["crdownload", "part", "partial", "download", "tmp", "opdownload", "!ut"],
    "ignore_names": ["desktop.ini", ".DS_Store", "Thumbs.db", ".localized"],
    "categories": DEFAULT_CATEGORIES,
}


# ---------------------------------------------------------------- config ----

def load_config(path: Path) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if path.exists():
        with path.open(encoding="utf-8") as f:
            user = json.load(f)
        cfg.update(user)
    return cfg


def write_default_config(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        print(f"설정 파일이 이미 있습니다: {path}")
        return
    with path.open("w", encoding="utf-8") as f:
        json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
    print(f"설정 파일을 만들었습니다: {path}")


# ----------------------------------------------------------------- logic ----

def build_ext_map(categories: dict[str, list[str]]) -> dict[str, str]:
    ext_map: dict[str, str] = {}
    for category, exts in categories.items():
        for ext in exts:
            ext_map[ext.lower().lstrip(".")] = category
    return ext_map


def extension_of(path: Path) -> str:
    name = path.name.lower()
    # .tar.gz 같은 이중 확장자 처리
    for double in ("tar.gz", "tar.bz2", "tar.xz"):
        if name.endswith("." + double):
            return "tar"
    return path.suffix.lower().lstrip(".")


def unique_target(target: Path) -> Path:
    """같은 이름이 있으면 'name (1).ext', 'name (2).ext' ... 로 바꿔 덮어쓰기를 막습니다."""
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    if target.is_dir():
        stem, suffix = target.name, ""
    i = 1
    while True:
        candidate = target.with_name(f"{stem} ({i}){suffix}")
        if not candidate.exists():
            return candidate
        i += 1


def plan_moves(cfg: dict) -> list[tuple[Path, Path]]:
    source = Path(cfg["source"]).expanduser()
    dest_root = Path(cfg["destination"]).expanduser() if cfg.get("destination") else source
    if not source.is_dir():
        raise SystemExit(f"정리할 폴더를 찾을 수 없습니다: {source}")

    categories: dict[str, list[str]] = cfg["categories"]
    ext_map = build_ext_map(categories)
    managed_dirs = set(categories) | {cfg["other_folder"], "폴더"}
    ignore_exts = {e.lower().lstrip(".") for e in cfg["ignore_extensions"]}
    ignore_names = set(cfg["ignore_names"])
    min_age = float(cfg["min_age_seconds"])
    now = time.time()

    moves: list[tuple[Path, Path]] = []
    for entry in sorted(source.iterdir()):
        name = entry.name
        if name in ignore_names or name.startswith("."):
            continue
        if entry.is_symlink():
            continue
        if entry.is_dir():
            if name in managed_dirs or not cfg.get("move_directories"):
                continue
            category = "폴더"
        else:
            ext = extension_of(entry)
            if ext in ignore_exts:
                continue
            try:
                if now - entry.stat().st_mtime < min_age:
                    continue  # 아직 다운로드 중일 수 있음
            except OSError:
                continue
            category = ext_map.get(ext, cfg["other_folder"])

        target_dir = dest_root / category
        if cfg.get("date_subfolder"):
            mtime = datetime.fromtimestamp(entry.stat().st_mtime)
            target_dir = target_dir / mtime.strftime(cfg["date_subfolder"])
        moves.append((entry, target_dir / name))
    return moves


def load_history() -> list[dict]:
    if HISTORY_PATH.exists():
        try:
            return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
    return []


def save_history(history: list[dict]) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(history[-50:], ensure_ascii=False, indent=2), encoding="utf-8")


def organize(cfg: dict, dry_run: bool = False, quiet: bool = False) -> int:
    moves = plan_moves(cfg)
    dest_root = Path(cfg["destination"] or cfg["source"]).expanduser()
    done: list[dict] = []
    for src, dst in moves:
        if dry_run:
            print(f"[미리보기] {src.name}  →  {dst.parent}")
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            final = unique_target(dst)
            shutil.move(str(src), str(final))
        except (OSError, shutil.Error) as e:
            print(f"[건너뜀] {src.name}: {e}", file=sys.stderr)
            continue
        done.append({"from": str(src), "to": str(final)})
        try:
            shown = final.relative_to(dest_root)
        except ValueError:
            shown = final
        print(f"{datetime.now():%H:%M:%S}  {src.name}  →  {shown}")
    if done:
        history = load_history()
        history.append({"time": datetime.now().isoformat(timespec="seconds"), "moves": done})
        save_history(history)
    if not quiet and not moves:
        print("정리할 파일이 없습니다. ✨")
    elif not dry_run and done and not quiet:
        print(f"\n총 {len(done)}개 항목을 정리했습니다. (되돌리기: --undo)")
    return len(done)


def undo_last() -> None:
    history = load_history()
    if not history:
        print("되돌릴 기록이 없습니다.")
        return
    last = history.pop()
    restored = 0
    for move in reversed(last["moves"]):
        src, dst = Path(move["to"]), Path(move["from"])
        if not src.exists():
            print(f"[없음] {src}")
            continue
        final = unique_target(dst)
        try:
            shutil.move(str(src), str(final))
            restored += 1
            # 비어 버린 카테고리 폴더 정리
            for parent in (src.parent, src.parent.parent):
                try:
                    parent.rmdir()
                except OSError:
                    break
        except (OSError, shutil.Error) as e:
            print(f"[실패] {src}: {e}", file=sys.stderr)
    save_history(history)
    print(f"{last['time']} 정리에서 {restored}개 항목을 원래 위치로 되돌렸습니다.")


def watch(cfg: dict) -> None:
    interval = max(1.0, float(cfg["watch_interval_seconds"]))
    print(f"👀 {cfg['source']} 감시 중... ({interval:g}초 간격, Ctrl+C 로 종료)")
    try:
        while True:
            organize(cfg, quiet=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n감시를 종료합니다.")


def show_stats(cfg: dict) -> None:
    moves = plan_moves(cfg)
    counts: dict[str, int] = {}
    for _, dst in moves:
        rel = dst.parent
        while rel.parent.name and rel.name not in cfg["categories"] and rel.name not in (cfg["other_folder"], "폴더"):
            rel = rel.parent
        counts[rel.name] = counts.get(rel.name, 0) + 1
    if not counts:
        print("정리할 파일이 없습니다. ✨")
        return
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {k:<10} {v:>4}개")
    print(f"  {'합계':<10} {sum(counts.values()):>4}개")


# ------------------------------------------------------------------- cli ----

def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    p = argparse.ArgumentParser(description="다운로드 폴더를 확장자별로 자동 정리합니다.")
    p.add_argument("--source", help="정리할 폴더 (기본: ~/Downloads)")
    p.add_argument("--config", type=Path, default=CONFIG_PATH, help=f"설정 파일 경로 (기본: {CONFIG_PATH})")
    p.add_argument("-n", "--dry-run", action="store_true", help="실제로 옮기지 않고 미리 보기")
    p.add_argument("-w", "--watch", action="store_true", help="계속 감시하며 새 파일을 자동 정리")
    p.add_argument("--stats", action="store_true", help="카테고리별로 몇 개가 정리될지 표시")
    p.add_argument("--undo", action="store_true", help="마지막 정리를 되돌리기")
    p.add_argument("--init-config", action="store_true", help="기본 설정 파일 생성")
    p.add_argument("--date", metavar="FORMAT", help="날짜별 하위 폴더 사용 (예: %%Y-%%m)")
    p.add_argument("--dirs", action="store_true", help="폴더도 '폴더' 카테고리로 이동")
    args = p.parse_args(argv)

    if args.init_config:
        write_default_config(args.config)
        return
    if args.undo:
        undo_last()
        return

    cfg = load_config(args.config)
    if args.source:
        cfg["source"] = args.source
    if args.date:
        cfg["date_subfolder"] = args.date
    if args.dirs:
        cfg["move_directories"] = True

    if args.stats:
        show_stats(cfg)
    elif args.watch:
        organize(cfg)
        watch(cfg)
    else:
        organize(cfg, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
