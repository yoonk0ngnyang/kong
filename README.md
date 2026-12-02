# 📂 다운로드 폴더 자동 정리기

다운로드 폴더에 쌓인 파일을 **확장자별 폴더**(이미지, 문서, 압축파일, 설치파일, 동영상 …)로 자동 정리합니다.
Python 3.8 이상만 있으면 되고, 추가 설치는 필요 없습니다. (Windows / macOS / Linux)

## 사용법

```bash
python download_organizer.py --dry-run   # 미리 보기 (실제로 옮기지 않음)
python download_organizer.py             # 한 번 정리
python download_organizer.py --watch     # 켜 두면 새 파일이 생길 때마다 자동 정리
python download_organizer.py --undo      # 마지막 정리 되돌리기
python download_organizer.py --stats     # 카테고리별 개수만 보기
```

| 옵션 | 설명 |
|---|---|
| `--source PATH` | 정리할 폴더 (기본: `~/Downloads`) |
| `--date %Y-%m` | 날짜별 하위 폴더로 정리 (예: `이미지/2026-12/`) |
| `--dirs` | 하위 폴더도 `폴더/` 로 이동 |
| `--init-config` | `~/.download_organizer/config.json` 생성 → 카테고리/확장자 직접 수정 |

## 안전 장치
- 다운로드 중인 파일(`.crdownload`, `.part`, `.tmp` …)과 **10초 이내에 수정된 파일**은 건너뜁니다.
- 같은 이름의 파일이 있으면 덮어쓰지 않고 `파일 (1).jpg` 처럼 이름을 바꿉니다.
- 숨김 파일, 이미 정리된 카테고리 폴더는 건드리지 않습니다.
- 정리 기록이 `~/.download_organizer/history.json` 에 남아 `--undo` 로 되돌릴 수 있습니다.

## 컴퓨터 켤 때 자동 실행
- **Windows**: `Win+R` → `shell:startup` → 바로가기 생성, 대상: `pythonw C:\경로\download_organizer.py --watch`
- **macOS / Linux**: `crontab -e` 에 추가
  ```
  @reboot /usr/bin/python3 /경로/download_organizer.py --watch
  ```
  또는 감시 대신 10분마다 한 번씩 정리:
  ```
  */10 * * * * /usr/bin/python3 /경로/download_organizer.py
  ```
