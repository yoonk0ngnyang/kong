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

---

# 🔔 업무 알림이

날짜·요일·매월 규칙으로 업무를 등록해 두면 **주말과 공휴일을 뺀 영업일**에만 정해 둔 시각에 데스크톱 알림을 띄웁니다.
2026~2027년 공휴일이 들어 있습니다. 대체공휴일, 지방선거일, 새로 공휴일이 된 노동절·제헌절도 포함됩니다.
마찬가지로 Python 3.8 이상만 있으면 되고 추가 설치는 필요 없습니다.

## 🖥 GUI(창) 버전 — 추천

- **Windows**: `WorkReminder.exe` 를 더블클릭하면 바로 실행됩니다 (Python 설치 필요 없음).
  exe 는 GitHub 저장소의 **Actions → Windows exe 빌드 → Artifacts** 에서 받을 수 있습니다.
- **Python 으로 실행**: `python work_reminder_gui.py` (Windows 에서는 `pythonw` 로 실행하면 콘솔 창이 안 뜸)

| 탭 | 하는 일 |
|---|---|
| 📅 달력 | 영업일·공휴일과 업무를 달력으로 보기. 날짜를 클릭하면 오른쪽에 그날 업무가 나오고 체크하면 완료 처리, **두 번 클릭하면 업무 추가** |
| 📋 업무 목록 | 전체 업무와 다음 알림일 보기, 추가·수정·일시정지·삭제 |
| 🏖 휴일 | 연도별 공휴일 보기, 회사 휴무일 추가, 출근하는 공휴일을 근무일로 지정 |
| ⚙ 설정 | 알림 방법 선택(운영체제 알림 / 맨 앞 알림 창 / 알림음), 알림 테스트, **컴퓨터를 켜면 자동 실행** |

- 완료한 업무는 체크하면 **취소선**이 그어집니다 (달력과 오른쪽 목록 모두).
- 업무마다 **글자색과 배경색**을 정할 수 있습니다. 업무 추가/수정 창의 '색상'에서 빠른 선택 8가지 중 하나를 누르거나, [글자색…]·[배경색…]으로 원하는 색을 고르세요. 정한 색은 달력, 업무 목록, 알림 창에 함께 적용됩니다.
- 업무를 추가하는 창에서 실제로 알림이 울릴 날짜를 바로 미리 보여 줍니다. 휴일이라 날짜가 옮겨지는 경우도 표시됩니다.
- 창을 닫을 때 **[예]** 를 누르면 최소화된 채로 계속 알림을 받습니다.
- 명령줄 버전과 같은 데이터(`~/.work_reminder/`)를 함께 씁니다.

## 명령줄로 업무 등록

```bash
python work_reminder.py add "부가세 신고" --date 2026-12-24 --memo "홈택스"   # 특정 날짜 (쉼표로 여러 개, 12/24, 내일 도 가능)
python work_reminder.py add "주간 보고" --weekday 월 --time 09:30            # 매주 월요일
python work_reminder.py add "팀 회의" --weekday 화,목 --time 14:00           # 매주 화·목
python work_reminder.py add "급여 정산" --monthly 25                         # 매월 25일
python work_reminder.py add "월말 마감" --monthly 말                         # 매월 말일
python work_reminder.py add "메일 확인" --daily --time 08:50                 # 모든 영업일
```

**지정한 날이 휴일이면?** `--shift` 로 정합니다.

| 값 | 동작 | 기본으로 쓰이는 곳 |
|---|---|---|
| `before` | 직전 영업일에 알림 (예: 25일이 일요일이면 23일 금요일) | 특정 날짜, 매월 |
| `after` | 다음 영업일에 알림 | |
| `skip` | 그날은 알리지 않음 | 매주 |

등록하면 실제로 알림이 울릴 다음 날짜 5개를 보여 줍니다. 그 밖에 `--start`, `--end` 로 적용 기간을 정할 수 있습니다.

## 확인·관리

```bash
python work_reminder.py              # 오늘 할 업무 (휴일이면 다음 영업일 업무)
python work_reminder.py today 내일    # 다른 날짜
python work_reminder.py week [--next]   # 이번 주 / 다음 주
python work_reminder.py month 2027-02 # 한 달 업무와 휴일
python work_reminder.py list          # 등록된 업무 전체 (번호 확인)
python work_reminder.py done 3        # 오늘 3번 업무 완료 (오늘은 더 알리지 않음)
python work_reminder.py pause 3 / resume 3 / remove 3
```

## 휴일 직접 관리

```bash
python work_reminder.py holiday list 2027                      # 휴일 보기
python work_reminder.py holiday add 2026-12-31 "회사 종무식"    # 회사 휴무일 추가
python work_reminder.py holiday work 2026-05-01 "노동절 근무"   # 공휴일이지만 출근하는 날
python work_reminder.py holiday remove 2026-12-31
```
> 2028년부터는 공휴일이 들어 있지 않아 주말만 빠집니다. 해당 연도가 되면 `holiday add` 로 추가하세요. 임시공휴일도 같은 방법으로 넣으면 됩니다.

## 알림 받기

```bash
python work_reminder.py test          # 알림이 뜨는지 먼저 확인
python work_reminder.py run           # 켜 두면 업무 시각에 알림 (시각이 지나서 켜도 오늘 못 받은 알림은 바로 띄움)
python work_reminder.py run --popup   # 사라지지 않고 [확인]을 눌러야 닫히는 팝업 창으로
```
- Windows: 토스트 알림, macOS: 알림 센터, Linux: `notify-send` (없으면 팝업 창)
- 같은 업무는 하루에 한 번만 알립니다. 업무와 기록은 `~/.work_reminder/` 에 저장됩니다.

### 컴퓨터 켤 때 자동 실행
- **Windows**: `Win+R` → `shell:startup` → 바로가기 생성, 대상: `pythonw C:\경로\work_reminder.py run`
- **macOS / Linux**: `crontab -e` 에 추가
  ```
  @reboot /usr/bin/python3 /경로/work_reminder.py run
  ```
  또는 상시 실행 대신 평일 10분마다 확인:
  ```
  */10 8-18 * * 1-5 /usr/bin/python3 /경로/work_reminder.py check
  ```
