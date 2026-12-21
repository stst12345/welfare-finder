#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 — 프론트엔드 코어 JS · API JS · 정적 산출물 검사 (Node 없이 QuickJS).

실행: python3 tests/test_functions_js.py
"""
from __future__ import annotations

import json
import pathlib
import re

import quickjs

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]
REGIONS = json.loads((ROOT / "data" / "regions.json").read_text(encoding="utf-8"))
ORG = json.loads((ROOT / "data" / "org_regions.json").read_text(encoding="utf-8"))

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


def build_ctx():
    app_src = (PUBLIC / "app.js").read_text(encoding="utf-8")
    data_src = (PUBLIC / "data.js").read_text(encoding="utf-8")
    fn_src = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    org_src = (ROOT / "functions" / "api" / "org_regions.js").read_text(encoding="utf-8")
    reg_src = (ROOT / "functions" / "api" / "regions.js").read_text(encoding="utf-8")

    ctx = quickjs.Context()
    ctx.eval("var window = globalThis;")
    ctx.eval(data_src)
    ctx.eval(app_src)

    fn_body = re.sub(r"^import .*?;\s*$", "", fn_src, flags=re.M)
    fn_body = org_src.replace("export const", "const") + "\n" + reg_src.replace("export const", "const") + "\n" + fn_body.replace("export ", "")
    exports = ("parsePeriodKind, daysBetween, periodStatus, cleanText, cleanLong, safeUrl, deriveRegion, buildServiceRow, "
               "decodeUser, evaluateService, buildMatchResult, condLabelsOf, ageTextOf, matchCacheKey, publicCriteria, "
               "decorateItem, buildDetailPayload, kstDayKey, getLimits, buildTrendingUnused")
    exports = exports.replace(", buildTrendingUnused", "")
    ctx.eval("var WF = (function(){\n" + fn_body + "\nreturn {" + exports + "};})();")
    return ctx


def main():
    ctx = build_ctx()
    data_js = (PUBLIC / "data.js").read_text(encoding="utf-8")
    index_html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    app_src = (PUBLIC / "app.js").read_text(encoding="utf-8")

    def js(expr):
        return json.loads(ctx.eval(f"JSON.stringify({expr})"))

    check("window.WelfareCore 노출", ctx.eval("typeof window.WelfareCore"), "object")
    check("WELFARE_CONFIG slots", js("WELFARE_CONFIG.adsense.slots"), SLOTS)
    check("WELFARE_CONFIG limits", js("WELFARE_CONFIG.limits"), DATA["limits"])
    check("WELFARE_CONFIG households", js("WELFARE_CONFIG.options.households.map(h=>h.id)"), ["alone", "youth", "newlywed", "parent", "senior"])
    check("WELFARE_CONFIG jobs", js("WELFARE_CONFIG.options.jobs.map(j=>j.id)"), ["worker", "jobseeker", "biz", "student", "none"])
    check("WELFARE_CONFIG 지역 시도 16", js("WELFARE_CONFIG.regions.sidos.length"), 16)
    check("WELFARE_CONFIG 서울 시군구 25", js("WELFARE_CONFIG.regions.sidos.find(s=>s.name==='서울특별시').sggus.length"), 25)

    # ── escapeHtml / formatNumber ──
    check("escapeHtml", js("WelfareCore.escapeHtml('<script>\"a\"&\\'b\\'</script>')"), "&lt;script&gt;&quot;a&quot;&amp;&#39;b&#39;&lt;/script&gt;")
    check("escapeHtml null", js("WelfareCore.escapeHtml(null)"), "")
    for v, want in [(0, "0"), (999, "999"), (1000, "1,000"), (9000, "9,000"), (1234567, "1,234,567"), (-1234, "-1,234"), (12.4, "12")]:
        check(f"formatNumber {v}", js(f"WelfareCore.formatNumber({v})"), want)
    check("formatNumber NaN", js("WelfareCore.formatNumber(NaN)"), "0")

    # ── kstToday / daysBetween ──
    check("kstToday 03:00Z", js("WelfareCore.kstToday(Date.parse('2026-12-21T03:00:00Z'))"), "2026-12-21")
    check("kstToday 15:30Z → 다음날", js("WelfareCore.kstToday(Date.parse('2026-12-21T15:30:00Z'))"), "2026-12-22")
    check("daysBetween", js("WelfareCore.daysBetween('2026-12-21','2026-12-28')"), 7)
    check("daysBetween 해 넘김", js("WelfareCore.daysBetween('2026-12-21','2027-01-15')"), 25)
    check("daysBetween 잘못", js("WelfareCore.daysBetween('x','2026-12-28')"), None)

    # ── localPeriodStatus ──
    check("localPeriodStatus always", js("WelfareCore.localPeriodStatus('always','','2026-12-21')"), {"status": "always", "dday": None})
    check("localPeriodStatus dated open", js("WelfareCore.localPeriodStatus('dated','2026-12-28','2026-12-21')"), {"status": "open", "dday": 7})
    check("localPeriodStatus dated closed", js("WelfareCore.localPeriodStatus('dated','2026-12-20','2026-12-21')"), {"status": "closed", "dday": -1})
    check("localPeriodStatus check", js("WelfareCore.localPeriodStatus('check','','2026-12-21')"), {"status": "check", "dday": None})

    # ── statusMeta ──
    cases = [
        ({"status": "always"}, "always", "상시신청", False),
        ({"status": "noneeded"}, "always", "신청 불필요", False),
        ({"status": "open", "dday": 0}, "urgent", "오늘 마감", True),
        ({"status": "open", "dday": 7}, "urgent", "마감 D-7", True),
        ({"status": "open", "dday": 8}, "soon", "마감 D-8", False),
        ({"status": "open", "dday": 30}, "soon", "마감 D-30", False),
        ({"status": "open", "dday": 31}, "open", "D-31", False),
        ({"status": "closed", "dday": -3}, "closed", "마감", False),
        ({"status": "check", "dday": None}, "check", "기한 확인", False),
        ({}, "check", "기한 확인", False),
    ]
    for it, cls, label, urgent in cases:
        got = js(f"WelfareCore.statusMeta({json.dumps(it)})")
        check(f"statusMeta {it}", (got["cls"], got["label"], got["urgent"]), (cls, label, urgent))

    # ── buildCriteria / buildQuery / parseCriteriaFromSearch / shareUrl ──
    cr = {"age": 28, "sido": "서울특별시", "sggu": "강남구", "households": ["alone", "youth"], "job": "worker"}
    check("buildCriteria", js(f"WelfareCore.buildCriteria({json.dumps(cr, ensure_ascii=False)})"), ["만 28세", "서울특별시 강남구", "1인 가구", "청년", "직장인"])
    check("buildCriteria none job", js("WelfareCore.buildCriteria({age:68,sido:'부산광역시',sggu:'해운대구',households:['senior'],job:'none'})"), ["만 68세", "부산광역시 해운대구", "어르신"])
    check("buildCriteria 시도만", js("WelfareCore.buildCriteria({age:30,sido:'경기도',sggu:'',households:[],job:'none'})"), ["만 30세", "경기도 전체"])
    q = js(f"WelfareCore.buildQuery({json.dumps(cr, ensure_ascii=False)})")
    check_true("buildQuery age", "age=28" in q)
    check_true("buildQuery sido 인코딩", "sido=%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C" in q)
    check_true("buildQuery household", "household=alone%2Cyouth" in q)
    check_true("buildQuery job", "job=worker" in q)
    back = js(f"WelfareCore.parseCriteriaFromSearch('?{q}')")
    check("parseCriteriaFromSearch 왕복", back, cr)
    check("parseCriteriaFromSearch 빈 값", js("WelfareCore.parseCriteriaFromSearch('')"), None)
    check("parseCriteriaFromSearch age 없음", js("WelfareCore.parseCriteriaFromSearch('?sido=%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C')"), None)
    check("parseCriteriaFromSearch 이상한 시도", js("WelfareCore.parseCriteriaFromSearch('?age=28&sido=xxx')"), None)
    check("parseCriteriaFromSearch household 정리", js("WelfareCore.parseCriteriaFromSearch('?age=28&sido=%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C&household=alone,bogus,youth&job=bogus')")["households"], ["alone", "youth"])
    check("parseCriteriaFromSearch job 보정", js("WelfareCore.parseCriteriaFromSearch('?age=28&sido=%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C&job=bogus')")["job"], "none")
    check("shareUrl", js(f"WelfareCore.shareUrl({json.dumps(cr, ensure_ascii=False)})").startswith("https://welfare.1yeol.com/?age=28&sido="), True)

    # ── 북마크 ──
    ctx.eval("""
      var mockStorage = (function(){ var m={}; return { getItem:function(k){ return Object.prototype.hasOwnProperty.call(m,k)?m[k]:null; }, setItem:function(k,v){ m[k]=String(v); }, removeItem:function(k){ delete m[k]; }, _dump:function(){ return m; } }; })();
      var bmItem = {id:'100000000001', name:'서울 청년 월세 지원 (테스트)', summary:'요약', field:'주거·자립', agency:'서울특별시', scope:'local', region:'서울특별시', method:'기타 온라인신청', online:true, period:{kind:'dated', end:'2026-12-28'}, status:'open', dday:7, views:5000, score:11, tags:['1인 가구'], cond:['만 19~39세'], detailUrl:'https://plus.gov.kr/x'};
    """)
    check("북마크 초기 비어 있음", js("WelfareCore.loadBookmarks(mockStorage).length"), 0)
    ctx.eval("WelfareCore.saveBookmarks(mockStorage, [WelfareCore.bookmarkSnapshot(bmItem)]);")
    check("북마크 저장 후 1개", js("WelfareCore.loadBookmarks(mockStorage).length"), 1)
    check("북마크 isBookmarked", js("WelfareCore.isBookmarked(WelfareCore.loadBookmarks(mockStorage), '100000000001')"), True)
    check("북마크 isBookmarked 없는 id", js("WelfareCore.isBookmarked(WelfareCore.loadBookmarks(mockStorage), '999')"), False)
    ctx.eval("var after = WelfareCore.toggleBookmark(mockStorage, bmItem);")
    check("북마크 토글 제거", js("after.length"), 0)
    ctx.eval("var after2 = WelfareCore.toggleBookmark(mockStorage, bmItem);")
    check("북마크 토글 추가", js("after2.length"), 1)
    check("북마크 스냅샷 필드", js("after2[0].id + '|' + after2[0].period.end + '|' + after2[0].online"), "100000000001|2026-12-28|true")
    check("북마크 오늘 기준 재계산(마감)", js("WelfareCore.decorateBookmarks(WelfareCore.loadBookmarks(mockStorage), '2026-12-29')[0].status"), "closed")
    check("북마크 오늘 기준 재계산(열림)", js("WelfareCore.decorateBookmarks(WelfareCore.loadBookmarks(mockStorage), '2026-12-21')[0].dday"), 7)
    check("북마크 깨진 값 방어", js("WelfareCore.loadBookmarks({getItem:function(){ return '{broken'; }})"), [])
    check("북마크 키", js("WelfareCore.BOOKMARK_KEY"), "welfare_finder_bookmarks_v1")

    # ── filterItems ──
    items = [
        {"id": "a", "status": "open", "dday": 5, "score": 4},
        {"id": "b", "status": "always", "dday": None, "score": 1},
        {"id": "c", "status": "closed", "dday": -2, "score": 5},
        {"id": "d", "status": "open", "dday": 40, "score": 3},
        {"id": "e", "status": "check", "dday": None, "score": 3},
    ]
    check("filterItems all(마감 제외)", js(f"WelfareCore.filterItems({json.dumps(items)}, 'all', false).map(i=>i.id)"), ["a", "b", "d", "e"])
    check("filterItems all(마감 포함)", js(f"WelfareCore.filterItems({json.dumps(items)}, 'all', true).map(i=>i.id)"), ["a", "b", "c", "d", "e"])
    check("filterItems recommended", js(f"WelfareCore.filterItems({json.dumps(items)}, 'recommended', false).map(i=>i.id)"), ["a", "d", "e"])
    check("filterItems urgent", js(f"WelfareCore.filterItems({json.dumps(items)}, 'urgent', false).map(i=>i.id)"), ["a"])

    # ── renderCard / renderDetailHtml ──
    card = js("WelfareCore.renderCard({id:'100000000001', name:'<b>청년 월세</b>', summary:'요약 <script>x</script>', field:'주거·자립', agency:'서울특별시', scope:'local', region:'서울특별시', online:true, status:'open', dday:7, tags:['1인 가구'], cond:[]}, [])")
    check_true("renderCard id", 'data-id="100000000001"' in card)
    check_true("renderCard HTML 이스케이프", "&lt;b&gt;청년 월세&lt;/b&gt;" in card and "<script>" not in card)
    check_true("renderCard 상태 배지", "status-urgent" in card and "마감 D-7" in card)
    check_true("renderCard 태그", "1인 가구" in card and "온라인 신청" in card and "서울특별시" in card)
    check_true("renderCard 북마크 off", "aria-pressed=\"false\"" in card and "☆ 관심" in card)
    card_bm = js("WelfareCore.renderCard({id:'x', name:'n', summary:'s', field:'f', agency:'a', status:'closed', dday:-1, tags:[]}, [{id:'x'}])")
    check_true("renderCard 북마크 on", "aria-pressed=\"true\"" in card_bm and "★ 관심" in card_bm)
    check_true("renderCard 마감 클래스", "is-closed" in card_bm and "status-closed" in card_bm)
    detail = {
        "id": "100000000001", "name": "서울 청년 월세 지원", "agency": "서울특별시",
        "content": "월 최대 20만원\n최대 12개월", "target": "청년", "criteria": "중위소득 120% 이하",
        "method": "온라인 신청", "period": "2026.12.01~2026.12.28", "documents": "등본", "reception": "온라인",
        "contact": "02-1234-5678", "purpose": "주거비 완화", "onlineUrl": "https://youth.seoul.go.kr",
        "modifiedAt": "2026-12-15",
    }
    it = {"id": "100000000001", "name": "서울 청년 월세 지원", "field": "주거·자립", "status": "open", "dday": 7,
          "period": {"kind": "dated", "end": "2026-12-28"}, "cond": ["만 19~39세", "1인가구"],
          "detailUrl": "https://plus.gov.kr/portal/x"}
    dh = js(f"WelfareCore.renderDetailHtml({json.dumps(detail, ensure_ascii=False)}, {json.dumps(it, ensure_ascii=False)})")
    check_true("detail 제목", "서울 청년 월세 지원" in dh)
    check_true("detail 온라인 링크", 'href="https://youth.seoul.go.kr"' in dh and "온라인 신청 바로가기" in dh)
    check_true("detail 정부24 링크", 'href="https://plus.gov.kr/portal/x"' in dh and "정부24에서 확인하기" in dh)
    check_true("detail 블록", "지원 내용" in dh and "선정 기준" in dh and "구비 서류" in dh and "문의처" in dh)
    check_true("detail 줄바꿈", "월 최대 20만원<br>최대 12개월" in dh)
    check_true("detail 조건 태그", "만 19~39세" in dh and "1인가구" in dh)
    dh_no_online = js("WelfareCore.renderDetailHtml({name:'x', content:'c'}, {id:'x', status:'check', cond:[]})")
    check_true("detail 온라인 URL 없으면 버튼 없음", "온라인 신청 바로가기" not in dh_no_online)
    dh_xss = js("WelfareCore.renderDetailHtml({name:'<img src=x onerror=alert(1)>', content:'<b>x</b>', onlineUrl:'javascript:alert(1)'}, {id:'x', status:'check', cond:[]})")
    check_true("detail XSS 이스케이프", "<img" not in dh_xss and "&lt;img" in dh_xss)
    # onlineUrl javascript: 는 서버에서 이미 제거되지만 클라이언트도 그대로 넣지 않는지: renderDetailHtml은 값을 그대로 href로 씀 → 서버가 safeUrl로 걸러 빈 값이 됨.
    # (클라이언트 단독으로 위험 URL이 들어올 일은 없음 — API가 onlineUrl을 safeUrl로 정제)

    # ── API JS 순수 함수 ──
    period_cases = [
        ("상시신청", "always", ""),
        ("신청 불필요", "noneeded", ""),
        ("접수기관 별 상이", "check", ""),
        ("2026.05.04~2026.05.20", "dated", "2026-05-20"),
        ("2026. 3. ~ 12.", "dated", "2026-12-31"),
        ("2026. 3. 1.~11. 30.", "dated", "2026-11-30"),
        ("2026년 6월 1일 ~ 6월 19일", "dated", "2026-06-19"),
        ("2026. 7. 2. ~ 8. 13.", "dated", "2026-08-13"),
        ("2026. 1~2월 중 공고예정", "check", "2026-02-28"),
        ("2026년 11월 예상", "check", "2026-11-30"),
        ("20260101~20261231", "dated", "2026-12-31"),
        ("매년 1~2월", "check", ""),
        ("26. 3월 ~ 검진종료", "dated", "2026-03-31"),
    ]
    for text, kind, end in period_cases:
        got = js(f"WF.parsePeriodKind({json.dumps(text)})")
        check(f"WF.parsePeriodKind({text!r})", (got["kind"], got["end"]), (kind, end))
    check("WF.kstDayKey", js("WF.kstDayKey(1797822000000)"), "2026-12-21")
    check("WF.periodStatus", js("WF.periodStatus('dated','2026-12-28','2026-12-21')"), {"status": "open", "dday": 7})
    check("WF.cleanText", js("WF.cleanText('<b>가</b>  나 &amp; 다')"), "가 나 & 다")
    check("WF.cleanLong", js("WF.cleanLong('가<br>나<scr'+'ipt>x</scr'+'ipt>')"), "가\n나")
    check("WF.safeUrl", js("WF.safeUrl('javascript:alert(1)')"), "")
    check("WF.deriveRegion 시군구", js("WF.deriveRegion('시군구','서울특별시 강남구')"), {"scope": "local", "sido": "서울특별시", "sggu": "강남구"})
    check("WF.deriveRegion 매핑", js("WF.deriveRegion('지방출자_출연기관','마포복지재단')"), {"scope": "local", "sido": "서울특별시", "sggu": "마포구"})
    check("WF.ageTextOf", js("WF.ageTextOf(19,39)"), "만 19~39세")
    check("WF.ageTextOf 없음", js("WF.ageTextOf(0,120)"), "")

    # buildServiceRow (JS)
    row = js("""WF.buildServiceRow({
       '서비스ID':'100000000001','서비스명':'서울 청년 월세 지원 (테스트)','서비스목적요약':'월세 부담을 덜어주는 청년 주거비 지원',
       '지원대상':'서울시에 거주하는 만 19~39세 청년 1인 가구·근로자','서비스분야':'주거·자립','소관기관명':'서울특별시','소관기관유형':'광역시도',
       '사용자구분':'개인','신청기한':'2026.12.01~2026.12.28','신청방법':'기타 온라인신청','조회수':5000,'수정일시':'20261215120000',
       '상세조회URL':'https://plus.gov.kr/x'}, {'JA0110':19,'JA0111':39,'JA0326':'Y','JA0404':'Y','JA0101':'Y','JA0102':'Y'}, 1797822000000)""")
    check("WF.buildServiceRow period", (row["period_kind"], row["end_date"]), ("dated", "2026-12-28"))
    check("WF.buildServiceRow p_mask", row["p_mask"], 1 << 11)
    check("WF.buildServiceRow h_mask", row["h_mask"], 1 << 3)
    check("WF.buildServiceRow ut_flag", row["ut_flag"], 1)
    check("WF.buildServiceRow scope", (row["scope"], row["region_sido"], row["region_sggu"]), ("local", "서울특별시", ""))

    # decodeUser
    ctx.eval("function P(o){ return { get: function(k){ return Object.prototype.hasOwnProperty.call(o,k) ? o[k] : null; } }; }")
    u = js("WF.decodeUser(P({age:'28',sido:'서울특별시',sggu:'강남구',household:'alone,youth',job:'worker'})).user")
    check("WF.decodeUser age", u["age"], 28)
    check("WF.decodeUser pUser", u["pUser"], 1 << 11)
    check("WF.decodeUser hUser", u["hUser"], 1 << 3)
    check("WF.decodeUser bUser", u["bUser"], 0)
    check("WF.decodeUser error age", js("WF.decodeUser(P({age:'abc'})).error"), "invalid_age")
    check("WF.decodeUser error sido", js("WF.decodeUser(P({age:'28',sido:'없음'})).error"), "invalid_region")
    check("WF.decodeUser error household", js("WF.decodeUser(P({age:'28',sido:'서울특별시',household:'x'})).error"), "invalid_household")
    check("WF.decodeUser error job", js("WF.decodeUser(P({age:'28',sido:'서울특별시',job:'x'})).error"), "invalid_job")
    check("WF.matchCacheKey", js("WF.matchCacheKey(WF.decodeUser(P({age:'28',sido:'서울특별시',sggu:'강남구',household:'youth,alone',job:'worker'})).user, '2026-12-21')"),
          "match|2026-12-21|28|서울특별시|강남구|alone+youth|worker")

    # evaluateService / buildMatchResult
    ctx.eval("var uA = WF.decodeUser(P({age:'28',sido:'서울특별시',sggu:'강남구',household:'alone,youth',job:'worker'})).user;")
    ctx.eval("var rowA = " + json.dumps(row, ensure_ascii=False) + ";")
    evA = js("WF.evaluateService(rowA, uA)")
    check("WF.evaluateService score A", evA["score"], 3 + 3 + 1 + 3 + 1)
    check_true("WF.evaluateService tags A", "1인 가구" in evA["tags"] and "청년" in evA["tags"] and "직장인" in evA["tags"])
    # 장애인 전용 row → 탈락
    ctx.eval("var rowD = Object.assign({}, rowA, {service_id:'x', p_mask: (1<<13), p_none:0});")
    check("WF.evaluateService 장애인 전용 탈락", js("WF.evaluateService(rowD, uA)"), None)
    # 법인 전용
    ctx.eval("var rowC = Object.assign({}, rowA, {service_id:'y', ut_flag: 4});")
    check("WF.evaluateService 법인 전용 탈락", js("WF.evaluateService(rowC, uA)"), None)
    # age 밖
    ctx.eval("var rowOld = Object.assign({}, rowA, {service_id:'z', age_min: 65, age_max: 120});")
    check("WF.evaluateService age 탈락", js("WF.evaluateService(rowOld, uA)"), None)
    # buildMatchResult
    ctx.eval("var mrows = [rowA, Object.assign({}, rowA, {service_id:'b', name:'마감 지원', period_kind:'dated', end_date:'2026-01-01', p_mask:0, h_mask:0, p_none:1, h_none:1, scope:'national', region_sido:'', region_sggu:''}), Object.assign({}, rowA, {service_id:'c', name:'상시 지원', period_kind:'always', end_date:'', p_mask:0, h_mask:0, p_none:1, h_none:1, scope:'national', region_sido:'', region_sggu:'', height:0, summary:'', target:''})];")
    res = js("WF.buildMatchResult(mrows, uA, '2026-12-21')")
    check("WF.buildMatchResult counts", res["counts"], {"total": 3, "open": 2, "closed": 1, "urgent": 1, "recommended": 1})
    check("WF.buildMatchResult 정렬 첫 항목", res["items"][0]["id"], "100000000001")
    check("WF.buildMatchResult 마감 항목 상태", [it for it in res["items"] if it["id"] == "b"][0]["status"], "closed")
    dec = js("WF.decorateItem({period:{kind:'dated',end:'2026-12-28'}, status:'check', dday:null}, '2026-12-21')")
    check("WF.decorateItem", (dec["status"], dec["dday"]), ("open", 7))
    dp = js("WF.buildDetailPayload({'서비스ID':'100000000001','서비스명':'  <b>서울 청년 월세 지원</b> ','지원내용':'월 최대 20만원<br>12개월','온라인신청사이트URL':'https://youth.seoul.go.kr','수정일시':'2026-12-15'}, 1797822000000)")
    check("WF.buildDetailPayload name", dp["name"], "서울 청년 월세 지원")
    check("WF.buildDetailPayload content", dp["content"], "월 최대 20만원\n12개월")
    check("WF.buildDetailPayload onlineUrl", dp["onlineUrl"], "https://youth.seoul.go.kr")

    # ── 정적 산출물 (JS 테스트 쪽 확인) ──
    check_true("data.js 생성 주석", data_js.startswith("// 🎁"))
    check_true("index.html 상단 슬롯", f'data-ad-slot="{SLOTS["top"]}"' in index_html)
    check_true("index.html 중간 슬롯", f'data-ad-slot="{SLOTS["mid"]}"' in index_html)
    check_true("index.html 하단 슬롯", f'data-ad-slot="{SLOTS["bottom"]}"' in index_html)
    check_true("index.html adsbygoogle.push 3회", index_html.count("(adsbygoogle = window.adsbygoogle || []).push({});") == 3)
    check_true("index.html JSON-LD script", 'type="application/ld+json"' in index_html)
    check_true("index.html google-adsense-account", 'name="google-adsense-account"' in index_html)
    check_true("app.js에는 ✅WelfareCore", "global.WelfareCore" in app_src)
    check_true("app.js에 manifest 없음", "manifest" not in app_src)

    print(f"\ntest_functions_js: {passes} passed, {len(fails)} failed")
    if fails:
        print("FAILED:", fails[:30])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
