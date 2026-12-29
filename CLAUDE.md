# stock-alert — 우식님 주식 투자 작업 공간

## 이 저장소가 하는 일
한국 주식(코스피·코스닥) 투자로 수익을 최대화하기 위한 자동 신호·알림·분석 공간.
GitHub Actions가 정시에 돌고, 결과는 텔레그램 봇 Lucky(@dagajin_bot)와 Claude 고정 페이지로 간다.

최우선 기준: 수익을 많이 내는 방법이라면 요청하지 않은 방법·도구·데이터까지 찾아 투자로 연결한다.

## 응대
- 호칭은 "우식님", 항상 존댓말·한글. 판단에 필요한 핵심만, AI 티 나는 문장 없이.
- 확인한 것과 "확인 전"을 처음부터 구분. 주가는 정규장 종가 기준.

## 폴더 지도
| 위치 | 내용 |
|---|---|
| `*.py` (루트) | 알림 본체: stock_alert(공시·뉴스) · price_alert(매수 검토가) · exit_watch(손절·추적 손절) · sure_signal(급락 반등) · market_flow · screener · ranking · sector_surge · intraday |
| `price_levels.json` | 종목별 매수 검토가·손절가 — 분석이 바뀌면 같이 고친다 |
| `holdings.txt`, `holdings/` | 보유 종목 목록과 보유 페이지 빌더 |
| `data/` | 매일 쌓이는 수집 데이터(47MB) — 직접 읽지 말고 코드로 집계 |
| `model/` | 1주~1개월 상승 예측 모델. 규칙 `model/PREREG.md`, 운용 `model/STRATEGY19.md` |
| `분석/종목/{종목명}/` | 종목 분석 리포트 HTML·메모 |
| `분석/섹터공부/` | `{섹터}_밸류체인_{YYYYMMDD}.html` |
| `매매일지/` | Claude 가상 2억 매매 기록 |
| `노트/` | 정답노트·오답노트 요약본(원본은 Claude 메모리) |
| `.github/workflows/` | 정시 실행 일정 |
| `*_state.json`, `state.json` | 발송 기록 — 사람이 고치지 않음 |

## 세부 규칙 (`.claude/rules/`)
작업 종류에 맞는 파일만 자동으로 읽힌다.
- `01-응대-원칙.md` 항상
- `02-분석-점검순서.md` 분석·섹터 작업
- `03-밸류-판정.md` 분석·판정
- `04-리스크-비중.md` 판정·매매일지·검토가
- `05-데이터소스.md` 수집 코드
- `06-코드-자동화.md` 코드·워크플로
- `07-사용량-절감.md` 항상

## 절대 하지 않는 것
- 시크릿(DART_API_KEY, KRX_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID) 값을 코드·로그·커밋에 넣지 않는다.
- `model/` 봉인 구간(holdout) 결과를 보고 규칙을 고치지 않는다. 고칠 땐 `PREREG_CHANGES.md`에 기록.
- 실제 매수·매도 주문을 내지 않는다. 신호와 판단까지만.
