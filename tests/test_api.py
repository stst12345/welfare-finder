#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 — 로컬 API 서버(SQLite D1 에뮬레이션) 왕복 테스트.

실행: python3 tests/test_api.py
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import local_server as ls  # noqa: E402
from local_server import create_server, kst_day_key  # noqa: E402
from tests import fixtures as fx  # noqa: E402

DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]
NOW = fx.NOW
DAY = fx.TODAY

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


class ServerCtx:
    def __init__(self, db_path, fake=None, now_ms=NOW, limits=None, fail_mode=None,
                 fresh=True, sync_enabled=False, seed=True):
        self.db_path = pathlib.Path(db_path)
        self.srv = create_server(port=0, db_path=self.db_path, fresh=fresh, now_ms=now_ms,
                                 gov24=fake if fake is not None else fx.FakeGov24(),
                                 sync_enabled=sync_enabled, limits=limits, fail_mode=fail_mode)
        if seed:
            seed_fixture(self.db_path)
            # 시드된 로컬 DB는 "동기화 완료" 상태로 표시 (프로덕션 부트스트랩 완료와 동일)
            conn = sqlite3.connect(self.db_path)
            try:
                n = conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0]
                ls.set_sync_state(conn, {"last_full_at": str(now_ms), "total": str(n), "phase": "idle", "cursor": "1"}, now_ms)
                conn.commit()
            finally:
                conn.close()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()


def seed_fixture(db_path, list_rows=None, cond_by_id=None, now_ms=NOW):
    L = list_rows if list_rows is not None else fx.LIST_ROWS
    C = cond_by_id if cond_by_id is not None else fx.BY_ID_COND
    built = [ls.build_service_row(l, C.get(l["서비스ID"]), now_ms) for l in L]
    conn = sqlite3.connect(db_path)
    try:
        ls.seed_services(conn, [r for r in built if r])
    finally:
        conn.close()
    return len(built)


def http(base, path, method="GET", headers=None, raw=None):
    h = {"User-Agent": "Mozilla/5.0 welfare-finder-test"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(base + path, data=raw, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def jget(base, path, headers=None, method="GET"):
    st, h, body = http(base, path, method=method, headers=headers)
    try:
        return st, json.loads(body.decode("utf-8"))
    except Exception:
        return st, {"_raw": body[:200]}


def q(**params):
    return "/api/match?" + urllib.parse.urlencode(params)


def db_one(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def db_run(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


PERSONA_A = dict(age="28", sido="서울특별시", sggu="강남구", household="alone,youth", job="worker")


def test_static_and_routes():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    with ServerCtx(tmp / "a.db") as ctx:
        st, h, body = http(ctx.base, "/")
        check("홈 200", st, 200)
        check_true("홈 HTML", b"<title>" in body and "숨은 지원금" in body.decode("utf-8"))
        check_true("홈 content-type", h.get("Content-Type", "").startswith("text/html"))
        check("privacy 200", http(ctx.base, "/privacy")[0], 200)
        check("robots 200", http(ctx.base, "/robots.txt")[0], 200)
        check("sitemap 200", http(ctx.base, "/sitemap.xml")[0], 200)
        check("ads.txt 200", http(ctx.base, "/ads.txt")[0], 200)
        check("404.html 200", http(ctx.base, "/404.html")[0], 200)
        check("og-image 200", http(ctx.base, "/og-image.png")[0], 200)
        check_true("og-image png", http(ctx.base, "/og-image.png")[1].get("Content-Type", "").startswith("image/png"))
        check("style.css 200", http(ctx.base, "/style.css")[0], 200)
        check("app.js 200", http(ctx.base, "/app.js")[0], 200)
        check("data.js 200", http(ctx.base, "/data.js")[0], 200)
        st, h, body = http(ctx.base, "/no-such-page")
        check("없는 경로 404", st, 404)
        check_true("404 페이지 내용", "404" in body.decode("utf-8"))
        check("HEAD 홈 200", http(ctx.base, "/", method="HEAD")[0], 200)

        st, j = jget(ctx.base, "/api/unknown")
        check("unknown api 404", (st, j.get("error")), (404, "not_found"))
        for ep in ("match?age=28&sido=%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C", "health", "config", "popular", "service?id=100000000001"):
            st, j = jget(ctx.base, "/api/" + ep, method="POST")
            check(f"POST /api/{ep.split('?')[0]} 405", (st, j.get("error")), (405, "method_not_allowed"))
        st, j = jget(ctx.base, "/api/unknown", method="POST")
        check("POST unknown api 404", st, 404)
        # 정적 응답 헤더
        st, h, _ = http(ctx.base, "/style.css")
        check("nosniff 헤더", h.get("X-Content-Type-Options"), "nosniff")


def test_health_config_popular():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    with ServerCtx(tmp / "b.db") as ctx:
        st, j = jget(ctx.base, "/api/health")
        check("health 200", st, 200)
        check("health ok", (j.get("ok"), j.get("db"), j.get("runtime")), (True, "ok", "local-sqlite"))
        check("health wf_services(from sync total)", j.get("wf_services"), len(fx.LIST_ROWS))
        check("health phase", j.get("phase"), "idle")
        check("health lastSync", j.get("lastSync"), ls.utc_iso(NOW))

        st, j = jget(ctx.base, "/api/config")
        check("config 200", st, 200)
        check("config adsense", j.get("adsense"), {"enabled": True, "client": "ca-pub-3132562341790872", "slots": SLOTS})
        check("config siteUrl", j.get("siteUrl"), "https://welfare.1yeol.com")
        lim = j.get("limits", {})
        check("config limits cacheDays", lim.get("cacheDays"), 7)
        check("config limits matchCacheHours", lim.get("matchCacheHours"), 12)
        check("config limits rateMax", lim.get("rateMax"), 60)
        check("config limits maxAge", lim.get("maxAge"), 120)
        check("config limits matchLimit", lim.get("matchLimit"), 24)
        check_true("config 시크릿 없음", "DATA_GO_KR" not in json.dumps(j) and "serviceKey" not in json.dumps(j))

        st, j = jget(ctx.base, "/api/popular")
        check("popular 200", st, 200)
        items = j.get("items") or []
        check("popular 8개", len(items), 8)
        check("popular 1위(조회수 9000)", items[0]["name"], "근로·자녀장려금 (테스트)")
        views = [it["views"] for it in items]
        check_true("popular 조회수 내림차순", all(views[i] >= views[i + 1] for i in range(len(views) - 1)))
        check("popular day", j.get("day"), DAY)
        check_true("popular 항목 필드", all(k in items[0] for k in ("id", "name", "field", "agency", "status", "dday")))
        check_true("popular 법인 전용 제외", all(it["id"] != "100000000011" for it in items))


def test_match_basic():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    with ServerCtx(tmp / "c.db") as ctx:
        st, j = jget(ctx.base, q(**PERSONA_A))
        check("match 200", st, 200)
        check("match ok", (j.get("ok"), j.get("cached"), j.get("tab")), (True, False, "all"))
        check("match counts", j.get("counts"), {"total": 9, "open": 7, "closed": 2, "urgent": 2, "recommended": 4})
        items = j.get("items") or []
        check("match 기본 마감 제외 total", j.get("total"), 7)
        check("match 기본 items 수", len(items), 7)
        check_true("match 마감 항목 없음", all(it["status"] != "closed" for it in items))
        check("match 1순위", items[0]["name"], "서울 청년 월세 지원 (테스트)")
        check("match 1순위 id", items[0]["id"], "100000000001")
        check("match 1순위 상태", (items[0]["status"], items[0]["dday"]), ("open", 7))
        check_true("match 1순위 태그", "1인 가구" in items[0]["tags"] and "청년" in items[0]["tags"])
        check("match 1순위 online", items[0]["online"], True)
        check("match 1순위 region", items[0]["region"], "서울특별시")
        check_true("match 1순위 cond", "만 19~39세" in items[0]["cond"])
        check("match criteria", j.get("criteria"), {"age": 28, "sido": "서울특별시", "sggu": "강남구", "households": ["alone", "youth"], "job": "worker"})
        check("match offset", j.get("offset"), 0)
        check("match limit", j.get("limit"), 24)
        check("match hasMore", j.get("hasMore"), False)
        check_true("match cacheUntil 있음", isinstance(j.get("cacheUntil"), str) and j["cacheUntil"].endswith("Z"))

        # 캐시 히트
        st, j2 = jget(ctx.base, q(**PERSONA_A))
        check("match 캐시 히트", (st, j2.get("cached"), j2.get("total")), (200, True, 7))
        check("match 캐시 결과 동일", [it["id"] for it in j2["items"]], [it["id"] for it in items])

        # 탭: recommended
        st, j3 = jget(ctx.base, q(**PERSONA_A, tab="recommended"))
        check("match tab recommended", (st, j3.get("cached"), j3.get("tab"), j3.get("total")), (200, True, "recommended", 4))
        check_true("match recommended 점수≥3", all(it["score"] >= 3 for it in j3["items"]))
        # 탭: urgent
        st, j4 = jget(ctx.base, q(**PERSONA_A, tab="urgent"))
        check("match tab urgent total", (j4.get("tab"), j4.get("total")), ("urgent", 2))
        check_true("match urgent D-day ≤30", all(it["status"] == "open" and it["dday"] <= 30 for it in j4["items"]))
        check("match urgent 1순위", j4["items"][0]["id"], "100000000001")
        # includeClosed=1
        st, j5 = jget(ctx.base, q(**PERSONA_A, includeClosed="1"))
        check("match includeClosed total", j5.get("total"), 9)
        check_true("match includeClosed 마감 포함", any(it["status"] == "closed" for it in j5["items"]))
        check("match includeClosed 1순위(closed 12점)", (j5["items"][0]["name"], j5["items"][0]["status"]), ("강남구 청년 취업 지원 (테스트)", "closed"))
        # limit/offset
        st, j6 = jget(ctx.base, q(**PERSONA_A, limit="2"))
        check("match limit=2 items", len(j6.get("items")), 2)
        check("match limit=2 hasMore", j6.get("hasMore"), True)
        check("match limit=2 total", j6.get("total"), 7)
        st, j7 = jget(ctx.base, q(**PERSONA_A, limit="2", offset="2"))
        check("match offset=2 첫 항목", j7["items"][0]["id"], items[2]["id"])
        st, j8 = jget(ctx.base, q(**PERSONA_A, offset="999"))
        check("match offset 범위 밖", (j8.get("items"), j8.get("hasMore")), ([], False))
        st, j9 = jget(ctx.base, q(**PERSONA_A, limit="500"))
        check("match limit 상한 60", j9.get("limit"), 60)
        st, j10 = jget(ctx.base, q(**PERSONA_A, tab="bogus"))
        check("match 알 수 없는 tab → all", (j10.get("tab"), j10.get("total")), ("all", 7))

        # 다른 페르소나
        st, jb = jget(ctx.base, q(age="68", sido="부산광역시", sggu="해운대구", household="senior", job="none"))
        check("match B counts", {k: jb["counts"][k] for k in ("total", "open", "urgent", "recommended")}, {"total": 5, "open": 5, "urgent": 1, "recommended": 1})
        check("match B 1순위", jb["items"][0]["name"], "해운대구 노인 건강관리 (테스트)")
        st, jc = jget(ctx.base, q(age="42", sido="서울특별시", sggu="종로구", household="alone", job="biz"))
        check("match C 소상공인", (jc["counts"]["total"], jc["items"][0]["name"]), (4, "소상공인 경영안정자금 (테스트)"))
        check("match C D-day 69", (jc["items"][0]["status"], jc["items"][0]["dday"]), ("open", 69))
        # 시군구 전체(미선택): 시도 전체 지자체 포함
        st, ja = jget(ctx.base, q(age="28", sido="서울특별시", household="alone,youth", job="worker"))
        names = [it["name"] for it in ja["items"]]
        check_true("match 시도 전체: 강남구 1인가구 포함", "1인가구 생활안정 지원금 (테스트)" in names)
        check_true("match 시도 전체: 마포 육아 없음", "마포구 육아 부모 지원 (테스트)" not in names)
        # 시도만 다르면 지자체 서비스 없음
        st, jd = jget(ctx.base, q(age="28", sido="경기도", sggu="수원시", household="alone,youth", job="worker"))
        names_d = [it["name"] for it in jd["items"]]
        check_true("match 경기 수원: 서울 청년월세 없음", "서울 청년 월세 지원 (테스트)" not in names_d)
        check_true("match 경기 수원: national 포함", any("근로·자녀장려금" in n for n in names_d))

        # 잘못된 입력
        cases = [
            ("/api/match", "invalid_age"),
            ("/api/match?age=abc&sido=" + urllib.parse.quote("서울특별시"), "invalid_age"),
            ("/api/match?age=121&sido=" + urllib.parse.quote("서울특별시"), "invalid_age"),
            ("/api/match?age=-1&sido=" + urllib.parse.quote("서울특별시"), "invalid_age"),
            ("/api/match?age=28", "invalid_region"),
            ("/api/match?age=28&sido=" + urllib.parse.quote("없는시"), "invalid_region"),
            ("/api/match?age=28&sido=" + urllib.parse.quote("서울특별시") + "&sggu=" + urllib.parse.quote("해운대구"), "invalid_region"),
            ("/api/match?age=28&sido=" + urllib.parse.quote("서울특별시") + "&household=hacker", "invalid_household"),
            ("/api/match?age=28&sido=" + urllib.parse.quote("서울특별시") + "&job=ceo", "invalid_job"),
        ]
        for path, err in cases:
            st, jx = jget(ctx.base, path)
            check(f"match 오류 {path[:50]}", (st, jx.get("error")), (400, err))
            check_true(f"match 오류 메시지 {err}", bool(jx.get("message")))


def test_match_rate_limit_and_cache():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    with ServerCtx(tmp / "d.db", limits={"rate_max": 3}) as ctx:
        ip = {"CF-Connecting-IP": "203.0.113.10"}
        for i in range(3):
            st, j = jget(ctx.base, q(**PERSONA_A), headers=ip)
            check(f"rate {i+1} 통과", st, 200)
        st, j = jget(ctx.base, q(**PERSONA_A), headers=ip)
        check("rate 4번째 429", (st, j.get("error")), (429, "rate_limited"))
        check_true("rate retryAfterSec", isinstance(j.get("retryAfterSec"), int) and j["retryAfterSec"] > 0)
        check_true("rate 메시지", "분 뒤" in (j.get("message") or ""))
        # 다른 IP는 통과
        st, _ = jget(ctx.base, q(**PERSONA_A), headers={"CF-Connecting-IP": "203.0.113.11"})
        check("rate 다른 IP 200", st, 200)
        # 창(10분)이 지나면 다시 허용
        ctx.srv.now_ms = NOW + 11 * 60 * 1000
        st, j = jget(ctx.base, q(**PERSONA_A), headers=ip)
        check("rate 창 경과 후 200", st, 200)
        # 오래된 wf_rate_events 정리 확인 (24시간 이전 행은 요청 시 삭제)
        db_run(ctx.db_path, "INSERT INTO wf_rate_events (client_key, created_at) VALUES ('old', ?)", (NOW - 25 * 3600 * 1000,))
        jget(ctx.base, q(**PERSONA_A), headers={"CF-Connecting-IP": "203.0.113.12"})
        check("rate 24시간 이전 행 정리", db_one(ctx.db_path, "SELECT COUNT(*) FROM wf_rate_events WHERE client_key='old'")[0], 0)
        # IP 원문은 저장하지 않음
        rows = db_one(ctx.db_path, "SELECT COUNT(*) FROM wf_rate_events WHERE client_key LIKE '%203.0.113%'")[0]
        check("rate IP 원문 미저장", rows, 0)
        check_true("rate 해시 접두어", db_one(ctx.db_path, "SELECT client_key FROM wf_rate_events ORDER BY id DESC LIMIT 1")[0].startswith("welfare-finder:"))

    # 캐시 만료
    with ServerCtx(tmp / "e.db") as ctx2:
        st, j1 = jget(ctx2.base, q(**PERSONA_A))
        check("cache 첫 호출 cached false", j1.get("cached"), False)
        db_run(ctx2.db_path, "UPDATE wf_match_cache SET expires_at = 1")
        st, j2 = jget(ctx2.base, q(**PERSONA_A))
        check("cache 만료 후 cached false", j2.get("cached"), False)
        check("cache 만료 후 결과 동일", [it["id"] for it in j2["items"]], [it["id"] for it in j1["items"]])
        # KST 날짜가 바뀌면 새 캐시 키
        ctx2.srv.now_ms = NOW + 13 * 3600 * 1000  # 2026-12-22 01:00 KST
        st, j3 = jget(ctx2.base, q(**PERSONA_A))
        check("cache 날짜 변경 새 키", j3.get("cached"), False)
        # D-day가 하루 줄어든다
        check("cache 날짜 변경 D-day 재계산", j3["items"][0]["dday"], 6)


def test_service_detail():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    fake = fx.FakeGov24()
    with ServerCtx(tmp / "f.db", fake=fake) as ctx:
        st, j = jget(ctx.base, "/api/service?id=100000000001")
        check("detail 200", st, 200)
        check("detail ok", (j.get("ok"), j.get("cached")), (True, False))
        d = j.get("detail") or {}
        check("detail name", d.get("name"), "서울 청년 월세 지원 (테스트)")
        check("detail onlineUrl", d.get("onlineUrl"), "https://youth.seoul.go.kr")
        check("detail documents", d.get("documents"), "임대차계약서 사본, 주민등록등본")
        check("detail contact", d.get("contact"), "서울시 청년정책과 02-1234-5678")
        check("detail content", d.get("content"), "월 최대 20만원, 최대 12개월 지원")
        check("detail agency", d.get("agency"), "서울특별시")
        check("detail fake 호출 1", fake.calls["serviceDetail"], 1)
        check("detail wf_api_usage +1", db_one(ctx.db_path, "SELECT calls FROM wf_api_usage WHERE day=? AND source='gov24'", (DAY,))[0], 1)
        # 캐시 히트
        st, j2 = jget(ctx.base, "/api/service?id=100000000001")
        check("detail 캐시 히트", (st, j2.get("cached")), (200, True))
        check("detail 캐시 후 fake 호출 그대로", fake.calls["serviceDetail"], 1)
        # 7일 캐시 만료
        db_run(ctx.db_path, "UPDATE wf_detail_cache SET expires_at = 1")
        st, j3 = jget(ctx.base, "/api/service?id=100000000001")
        check("detail 캐시 만료 후 재조회", (j3.get("cached"), fake.calls["serviceDetail"]), (False, 2))
        # 상세 없는 id → 404
        st, j4 = jget(ctx.base, "/api/service?id=100000000004")
        check("detail 없는 id 404", (st, j4.get("error")), (404, "not_found"))
        # 잘못된 id
        st, j5 = jget(ctx.base, "/api/service?id=abc")
        check("detail invalid id 400", (st, j5.get("error")), (400, "invalid_id"))
        st, j6 = jget(ctx.base, "/api/service?id=" + urllib.parse.quote("../../etc/passwd"))
        check("detail 경로문자 400", (st, j6.get("error")), (400, "invalid_id"))
        # 업스트림 실패
        fake.fail = "detail"
        st, j7 = jget(ctx.base, "/api/service?id=100000000003")
        check("detail 업스트림 실패 502", (st, j7.get("error")), (502, "upstream_error"))
        fake.fail = None
        # 일일 한도
        db_run(ctx.db_path, "INSERT OR REPLACE INTO wf_api_usage (day, source, calls) VALUES (?, 'gov24', 3000)", (DAY,))
        st, j8 = jget(ctx.base, "/api/service?id=100000000003")
        check("detail 일일 한도 503", (st, j8.get("error")), (503, "daily_limit"))
        # 한도는 다음날 초기화
        ctx.srv.now_ms = NOW + 13 * 3600 * 1000
        st, j9 = jget(ctx.base, "/api/service?id=100000000003")
        check("detail 다음날 조회 200", st, 200)
        check("detail 다음날 onlineUrl 빈 값", j9["detail"]["onlineUrl"], "")

    # 미설정
    with ServerCtx(tmp / "g.db", fake=fx.FakeGov24(configured=False)) as ctx:
        st, j = jget(ctx.base, "/api/service?id=100000000001")
        check("detail 미설정 503", (st, j.get("error")), (503, "not_configured"))
    # 속도 제한 공유
    with ServerCtx(tmp / "h.db", limits={"rate_max": 2}) as ctx:
        ip = {"CF-Connecting-IP": "198.51.100.7"}
        jget(ctx.base, q(**PERSONA_A), headers=ip)
        jget(ctx.base, q(**PERSONA_A), headers=ip)
        st, j = jget(ctx.base, "/api/service?id=100000000001", headers=ip)
        check("detail 속도 제한 공유 429", (st, j.get("error")), (429, "rate_limited"))


def test_sync_bootstrap_and_refresh():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    fake = fx.FakeGov24()
    limits = {"sync_page_size": 5, "sync_refresh_hours": 24}
    db_path = tmp / "s.db"
    srv = create_server(port=0, db_path=db_path, fresh=True, now_ms=NOW, gov24=fake, sync_enabled=False, limits=limits)
    conn = sqlite3.connect(db_path)
    try:
        r1 = ls.maybe_sync(conn, fake, NOW, srv.limits)
        check("sync 1청크 written", r1.get("written"), 5)
        check("sync 1청크 phase", r1.get("phase"), "bootstrap")
        check("sync 1청크 pages", r1.get("pages"), 4)  # 19건 / 5 = 4페이지
        check("sync 1청크 cursor", r1.get("cursor"), 1)
        check("sync 1청크 isLast", r1.get("isLast"), False)
        st = ls.read_sync_state(conn)
        check("wf_sync_state cursor 2", st.get("cursor"), "2")
        check("wf_sync_state phase bootstrap", st.get("phase"), "bootstrap")
        check("wf_services 5행", conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0], 5)
        r2 = ls.maybe_sync(conn, fake, NOW + 1000, srv.limits)
        r3 = ls.maybe_sync(conn, fake, NOW + 2000, srv.limits)
        r4 = ls.maybe_sync(conn, fake, NOW + 3000, srv.limits)
        check("sync 마지막 청크 isLast", r4.get("isLast"), True)
        check("sync 후 19행", conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0], 19)
        st = ls.read_sync_state(conn)
        check("sync 완료 phase idle", st.get("phase"), "idle")
        check("sync 완료 cursor 1", st.get("cursor"), "1")
        check("sync 완료 last_full_at", st.get("last_full_at"), str(NOW + 3000))
        check("sync 완료 total 19", st.get("total"), "19")
        check("sync 완료 last_error 빈값", st.get("last_error"), "")
        check("sync API 호출 8회(list 4+cond 4)", fake.calls["serviceList"], 4)
        check("sync cond 호출 4회", fake.calls["supportConditions"], 4)
        check("sync wf_api_usage 8", ls.get_api_usage(conn, DAY, "gov24"), 8)
        # 신선하면 skipped
        r5 = ls.maybe_sync(conn, fake, NOW + 4000, srv.limits)
        check("sync 신선 → skipped fresh", r5, {"skipped": "fresh"})
        # 24시간 뒤 → refresh 시작
        r6 = ls.maybe_sync(conn, fake, NOW + 25 * 3600 * 1000, srv.limits)
        check("sync 24시간 뒤 refresh", (r6.get("phase"), r6.get("cursor")), ("refresh", 1))
        # 데이터 upsert 확인 (조건 코드 유지)
        row = conn.execute("SELECT name, period_kind, end_date, p_mask, h_mask FROM wf_services WHERE service_id='100000000001'").fetchone()
        check("sync 저장 row", (row[0], row[1], row[2], row[3], row[4]), ("서울 청년 월세 지원 (테스트)", "dated", "2026-12-28", 1 << 11, 1 << 3))
    finally:
        conn.close()
        srv.server_close()

    # 정렬 불일치(조건 누락) → 쓰지 않고 오류
    fake_bad = fx.FakeGov24()
    fake_bad.omit_conditions = True
    srv2 = create_server(port=0, db_path=tmp / "s2.db", fresh=True, now_ms=NOW, gov24=fake_bad, limits=limits)
    conn = sqlite3.connect(tmp / "s2.db")
    try:
        r = ls.maybe_sync(conn, fake_bad, NOW, srv2.limits)
        check("sync 정렬 불일치 오류", r.get("error"), "condition_alignment_mismatch")
        check("sync 정렬 불일치 시 0행", conn.execute("SELECT COUNT(*) FROM wf_services").fetchone()[0], 0)
        st = ls.read_sync_state(conn)
        check_true("sync 정렬 불일치 cursor 미진행", st.get("cursor") in (None, "1"), str(st.get("cursor")))
        check_true("sync 정렬 불일치 last_error", "condition_alignment_mismatch" in (st.get("last_error") or ""))
        check("sync 정렬 불일치 lock 해제", st.get("lock_until"), "0")
    finally:
        conn.close()
        srv2.server_close()

    # 업스트림 실패 → 오류 기록, 잠금 해제
    fake_fail = fx.FakeGov24()
    fake_fail.fail = "list"
    srv3 = create_server(port=0, db_path=tmp / "s3.db", fresh=True, now_ms=NOW, gov24=fake_fail, limits=limits)
    conn = sqlite3.connect(tmp / "s3.db")
    try:
        r = ls.maybe_sync(conn, fake_fail, NOW, srv3.limits)
        check_true("sync 실패 오류 기록", "error" in r and r["error"], str(r))
        st = ls.read_sync_state(conn)
        check("sync 실패 lock 해제", st.get("lock_until"), "0")
        check_true("sync 실패 last_error", bool(st.get("last_error")))
        check("sync 실패 cursor 유지", st.get("cursor") or "1", "1")
    finally:
        conn.close()
        srv3.server_close()

    # 잠금 중에는 건너뜀
    srv4 = create_server(port=0, db_path=tmp / "s4.db", fresh=True, now_ms=NOW, gov24=fx.FakeGov24(), limits=limits)
    conn = sqlite3.connect(tmp / "s4.db")
    try:
        ls.set_sync_state(conn, {"lock_until": str(NOW + 5000)}, NOW)
        conn.commit()
        r = ls.maybe_sync(conn, fx.FakeGov24(), NOW, srv4.limits)
        check("sync 잠금 중 skipped locked", r, {"skipped": "locked"})
        # 일일 한도
        conn.execute("INSERT OR REPLACE INTO wf_api_usage (day, source, calls) VALUES (?, 'gov24', 3000)", (DAY,))
        conn.commit()
        ls.set_sync_state(conn, {"lock_until": "0"}, NOW)
        conn.commit()
        r = ls.maybe_sync(conn, fx.FakeGov24(), NOW, srv4.limits)
        check("sync 일일 한도 skipped", r, {"skipped": "daily_limit"})
        # 미설정
        r = ls.maybe_sync(conn, fx.FakeGov24(configured=False), NOW + 13 * 3600 * 1000, srv4.limits)
        check("sync 미설정 skipped", r, {"skipped": "not_configured"})
    finally:
        conn.close()
        srv4.server_close()


def test_lazy_sync_via_http():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-api-"))
    fake = fx.FakeGov24()
    limits = {"sync_page_size": 5}
    with ServerCtx(tmp / "l.db", fake=fake, limits=limits, sync_enabled=True, seed=False) as ctx:
        st, j = jget(ctx.base, q(**PERSONA_A))
        check("lazy sync 전 match 200(빈 결과)", (st, j.get("ok"), j.get("total")), (200, True, 0))
        check("lazy sync 1요청에 1청크(5행)", db_one(ctx.db_path, "SELECT COUNT(*) FROM wf_services")[0], 5)
        for i in range(3):
            jget(ctx.base, q(age="28", sido="서울특별시", sggu="강남구", household="alone,youth", job="worker"))
        check("lazy sync 4요청 뒤 19행", db_one(ctx.db_path, "SELECT COUNT(*) FROM wf_services")[0], 19)
        st, j = jget(ctx.base, q(**PERSONA_A))
        check("lazy sync 후 매칭 결과", (j.get("total"), j["counts"]["total"]), (7, 9))
        st, j = jget(ctx.base, "/api/health")
        check("lazy sync 후 health total 19", j.get("wf_services"), 19)
        check("lazy sync 후 health lastSync", j.get("lastSync"), ls.utc_iso(NOW))


def main():
    test_static_and_routes()
    test_health_config_popular()
    test_match_basic()
    test_match_rate_limit_and_cache()
    test_service_detail()
    test_sync_bootstrap_and_refresh()
    test_lazy_sync_via_http()
    print(f"\ntest_api: {passes} passed, {len(fails)} failed")
    if fails:
        print("FAILED:", fails[:30])
        sys.exit(1)


if __name__ == "__main__":
    main()
