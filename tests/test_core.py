#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 — Python 순수 로직 · 데이터 · 정적 산출물 검사.

실행: python3 tests/test_core.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import local_server as ls  # noqa: E402
from tests import fixtures as fx  # noqa: E402

DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
REGIONS = json.loads((ROOT / "data" / "regions.json").read_text(encoding="utf-8"))
ORG_REGIONS = json.loads((ROOT / "data" / "org_regions.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]

passes = 0
fails: list[str] = []


def check(name, got, want):
    global passes
    if got == want:
        passes += 1
    else:
        fails.append(name)
        print(f"  FAIL {name}: {got!r} (기대 {want!r})")


def check_true(name, cond, detail=""):
    global passes
    if cond:
        passes += 1
    else:
        fails.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))


# ───────────────────────── clean_text / clean_long / safe_url ─────────────────────────

def test_text_utils():
    check("clean_text 기본", ls.clean_text("  안녕   세상  "), "안녕 세상")
    check("clean_text 태그 제거", ls.clean_text("<b>굵게</b> <br>줄바꿈"), "굵게 줄바꿈")
    check("clean_text script 제거", ls.clean_text("앞<script>alert(1)</script>뒤"), "앞 뒤")
    check("clean_text 엔티티", ls.clean_text("A&amp;B &lt;tag&gt; &quot;q&quot; &#39;s&#39;"), 'A&B <tag> "q" \'s\'')
    check("clean_text 제어문자", ls.clean_text("a\x00b\x1fc\nd\te"), "a b c d e")
    check("clean_text None", ls.clean_text(None), "")
    check("clean_text max_len", ls.clean_text("가나다라마바사", 3), "가나다")
    check("clean_text CRLF", ls.clean_text("한줄\r\n두줄"), "한줄 두줄")
    check("clean_long 줄바꿈 유지", ls.clean_long("첫줄\r\n\r\n\r\n둘째줄"), "첫줄\n\n둘째줄")
    check("clean_long br→줄바꿈", ls.clean_long("가<br>나<br/>다"), "가\n나\n다")
    check("clean_long 공백 정리", ls.clean_long("  가    나  \n  다  "), "가 나\n다")
    check("clean_long max_len", ls.clean_long("가나다라마", 3), "가나다")
    check("safe_url https", ls.safe_url("https://www.gov.kr/a"), "https://www.gov.kr/a")
    check("safe_url http", ls.safe_url("http://a.kr"), "http://a.kr")
    check("safe_url javascript 거부", ls.safe_url("javascript:alert(1)"), "")
    check("safe_url 상대경로 거부", ls.safe_url("/relative/path"), "")
    check("safe_url 빈 값", ls.safe_url(None), "")
    check("safe_url 너무 김", ls.safe_url("https://a.kr/" + "x" * 600), "")


# ───────────────────────── 기간 파서 ─────────────────────────

def test_period_parser():
    cases = [
        ("상시신청", "always", ""),
        ("상시 신청", "always", ""),
        ("연중", "always", ""),
        ("수시모집", "always", ""),
        ("수시", "always", ""),
        ("신청불필요", "noneeded", ""),
        ("신청 불필요", "noneeded", ""),
        ("별도의 신청절차가 없음", "noneeded", ""),
        ("개인 신청절차 없음", "noneeded", ""),
        ("해당없음", "noneeded", ""),
        ("접수기관 별 상이", "check", ""),
        ("", "check", ""),
        (None, "check", ""),
        ("매년 1~2월", "check", ""),
        ("추후 공지", "check", ""),
        ("2026.05.04~2026.05.20", "dated", "2026-05-20"),
        ("2026-02-25. ~ 2026-06-30.", "dated", "2026-06-30"),
        ("20260101~20261231", "dated", "2026-12-31"),
        ("2026.01.01~2026.12.31", "dated", "2026-12-31"),
        ("2026년 6월 1일 ~ 6월 19일", "dated", "2026-06-19"),
        ("[26년 마지막 신청 기간] 2026년 6월 1일 ~ 6월 19일", "dated", "2026-06-19"),
        ("2026. 3. ~ 12.", "dated", "2026-12-31"),
        ("2026.3. ~12.11.", "dated", "2026-12-11"),
        ("2026. 3. 1.~11. 30.", "dated", "2026-11-30"),
        ("2026. 1~2월 중 공고예정", "check", "2026-02-28"),
        ("2026년 11월 예상", "check", "2026-11-30"),
        ("2026. 7. 2. ~ 8. 13.", "dated", "2026-08-13"),
        ("26. 3월 ~ 검진종료", "dated", "2026-03-31"),
        ("매년 연말 ~ 연초", "check", ""),
        ("2025.5.~12.(2025년 기준)", "dated", "2025-12-31"),
        ("2025-07-14 ~ 예산소진 시까지", "check", "2025-07-14"),
        ("2026. 1. 29.(목) ~ 상반기 지원규모 소진 시까지", "check", "2026-01-29"),
        ("2017년 이후 출생아 신규가입 불가", "dated", "2017-12-31"),
        ("2026. 8.3.(월) 09:00~ 2026. 8.14.(금) 17:00", "dated", "2026-08-14"),
        ("2027. 3. 2.(화) ~ 2027. 9. 1.(수) / 6개월간", "dated", "2027-09-01"),
        ("2026.04.16~2026.05.07", "dated", "2026-05-07"),
        ("2026.02.01~2026.11.30", "dated", "2026-11-30"),
        ("2026. 3. 3. ~ 2026. 11. 30.", "dated", "2026-11-30"),
        ("2025.1.1 ~", "dated", "2025-01-01"),
        ("2024.02.23~2024.03.22", "dated", "2024-03-22"),
        ("2026년 1월 29일", "dated", "2026-01-29"),
    ]
    for text, kind, end in cases:
        got = ls.parse_period_kind(text)
        check(f"parse_period_kind({text!r}) kind", got["kind"], kind)
        check(f"parse_period_kind({text!r}) end", got["end"], end)


def test_period_status():
    check("period_status always", ls.period_status("always", "", "2026-12-21"), {"status": "always", "dday": None})
    check("period_status noneeded", ls.period_status("noneeded", "", "2026-12-21"), {"status": "noneeded", "dday": None})
    check("period_status check", ls.period_status("check", "", "2026-12-21"), {"status": "check", "dday": None})
    check("period_status open D-7", ls.period_status("dated", "2026-12-28", "2026-12-21"), {"status": "open", "dday": 7})
    check("period_status open D-0", ls.period_status("dated", "2026-12-21", "2026-12-21"), {"status": "open", "dday": 0})
    check("period_status closed D-1", ls.period_status("dated", "2026-12-20", "2026-12-21"), {"status": "closed", "dday": -1})
    check("days_between 연말", ls.days_between("2026-12-21", "2026-12-31"), 10)
    check("days_between 해 넘김", ls.days_between("2026-12-21", "2027-01-15"), 25)
    check("days_between 잘못된 값", ls.days_between("bad", "2026-12-31"), None)


# ───────────────────────── 지역 ─────────────────────────

def test_regions():
    sidos = [s["name"] for s in REGIONS["sidos"]]
    check("시도 16개", len(sidos), 16)
    check_true("서울특별시 있음", "서울특별시" in sidos)
    check_true("전남광주통합특별시 있음", "전남광주통합특별시" in sidos)
    total_sggu = sum(len(s["sggus"]) for s in REGIONS["sidos"])
    check("시군구 227개", total_sggu, 227)
    # 모든 시군구가 시도에 정상 매핑
    bad = [(s["name"], v) for s in ORG_REGIONS.items() for v in [s[1]] if v[0] and v[1] and v[1] not in dict((x["name"], x["sggus"]) for x in REGIONS["sidos"])[v[0]]]
    check("기관→지역 매핑 유효", bad, [])
    check("지방 기관 매핑 295개", len(ORG_REGIONS), 295)
    check("매핑 미해결 없음", [k for k, v in ORG_REGIONS.items() if not v[0]], [])
    # derive_region
    check("derive 시군구", ls.derive_region("시군구", "서울특별시 강남구"), {"scope": "local", "sido": "서울특별시", "sggu": "강남구"})
    check("derive 광역시도", ls.derive_region("광역시도", "경기도"), {"scope": "local", "sido": "경기도", "sggu": ""})
    check("derive 중앙행정기관", ls.derive_region("중앙행정기관", "국세청"), {"scope": "national", "sido": "", "sggu": ""})
    check("derive 공공기관", ls.derive_region("공공기관", "한국장학재단"), {"scope": "national", "sido": "", "sggu": ""})
    check("derive 교육청", ls.derive_region("교육청", "서울특별시교육청"), {"scope": "national", "sido": "", "sggu": ""})
    check("derive 지방출연 매핑", ls.derive_region("지방출자_출연기관", "마포복지재단"), {"scope": "local", "sido": "서울특별시", "sggu": "마포구"})
    check("derive 지방공기업 매핑", ls.derive_region("지방공기업", "고양도시관리공사"), {"scope": "local", "sido": "경기도", "sggu": "고양시"})
    check("derive 미지 기관", ls.derive_region("지방공기업", "없는기관"), {"scope": "national", "sido": "", "sggu": ""})


# ───────────────────────── build_service_row ─────────────────────────

def build_fixture_rows():
    return [ls.build_service_row(r, fx.BY_ID_COND.get(r["서비스ID"]), fx.NOW) for r in fx.LIST_ROWS]


def test_build_service_row():
    rows = build_fixture_rows()
    check("행 수", len(rows), len(fx.LIST_ROWS))
    by = {r["service_id"]: r for r in rows}
    r1 = by["100000000001"]
    check("r1 이름", r1["name"], "서울 청년 월세 지원 (테스트)")
    check("r1 scope", r1["scope"], "local")
    check("r1 region", (r1["region_sido"], r1["region_sggu"]), ("서울특별시", ""))
    check("r1 기간", (r1["period_kind"], r1["end_date"]), ("dated", "2026-12-28"))
    check("r1 age", (r1["age_min"], r1["age_max"]), (19, 39))
    check("r1 ut_flag", r1["ut_flag"], 1)
    check("r1 p_mask", r1["p_mask"], 1 << 11)
    check("r1 h_mask", r1["h_mask"], 1 << 3)
    check("r1 g_mask", r1["g_mask"], 3)
    check("r1 views", r1["views"], 5000)
    check("r1 period_text", r1["period_text"], "2026.12.01~2026.12.28")
    check("r1 detail_url", r1["detail_url"].startswith("https://plus.gov.kr"), True)
    check("r2 ut_flag 개인||가구", by["100000000002"]["ut_flag"], 1)
    check("r5 ut_flag 소상공인", by["100000000005"]["ut_flag"], 2)
    check("r11 ut_flag 법인", by["100000000011"]["ut_flag"], 4)
    check("r11 p_none", by["100000000011"]["p_none"], 1)
    check("r12 g_mask 여성만", by["100000000012"]["g_mask"], 2)
    check("r12 기간 check", by["100000000012"]["period_kind"], "check")
    check("r13 p_mask 장애인", by["100000000013"]["p_mask"], 1 << 13)
    check("r14 기간 noneeded", by["100000000014"]["period_kind"], "noneeded")
    check("r19 age", (by["100000000019"]["age_min"], by["100000000019"]["age_max"]), (15, 39))
    check("r9 마포 매핑", (by["100000000009"]["scope"], by["100000000009"]["region_sido"], by["100000000009"]["region_sggu"]), ("local", "서울특별시", "마포구"))
    check("r9 기간 always", by["100000000009"]["period_kind"], "always")
    # 요약이 '상동'이거나 비면 지원내용으로 대체
    fake = {"서비스ID": "999999999999", "서비스명": "요약 대체 테스트", "서비스목적요약": "상동", "지원내용": "실제 지원 내용입니다", "소관기관유형": "중앙행정기관", "소관기관명": "국세청", "신청기한": "상시신청"}
    row = ls.build_service_row(fake, None, 0)
    check("상동 요약 대체", row["summary"], "실제 지원 내용입니다")
    check("조건 없음 p_mask 0", row["p_mask"], 0)
    check("ID 없으면 None", ls.build_service_row({"서비스명": "x"}, None, 0), None)
    # age_max 정규화: 200→120
    row2 = ls.build_service_row(fake, {"JA0110": 0, "JA0111": 200}, 0)
    check("age_max 200 → 120", (row2["age_min"], row2["age_max"]), (0, 120))
    # clean/text 필드 확인
    check("field", r1["field"], "주거·자립")
    check("agency", r1["agency"], "서울특별시")
    # SERVICE_COLUMNS 파라미터 길이
    check("service_row_params 길이", len(ls.service_row_params(r1)), len(ls.SERVICE_COLUMNS))


# ───────────────────────── decode_user ─────────────────────────

def test_decode_user():
    ok = ls.decode_user({"age": "28", "sido": "서울특별시", "sggu": "강남구", "household": "alone,youth", "job": "worker"})
    check_true("decode 정상", "user" in ok, str(ok))
    u = ok["user"]
    check("decode age", u["age"], 28)
    check("decode households", u["households"], ["alone", "youth"])
    check("decode hUser(alone)", u["hUser"], 1 << 3)
    check("decode bUser none", u["bUser"], 0)
    # alone+youth: youth는 비트 없음. pUser = worker bit 11 = 2048
    check("decode pUser alone+youth+worker", u["pUser"], 1 << 11)
    check("decode household 중복 제거", ls.decode_user({"age": "28", "sido": "서울특별시", "household": "alone,alone"})["user"]["households"], ["alone"])
    check("decode job 기본 none", ls.decode_user({"age": "20", "sido": "서울특별시"})["user"]["job"], "none")
    check("decode sggu 전체 → ''", ls.decode_user({"age": "20", "sido": "서울특별시", "sggu": "전체"})["user"]["sggu"], "")
    check("decode biz bUser", ls.decode_user({"age": "40", "sido": "서울특별시", "job": "biz"})["user"]["bUser"], 63)
    check("decode parent pUser/hUser", ls.decode_user({"age": "35", "sido": "서울특별시", "household": "parent"})["user"]["pUser"], (1 << 1) | (1 << 2))
    check("decode parent hUser", ls.decode_user({"age": "35", "sido": "서울특별시", "household": "parent"})["user"]["hUser"], 1 << 4)
    check("decode newlywed pUser", ls.decode_user({"age": "32", "sido": "서울특별시", "household": "newlywed"})["user"]["pUser"], 1 << 0)
    # 오류
    check("decode age 없음", ls.decode_user({})["error"], "invalid_age")
    check("decode age 문자", ls.decode_user({"age": "abc"})["error"], "invalid_age")
    check("decode age 범위", ls.decode_user({"age": "121", "sido": "서울특별시"})["error"], "invalid_age")
    check("decode age 음수", ls.decode_user({"age": "-1", "sido": "서울특별시"})["error"], "invalid_age")
    check("decode sido 없음", ls.decode_user({"age": "28"})["error"], "invalid_region")
    check("decode sido 이상", ls.decode_user({"age": "28", "sido": "없는시"})["error"], "invalid_region")
    check("decode sggu 불일치", ls.decode_user({"age": "28", "sido": "서울특별시", "sggu": "부산진구"})["error"], "invalid_region")
    check("decode household 이상", ls.decode_user({"age": "28", "sido": "서울특별시", "household": "hacker"})["error"], "invalid_household")
    check("decode job 이상", ls.decode_user({"age": "28", "sido": "서울특별시", "job": "ceo"})["error"], "invalid_job")
    check("decode age 0 허용", ls.decode_user({"age": "0", "sido": "서울특별시"})["user"]["age"], 0)
    check("decode age 120 허용", ls.decode_user({"age": "120", "sido": "서울특별시"})["user"]["age"], 120)


# ───────────────────────── evaluate_service · build_match_result ─────────────────────────

def user_of(age, sido, sggu="", household="", job="none"):
    q = {"age": str(age), "sido": sido, "sggu": sggu, "household": household, "job": job}
    return ls.decode_user(q)["user"]


def match_fixture(age, sido, sggu="", household="", job="none"):
    rows = build_fixture_rows()
    u = user_of(age, sido, sggu, household, job)
    sggu = u["sggu"]
    rc = "(region_sido = '' OR (region_sido = ? AND (region_sggu = '' OR region_sggu = ?)))" if sggu else "(region_sido = '' OR region_sido = ?)"
    db_path = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    ls.init_db(db_path, fresh=True)
    conn = sqlite3.connect(db_path)
    ls.seed_services(conn, rows)
    sql = ("SELECT service_id, name, summary, target, field, agency, agency_type, scope, region_sido, region_sggu, "
           "apply_method, period_kind, end_date, detail_url, views, age_min, age_max, ut_flag, g_mask, p_mask, p_none, "
           "h_mask, h_none, b_mask, i_mask FROM wf_services WHERE " + rc +
           " AND age_min <= ? AND age_max >= ? AND (ut_flag & ?) != 0")
    binds = ((u["sido"], sggu, u["age"], u["age"], 3 if u["job"] == "biz" else 1) if sggu
             else (u["sido"], u["age"], u["age"], 3 if u["job"] == "biz" else 1))
    cur = conn.execute(sql, binds)
    cols = [d[0] for d in cur.description]
    rows_sel = [dict(zip(cols, r)) for r in cur.fetchall()]
    conn.close()
    return ls.build_match_result(rows_sel, u, fx.TODAY)


def test_evaluate_service():
    rows = {r["service_id"]: r for r in build_fixture_rows()}
    u_a = user_of(28, "서울특별시", "강남구", "alone,youth", "worker")
    # 청년 월세: p JA0326 + h JA0404 → 매칭
    ev = ls.evaluate_service(rows["100000000001"], u_a)
    check_true("A 청년월세 매칭", ev is not None)
    check("A 청년월세 점수", ev["score"], 3 + 3 + 1 + 3 + 1)  # p+h+age+kw3+sido local
    check_true("A 청년월세 태그", "1인 가구" in ev["tags"] and "청년" in ev["tags"] and "직장인" in ev["tags"])
    # 서울 청년 면접수당: p JA0327(구직자) → 직장인 A는 탈락
    check("A 면접수당 제외", ls.evaluate_service(rows["100000000015"], u_a), None)
    # 장애인 활동지원: p JA0328 → 탈락
    check("A 장애인 제외", ls.evaluate_service(rows["100000000013"], u_a), None)
    # 법인 시설: 사용자구분 법인 → 탈락
    check("A 법인 제외", ls.evaluate_service(rows["100000000011"], u_a), None)
    # 여성 창업: 성별 조건은 거르지 않음
    ev12 = ls.evaluate_service(rows["100000000012"], u_a)
    check_true("A 여성창업 포함(성별 필터 없음)", ev12 is not None)
    check_true("여성 조건 라벨", "여성" in ls.cond_labels_of(rows["100000000012"]))
    # 근로·자녀장려금: 전체 개방, 점수 0
    ev2 = ls.evaluate_service(rows["100000000002"], u_a)
    check_true("A 장려금 매칭", ev2 is not None)
    check("A 장려금 점수", ev2["score"], 0)
    # 소상공인 경영안정자금: b 조건 → 직장인 탈락
    check("A 소상공인 제외", ls.evaluate_service(rows["100000000005"], u_a), None)
    # 청년내일저축계좌(15~39) 만 40세는 age 탈락
    u40 = user_of(40, "서울특별시", "강남구", "alone", "worker")
    check("40세 청년내일저축 age 제외", ls.evaluate_service(rows["100000000019"], u40), None)
    # 소상공인 사용자
    u_biz = user_of(42, "서울특별시", "종로구", "alone", "biz")
    ev5 = ls.evaluate_service(rows["100000000005"], u_biz)
    check_true("소상공인 경영안정 매칭", ev5 is not None)
    check("소상공인 경영안정 점수", ev5["score"], 3 + 1)  # b + kw 소상공인
    check("소상공인 면접수당 제외", ls.evaluate_service(rows["100000000015"], u_biz), None)
    # 노인
    u_sen = user_of(68, "부산광역시", "해운대구", "senior", "none")
    check("68세 청년월세 age 제외", ls.evaluate_service(rows["100000000001"], u_sen), None)
    ev4 = ls.evaluate_service(rows["100000000004"], u_sen)
    check("68세 해운대 노인 점수", ev4["score"], 1 + 1 + 2)  # age + kw 어르신/노인 + local sggu
    # 육아 부모 (마포)
    u_par = user_of(35, "서울특별시", "마포구", "parent", "worker")
    ev9 = ls.evaluate_service(rows["100000000009"], u_par)
    check_true("마포 육아 매칭", ev9 is not None)
    check("마포 육아 점수", ev9["score"], 3 + 1 + 1 + 2)  # p + age + kw 육아 + local sggu
    # region 이탈락: 강남구 1인가구 서비스는 마포 거주자에게 SQL 단계에서 빠짐 → 직접 평가해도 통과하지만 SQL에서 제외
    # organ labels
    labels = ls.cond_labels_of(rows["100000000001"])
    check_true("cond_labels age", "만 19~39세" in labels)
    check_true("cond_labels 1인가구", "1인가구" in labels)
    check_true("cond_labels 근로자", "근로자·직장인" in labels)
    check("age_text_of", ls.age_text_of(19, 39), "만 19~39세")
    check("age_text_of lo만", ls.age_text_of(65, 120), "만 65세 이상")
    check("age_text_of hi만", ls.age_text_of(0, 12), "만 12세 이하")
    check("age_text_of 제한 없음", ls.age_text_of(0, 120), "")


def test_build_match_result():
    res = match_fixture(28, "서울특별시", "강남구", "alone,youth", "worker")
    names = [it["name"] for it in res["items"]]
    check_true("A 결과에 청년월세", "서울 청년 월세 지원 (테스트)" in names)
    check_true("A 결과에 1인가구 생활안정", "1인가구 생활안정 지원금 (테스트)" in names)
    check_true("A 결과에 마포 육아 없음", "마포구 육아 부모 지원 (테스트)" not in names)
    check_true("A 결과에 해운대 없음", "해운대구 노인 건강관리 (테스트)" not in names)
    check_true("A 결과에 수원 교통비 없음", "수원시 청년 교통비 (테스트)" not in names)
    check_true("A 결과에 법인 없음", "법인 시설 지원 (테스트)" not in names)
    check_true("A 결과에 장애인 없음", "장애인 활동지원 (테스트)" not in names)
    c = res["counts"]
    check("A total", c["total"], 9)
    check("A closed", c["closed"], 2)   # 강남구 청년 취업(2026-06-30), 청년내일저축(2026-05-20)
    check("A open", c["open"], 7)
    check("A urgent(30일 내)", c["urgent"], 2)   # 청년월세 D-7, 1인가구 생활안정 D-25
    check("A recommended", c["recommended"], 4)  # 청년월세, 1인가구, 여성창업, 육아휴직
    # 점수 내림차순(동점은 상태·D-day·조회수) — 1순위는 closed 강남구 청년 취업(12)이지만 전체 정렬 확인
    check("A 첫 항목", res["items"][0]["name"], "강남구 청년 취업 지원 (테스트)")
    check("A 첫 항목 상태 closed", res["items"][0]["status"], "closed")
    open_items = [it for it in res["items"] if it["status"] != "closed"]
    check("A 비마감 1순위", open_items[0]["name"], "서울 청년 월세 지원 (테스트)")
    check("A 청년월세 D-7", (open_items[0]["status"], open_items[0]["dday"]), ("open", 7))
    check("A 1인가구 생활안정 D-25", [it["dday"] for it in open_items if it["name"].startswith("1인가구")][0], 25)
    # find item fields
    it = open_items[0]
    check("item id", it["id"], "100000000001")
    check("item online", it["online"], True)
    check("item region", it["region"], "서울특별시")
    check_true("item cond", "만 19~39세" in it["cond"] and "1인가구" in it["cond"])
    check_true("item detailUrl", it["detailUrl"].startswith("https://plus.gov.kr"))
    check_true("item period", it["period"] == {"kind": "dated", "end": "2026-12-28"})

    res_b = match_fixture(68, "부산광역시", "해운대구", "senior", "none")
    nb = [it["name"] for it in res_b["items"]]
    check_true("B 해운대 노인", "해운대구 노인 건강관리 (테스트)" in nb)
    check_true("B 전국 어르신 교통비", "전국 어르신 교통비 지원 (테스트)" in nb)
    check("B total", res_b["counts"]["total"], 5)
    check("B urgent", res_b["counts"]["urgent"], 1)
    check("B recommended", res_b["counts"]["recommended"], 1)

    res_c = match_fixture(42, "서울특별시", "종로구", "alone", "biz")
    nc = [it["name"] for it in res_c["items"]]
    check_true("C 소상공인 경영안정", "소상공인 경영안정자금 (테스트)" in nc)
    check("C total", res_c["counts"]["total"], 4)

    res_d = match_fixture(24, "대전광역시", "유성구", "alone", "student")
    nd = [it["name"] for it in res_d["items"]]
    check_true("D 대학생 장학금", "대학생 장학금 (테스트)" in nd)
    check("D closed", res_d["counts"]["closed"], 1)

    res_e = match_fixture(33, "경기도", "수원시", "newlywed", "worker")
    ne = [it["name"] for it in res_e["items"]]
    check_true("E 신혼부부 주거비", "신혼부부 주거비 지원 (테스트)" in ne)
    check_true("E 수원시 청년 교통비", "수원시 청년 교통비 (테스트)" in ne)
    e16 = [it for it in res_e["items"] if it["name"].startswith("수원시")][0]
    check("E 교통비 D-4", (e16["status"], e16["dday"]), ("open", 4))
    check("E total", res_e["counts"]["total"], 7)

    res_f = match_fixture(35, "서울특별시", "마포구", "parent", "worker")
    nf = [it["name"] for it in res_f["items"]]
    check_true("F 마포 육아", "마포구 육아 부모 지원 (테스트)" in nf)
    check_true("F 육아휴직", "육아휴직 급여 (테스트)" in nf)
    check("F recommended", res_f["counts"]["recommended"], 3)

    # 전 지역(시군구 전체) 선택 시: sggu='' 이면 시도 전체 지자체 포함
    res_all = match_fixture(28, "서울특별시", "", "alone,youth", "worker")
    na = [it["name"] for it in res_all["items"]]
    check_true("서울 전체: 강남구 1인가구 포함", "1인가구 생활안정 지원금 (테스트)" in na)
    check_true("서울 전체: 마포 육아(육아 조건 불일치) 제외", "마포구 육아 부모 지원 (테스트)" not in na)


def test_cache_key_and_decorate():
    u = user_of(28, "서울특별시", "강남구", "youth,alone", "worker")
    k1 = ls.match_cache_key(u, "2026-12-21")
    check("match_cache_key 순서 정렬", k1, "match|2026-12-21|28|서울특별시|강남구|alone+youth|worker")
    u2 = user_of(28, "서울특별시", "강남구", "alone,youth", "worker")
    check("match_cache_key 동일", ls.match_cache_key(u2, "2026-12-21"), k1)
    check("match_cache_key 날짜 다름", ls.match_cache_key(u2, "2026-12-22") != k1, True)
    u3 = user_of(28, "서울특별시", "", "alone,youth", "worker")
    check("match_cache_key sggu 전체", "-" in ls.match_cache_key(u3, "2026-12-21").split("|")[4], True)
    it = {"period": {"kind": "dated", "end": "2026-12-28"}, "status": "check", "dday": None}
    dec = ls.decorate_item(it, "2026-12-21")
    check("decorate open", (dec["status"], dec["dday"]), ("open", 7))
    dec2 = ls.decorate_item(it, "2026-12-29")
    check("decorate closed", (dec2["status"], dec2["dday"]), ("closed", -1))
    check("decorate 원본 불변", it["status"], "check")
    check("public_criteria", ls.public_criteria(user_of(28, "서울특별시", "강남구", "alone", "worker")),
          {"age": 28, "sido": "서울특별시", "sggu": "강남구", "households": ["alone"], "job": "worker"})


def test_detail_payload():
    d = fx.BY_ID_DETAIL["100000000001"]
    p = ls.build_detail_payload(d, fx.NOW)
    check("detail id", p["id"], "100000000001")
    check("detail name", p["name"], "서울 청년 월세 지원 (테스트)")
    check("detail onlineUrl", p["onlineUrl"], "https://youth.seoul.go.kr")
    check("detail documents", p["documents"], "임대차계약서 사본, 주민등록등본")
    check("detail contact", p["contact"], "서울시 청년정책과 02-1234-5678")
    check("detail agency", p["agency"], "서울특별시")
    check("detail fetchedAt", p["fetchedAt"], ls.utc_iso(fx.NOW))
    # 위험 URL 제거
    bad = dict(d)
    bad["온라인신청사이트URL"] = "javascript:alert(1)"
    check("detail 위험 URL 제거", ls.build_detail_payload(bad, fx.NOW)["onlineUrl"], "")
    # HTML 태그 정리
    html_d = dict(d)
    html_d["지원내용"] = "<p>첫 줄<br>둘째 줄</p><script>x</script>"
    check("detail HTML 정리", ls.build_detail_payload(html_d, fx.NOW)["content"], "첫 줄\n둘째 줄")
    # 빈 값
    empty = ls.build_detail_payload({}, fx.NOW)
    check("detail 빈 값 onlineUrl", empty["onlineUrl"], "")
    check("detail 빈 값 name", empty["name"], "")


def test_db_and_schema():
    tmp = pathlib.Path(tempfile.mkdtemp()) / "db.sqlite"
    ls.init_db(tmp, fresh=True)
    conn = sqlite3.connect(tmp)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for t in ("wf_services", "wf_detail_cache", "wf_match_cache", "wf_rate_events", "wf_api_usage", "wf_sync_state"):
        check_true(f"테이블 {t}", t in tables)
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    check_true("인덱스 region", "idx_wf_services_region" in idx)
    check_true("인덱스 views", "idx_wf_services_views" in idx)
    rows = build_fixture_rows()
    n = ls.seed_services(conn, rows)
    check("seed count", n, len(rows))
    check("wf_services 행 수", conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0], len(rows))
    # upsert 멱등성
    ls.seed_services(conn, rows)
    check("seed 재실행 후 행 수 유지", conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0], len(rows))
    conn.close()
    # fresh=True로 다시 만들면 빈 DB
    ls.init_db(tmp, fresh=True)
    conn = sqlite3.connect(tmp)
    check("fresh DB 0행", conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0], 0)
    conn.close()


# ───────────────────────── 정적 산출물 ─────────────────────────

def test_static_artifacts():
    public = ROOT / "public"
    index = (public / "index.html").read_text(encoding="utf-8")
    data_js = (public / "data.js").read_text(encoding="utf-8")
    app_js = (public / "app.js").read_text(encoding="utf-8")
    for f in ("index.html", "data.js", "app.js", "style.css", "privacy.html", "robots.txt", "sitemap.xml",
              "ads.txt", "404.html", "_headers", "og-image.png"):
        check_true(f"정적 파일 {f}", (public / f).is_file())
    check_true("placeholder 없음", "[[" not in index)
    check_true("title 포함", "<title>" in index and DATA["site"]["title"] in index)
    check_true("description meta", f'<meta name="description" content="{DATA["site"]["description"]}">' in index)
    check_true("canonical", '<link rel="canonical" href="https://welfare.1yeol.com/">' in index)
    check_true("google-adsense-account", f'<meta name="google-adsense-account" content="{DATA["adsense"]["client"]}">' in index)
    check_true("adsbygoogle 로더", "adsbygoogle.js?client=ca-pub-3132562341790872" in index)
    check_true("상단 슬롯", f'data-ad-slot="{SLOTS["top"]}"' in index)
    check_true("중간 슬롯", f'data-ad-slot="{SLOTS["mid"]}"' in index)
    check_true("하단 슬롯", f'data-ad-slot="{SLOTS["bottom"]}"' in index)
    check_true("인아티클 속성", 'data-ad-layout="in-article"' in index and 'data-ad-format="fluid"' in index)
    check_true("멀티플렉스 속성", 'data-ad-format="autorelaxed"' in index)
    check("슬롯 3개 각 1회", (index.count(f'data-ad-slot="{SLOTS["top"]}"'), index.count(f'data-ad-slot="{SLOTS["mid"]}"'), index.count(f'data-ad-slot="{SLOTS["bottom"]}"')), (1, 1, 1))
    check("push({}) 3회", index.count("(adsbygoogle = window.adsbygoogle || []).push({});"), 3)
    check_true("JSON-LD WebApplication", '"@type": "WebApplication"' in index)
    check_true("JSON-LD FAQPage", '"@type": "FAQPage"' in index)
    check_true("FAQ 질문 개수", index.count('class="faq-item"') == len(DATA["faq"]))
    # JSON-LD가 유효한 JSON인지
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', index, flags=re.S)
    check_true("JSON-LD 존재", m is not None)
    if m:
        ld = json.loads(m.group(1).replace("<\\/", "</"))
        check("JSON-LD graph 2개", len(ld["@graph"]), 2)
        check("FAQ 엔트리 수", len(ld["@graph"][1]["mainEntity"]), len(DATA["faq"]))
    # 주요 요소 id
    for eid in ("finder-form", "age-input", "sido-select", "sggu-select", "household-chips", "job-chips",
                "finder-submit", "finder-reset", "finder-error", "results", "results-list", "results-empty",
                "btn-more", "show-closed", "cnt-all", "cnt-recommended", "cnt-urgent", "cnt-bookmark",
                "popular-list", "faq", "guide", "detail-modal", "modal-body", "modal-close", "modal-backdrop",
                "result-count", "result-criteria", "results-note", "cache-badge", "link-guide", "link-biz"):
        check_true(f"id {eid}", f'id="{eid}"' in index)
    # 가구형태 5개 + 직업 5개 칩
    check("가구형태 체크박스 5개", index.count('name="household"'), 5)
    check("직업 라디오 5개", index.count('name="job"'), 5)
    check_true("job none 기본 checked", 'value="none" checked' in index)
    # 시도 option 16개 + 안내 1개
    check("시도 옵션 수", index.count('<option value="서울특별시">'), 1)
    # data.js
    check_true("data.js WELFARE_CONFIG", "window.WELFARE_CONFIG" in data_js)
    check_true("data.js slots", all(SLOTS[k] in data_js for k in ("top", "mid", "bottom")))
    check_true("data.js regions", '"sidos"' in data_js and "서울특별시" in data_js)
    check_true("data.js options", '"households"' in data_js and '"jobs"' in data_js)
    # privacy / robots / sitemap / ads / headers / 404
    privacy = (public / "privacy.html").read_text(encoding="utf-8")
    check_true("privacy canonical", "https://welfare.1yeol.com/privacy" in privacy)
    check_true("privacy AdSense 고지", "AdSense" in privacy)
    check_true("privacy 문의 메일", DATA["site"]["contact"] in privacy)
    robots = (public / "robots.txt").read_text(encoding="utf-8")
    check_true("robots Disallow /api/", "Disallow: /api/" in robots)
    check_true("robots Sitemap", "Sitemap: https://welfare.1yeol.com/sitemap.xml" in robots)
    sitemap = (public / "sitemap.xml").read_text(encoding="utf-8")
    check_true("sitemap 홈", "<loc>https://welfare.1yeol.com/</loc>" in sitemap)
    check_true("sitemap privacy", "<loc>https://welfare.1yeol.com/privacy</loc>" in sitemap)
    ads = (public / "ads.txt").read_text(encoding="utf-8").strip()
    check("ads.txt", ads, "google.com, pub-3132562341790872, DIRECT, f08c47fec0942fa0")
    headers = (public / "_headers").read_text(encoding="utf-8")
    check_true("_headers nosniff", "X-Content-Type-Options: nosniff" in headers)
    check_true("_headers api no-store", "/api/*" in headers and "no-store" in headers)
    nf = (public / "404.html").read_text(encoding="utf-8")
    check_true("404 noindex", 'name="robots" content="noindex"' in nf)
    # og-image 크기
    from PIL import Image
    im = Image.open(public / "og-image.png")
    check("og-image 크기", im.size, (1200, 630))
    # app.js 핵심 문자열
    for s in ("WelfareCore", "welfare_finder_bookmarks_v1", "renderDetailHtml", "statusMeta", "parseCriteriaFromSearch"):
        check_true(f"app.js {s}", s in app_js)


def test_site_data():
    check("사이트 URL", DATA["site"]["url"], "https://welfare.1yeol.com")
    check("애드센스 클라이언트", DATA["adsense"]["client"], "ca-pub-3132562341790872")
    check("슬롯 top", SLOTS["top"], "1636441172")
    check("슬롯 mid", SLOTS["mid"], "2757951155")
    check("슬롯 bottom", SLOTS["bottom"], "7440624162")
    check("가구형태 5개", [h["id"] for h in DATA["options"]["households"]], ["alone", "youth", "newlywed", "parent", "senior"])
    check("직업 5개", [j["id"] for j in DATA["options"]["jobs"]], ["worker", "jobseeker", "biz", "student", "none"])
    check_true("FAQ 8개 이상", len(DATA["faq"]) >= 8)
    check_true("01.1yeol 가이드 링크", "01.1yeol.com" in DATA["related"]["guide"]["url"])
    check_true("biz.1yeol 링크", DATA["related"]["biz"]["url"] == "https://biz.1yeol.com")
    check("limits", DATA["limits"]["cacheDays"], 7)


def main():
    test_text_utils()
    test_period_parser()
    test_period_status()
    test_regions()
    test_build_service_row()
    test_decode_user()
    test_evaluate_service()
    test_build_match_result()
    test_cache_key_and_decorate()
    test_detail_payload()
    test_db_and_schema()
    test_static_artifacts()
    test_site_data()
    print(f"\ntest_core: {passes} passed, {len(fails)} failed")
    if fails:
        print("FAILED:", fails[:30])
        sys.exit(1)


if __name__ == "__main__":
    main()
