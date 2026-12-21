# 🎁 welfare-finder — 우리 동네 숨은 지원금·복지 찾기 (welfare.1yeol.com)

나이·거주지(시/도·시군구)·가구형태·직업 4가지만 고르면 지금 신청 가능한 **정부·지자체·공공기관 지원금과 복지**를 찾아주는 무료 도구.
행정안전부 보조금24 ‘대한민국 공공서비스(혜택) 정보’ 공공데이터(1만여 건)를 매일 한 번 자동 동기화(D1)하고, 지원조건 코드(JA 코드)로 매칭합니다.

- 라이브: https://welfare.1yeol.com
- 파이프라인: GitHub `stst12345/welfare-finder` → Cloudflare Pages `welfare-finder` (Functions + D1) → `welfare.1yeol.com` + 애드센스 전용 3슬롯
- D1: 무료 플랜 계정당 10개 한도(오류 7406)로 전용 `welfare-finder-db` 생성이 막혀, 같은 계정의 `kw-analyzer-db`(`8a6e999e-562d-4610-a96b-cf30a855a3e4`) 안에 `wf_` 접두어 테이블로 분리 저장 (kw-analyzer 테이블과 충돌 없음)

## 구조

| 경로 | 설명 |
|---|---|
| `data/site_data.json` | 단일 원본(사이트·애드센스 슬롯·한도·선택지·FAQ·가이드) |
| `data/regions.json` | 시도 16 · 시군구 227 지역 카탈로그 (`tools/build_regions.py` 생성) |
| `data/org_regions.json` | 지방출자·출연기관/지방공기업 기관명 → 지역 매핑 (295개) |
| `tools/build_static.py` | `public/index.html`·`public/data.js` 생성 |
| `tools/build_regions.py` | gov24 스냅샷에서 지역 카탈로그·기관 매핑 생성 (개발용) |
| `tools/make_og.py` | `public/og-image.png`(1200×630) 생성 |
| `public/` | 정적 페이지 (`index.html`, `privacy.html`, `app.js`, `style.css`, `robots.txt`, `sitemap.xml`, `ads.txt`, `404.html`, `_headers`) |
| `functions/api/[[path]].js` | Cloudflare Pages Functions API (`/api/health`, `/api/config`, `/api/match`, `/api/service`, `/api/popular`) |
| `functions/api/regions.js` · `org_regions.js` | Functions가 쓰는 지역 카탈로그·기관 매핑 |
| `local_server.py` | 로컬 SQLite(D1 에뮬레이션) 서버 — 같은 API 계약 |
| `schema.sql` | D1 스키마 (`wf_services`, `wf_detail_cache`, `wf_match_cache`, `wf_rate_events`, `wf_api_usage`, `wf_sync_state`) |
| `tests/` | `test_core.py` · `test_functions_js.py` · `test_api.py` · `test_ui.py` |

## 핵심 규칙

- **조건 매칭**: 보조금24 `supportConditions`의 JA 코드를 비트마스크로 저장
  - 나이(JA0110~JA0111) · 개인 특성(JA03xx) · 가구 특성(JA04xx) · 사업자 특성(JA11xx·JA2xxx) · 성별(JA0101/0102) · 중위소득(JA0201~0205)
  - 그룹 안은 OR, 그룹 사이는 AND. `JA0322`/`JA0410`(해당사항없음)이 켜져 있으면 누구나 통과.
  - 사용자 선택 → 코드: 1인가구 JA0404 / 신혼·예비부모 JA0301 / 육아 JA0302·JA0303·JA0411 / 직장인 JA0326 / 구직자 JA0327 / 대학생 JA0320 / 소상공인 JA1101~1299
  - 청년·어르신·직장인 등은 이름·요약·지원대상 키워드로 가점
- **지역**: 전국(중앙행정기관·공공기관·교육청) + 내 시도·시군구 지자체(소관기관명 또는 기관 매핑)만 매칭
- **마감 D-day**: `신청기한` 원문에서 마지막 날짜를 해석(`period_kind`: always / noneeded / dated / check) → 응답 시점 오늘(KST) 기준으로 D-day 계산
- **무료 한도 방어**
  - `wf_services`: `serviceList`·`supportConditions`를 150건씩 나눠 하루 1회 백그라운드(D1) 동기화 — 방문 요청마다 한 청크(`waitUntil`), 24시간 지나면 전체 갱신
  - `wf_detail_cache`: 상세내용(구비서류·온라인신청 URL 등) 7일 캐싱
  - `wf_match_cache`: 조건 조합별 매칭 결과 12시간 캐싱 (부트스트랩 중에는 캐시하지 않음)
  - IP 해시당 10분 60회 속도 제한(`'welfare-finder:' + sha256(ip)[:16]`, 24시간 뒤 정리)
  - 일일 외부 API 호출 상한 `DATA_DAILY_LIMIT` 기본 3000회(`wf_api_usage`)
- **개인정보**: 입력 조건은 DB에 저장하지 않음. 북마크는 localStorage에만 저장.

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | D1 연결·동기화 상태 |
| GET | `/api/config` | 사이트·애드센스 슬롯·한도 설정 (비밀값 없음) |
| GET | `/api/match?age=&sido=&sggu=&household=&job=&tab=&includeClosed=&offset=&limit=` | 조건 매칭 결과 |
| GET | `/api/service?id=…` | 지원금 상세내용 (온라인신청 URL 등) |
| GET | `/api/popular` | 조회수 많은 지원금 TOP 8 |

`tab` = `all` | `recommended` | `urgent`, `household` = `alone,youth,newlywed,parent,senior` 콤마 목록, `job` = `worker` | `jobseeker` | `biz` | `student` | `none`

## 비밀 키 (Cloudflare Pages Secrets — 저장소·정적 파일에 없음)

`DATA_GO_KR_API_KEY` — 공공데이터포털 ‘행정안전부_대한민국 공공서비스(혜택) 정보’ 인증키

## 로컬 실행·테스트

```bash
cd work/welfare-finder
python3 tools/build_static.py && python3 tools/make_og.py
python3 local_server.py --port 8794 --fresh --sync   # env에 DATA_GO_KR_API_KEY가 있으면 백그라운드 동기화
python3 tests/test_core.py
python3 tests/test_functions_js.py
python3 tests/test_api.py
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py
```
