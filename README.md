# stock-alert
## 매수 검토가 알림 (price_alert.py)
- `price_levels.json`에 적힌 "매수 검토 가격" 이하로 내려오면 텔레그램으로 한 번 알립니다(장중 10분마다, 15:40 이후는 정규장 종가 기준).
- 한 번 알린 가격은 3% 넘게 다시 오른 뒤 또 내려와야 다시 알립니다. 손절선(stop)이 있으면 이탈도 알립니다.
- 가격을 바꾸거나 종목을 추가하려면 `price_levels.json`만 고치면 됩니다(Claude가 분석·업데이트 때 함께 고침).
- 연결 확인: Actions → "매수 검토가 알림" → Run workflow → mode `test`.
