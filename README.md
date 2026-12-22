# redtable_point

레드테이블·베네피아·영등포 제휴 식당 목록을 매주 모아 카카오 지도 위에 보여주는 정적 페이지입니다.
배포 주소: https://bizu.is-a.dev/redtable_point/

## 구성

| 경로 | 역할 |
| --- | --- |
| `collectors/` | 채널별 수집기. 매장 목록을 CSV 로 저장 |
| `scripts/consolidate.py` | CSV 통합, 지오코딩, 신규·사라짐 표시 |
| `data/` | 지도 데이터(`map_data.json`)와 매장 이력(`store_history.json`) |
| `index.html` | 지도 화면 |
| `.github/workflows/weekly_update.yml` | 매주 월요일 수집·통합·커밋 |

`scripts/bootstrap_history.py` 와 `scripts/repair_history_dates.py` 는 이력을 만들고 고칠 때 한 번씩 쓴 스크립트입니다.

`data/` 와 `scripts/.geocode_cache.json` 은 주간 CI 가 갱신합니다. 로컬에서 만든 결과를 커밋하지 마세요.

## 로컬 실행

Python 3.12 가 필요합니다.

```sh
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.lock
python -m pytest
```

수집부터 통합까지 돌릴 때는 순서를 지키고, 하나라도 실패하면 멈춥니다. 실제 사이트에 요청을 보냅니다.

```sh
python collectors/redtable.py &&
python collectors/ydp.py &&
python collectors/benepia.py &&
python scripts/consolidate.py --local
```

수집기와 통합 스크립트는 둘 다 기본으로 프로젝트 루트의 CSV 를 쓰고 읽습니다.
`consolidate.py` 는 CSV 중 하나라도 배포된 데이터보다 오래됐거나 매장 수가 직전보다 20% 이상 줄면 중단합니다.

## 환경변수

| 이름 | 기본값 | 설명 |
| --- | --- | --- |
| `KAKAO_REST_API_KEY` | 없음 | 카카오 로컬 API 키. 없으면 Photon 만 쓰고 좌표는 임시로 저장해 다음 실행에서 다시 조회 |
| `COLLECTOR_OUTPUT_DIR` | 프로젝트 루트 | 수집기가 CSV 를 쓰는 폴더 |
| `GOODS_TOOLS_DIR` | 프로젝트 루트 | 통합 스크립트가 CSV 를 읽는 폴더. 위 값을 바꾸면 같이 바꿔야 함 |
| `REDTABLE_MAX_DETAIL_FAILURE_RATIO` | `0.05` | 상세 페이지 실패를 허용하는 비율. 허용된 실패 매장은 그 주 목록에서 빠지므로 다른 채널에도 없으면 지도에 '사라짐' 으로 표시되고, 다음 수집에 성공하면 복구됨 |
| `MAX_SHRINK_RATIO` | `0.2` | 매장 수 급감으로 보는 비율 |
| `ALLOW_SHRINK` | 없음 | `1` 이면 급감 검사를 건너뜀 (`--allow-shrink` 와 같음) |

## 주간 작업이 매장 수 급감으로 실패했을 때

먼저 실행 로그의 채널별 건수를 실제 사이트와 비교합니다. 정말 줄어든 것이 맞으면
Actions 의 "Weekly Data Update and Deploy" 를 `allow_shrink` 를 켜고 수동 실행합니다.

## 의존성 갱신

`requirements.txt` 와 `requirements-dev.txt` 가 범위를 정하고, CI 는 `requirements.lock` 을 설치합니다.

```sh
uv pip compile requirements-dev.txt --upgrade --python-version 3.12 \
  --python-platform x86_64-unknown-linux-gnu --no-header --no-annotate -o requirements.lock
```
