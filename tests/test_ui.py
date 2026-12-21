#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 — 실제 Chromium UI 종단 테스트 + 대표 스크린샷.

실행:
    LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import local_server as ls  # noqa: E402
from local_server import create_server  # noqa: E402
from tests import fixtures as fx  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = ROOT / "screenshots"
SHOTS.mkdir(exist_ok=True)
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]
NOW = fx.NOW

passes = 0
fails: list[str] = []


def check(name, got, want):
    global passes
    if got == want:
        passes += 1
        print(f"  PASS {name}: {got}")
    else:
        fails.append(name)
        print(f"  FAIL {name}: {got!r} (기대 {want!r})")


def check_true(name, cond, detail=""):
    global passes
    if cond:
        passes += 1
        print(f"  PASS {name}" + (f" — {detail}" if detail else ""))
    else:
        fails.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))


def wait_until(page, expr, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if page.evaluate(expr):
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def overflow_x(page):
    return page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")


def block_ads(route):
    if any(m in route.request.url for m in ("googlesyndication.com", "doubleclick.net", "googleadservices.com", "googletagservices.com")):
        route.abort()
    else:
        route.continue_()


PERSONA_A_QUERY = "?age=28&sido=" + urllib.parse.quote("서울특별시") + "&sggu=" + urllib.parse.quote("강남구") + "&household=alone,youth&job=worker"


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wf-ui-"))
    db = tmp / "ui.db"
    srv = create_server(port=0, db_path=db, fresh=True, now_ms=NOW, gov24=fx.FakeGov24())
    conn = sqlite3.connect(db)
    rows = [ls.build_service_row(l, fx.BY_ID_COND.get(l["서비스ID"]), NOW) for l in fx.LIST_ROWS]
    ls.seed_services(conn, [r for r in rows if r])
    ls.set_sync_state(conn, {"last_full_at": str(NOW), "total": str(len(fx.LIST_ROWS)), "phase": "idle", "cursor": "1"}, NOW)
    conn.commit()
    conn.close()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            # ══════════════════════ A. 데스크톱 1440 ko-KR ══════════════════════
            print("== A. 데스크톱 1440 ko-KR ==")
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="ko-KR")
            ctx.route("**/*", block_ads)
            page = ctx.new_page()
            errs, apis = [], []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.on("request", lambda r: apis.append(r.url.split("/api/")[-1]) if "/api/" in r.url else None)

            page.goto(base + "/", wait_until="domcontentloaded")
            page.wait_for_selector("#age-input")
            check_true("data-ready", wait_until(page, "document.documentElement.getAttribute('data-ready') === '1'"))
            check_true("인기 목록 로드", wait_until(page, "document.querySelectorAll('#popular-list li').length === 8"))

            check("타이틀", page.title(), DATA["site"]["title"])
            check("h1", page.inner_text("h1"), "우리 동네 숨은 지원금·복지 찾기")
            check("초기 결과 숨김", page.is_visible("#results"), False)
            check("초기 오류 숨김", page.is_visible("#finder-error"), False)
            check("가구형태 칩 5개", page.locator("#household-chips .chip").count(), 5)
            check("직업 칩 5개", page.locator("#job-chips .chip").count(), 5)
            check("직업 기본 해당 없음", page.is_checked('input[name="job"][value="none"]'), True)
            check("시도 옵션 17개(placeholder 포함)", page.locator("#sido-select option").count(), 17)
            check("최초 시군구 옵션 1개", page.locator("#sggu-select option").count(), 1)
            check("FAQ 8개", page.locator("details.faq-item").count(), 8)
            check("가이드 단계 4개", page.locator(".guide-step").count(), 4)
            check("광고 슬롯 3개", page.locator(".ad-wrap ins.adsbygoogle").count(), 3)
            check("상단 슬롯 ID", page.get_attribute(".ad-wrap >> nth=0 >> ins", "data-ad-slot"), SLOTS["top"])
            check("중간 슬롯 ID", page.get_attribute(".ad-wrap.ad-wrap-mid ins", "data-ad-slot"), SLOTS["mid"])
            check("하단 슬롯 ID", page.get_attribute(".ad-wrap.ad-wrap-bottom ins", "data-ad-slot"), SLOTS["bottom"])
            check("인기 1위", page.inner_text("#popular-list li >> nth=0 >> .popular-open"), "근로·자녀장려금 (테스트)")
            check("01.1yeol 가이드 링크", "01.1yeol.com" in page.get_attribute("#link-guide", "href"), True)
            check("biz.1yeol 링크", page.get_attribute("#link-biz", "href"), "https://biz.1yeol.com")
            check("FAQ 펼치기 전 답변 숨김", page.is_visible(".faq-item p >> nth=0"), False)
            page.click(".faq-item summary >> nth=0")
            check("FAQ 펼침", page.is_visible(".faq-item p >> nth=0"), True)
            check("가로 넘침 없음(홈)", overflow_x(page) <= 0, True)
            page.screenshot(path=str(SHOTS / "ui-01-home.png"), full_page=False)

            # 시도 변경 → 시군구 옵션 갱신
            page.select_option("#sido-select", "부산광역시")
            check("부산 시군구 17개(전체 포함)", page.locator("#sggu-select option").count(), 17)
            page.select_option("#sido-select", "서울특별시")
            check("서울 시군구 26개(전체 포함)", page.locator("#sggu-select option").count(), 26)

            # 잘못된 나이 → 오류 배너
            page.fill("#age-input", "200")
            page.select_option("#sido-select", "서울특별시")
            page.click("#finder-submit")
            check("나이 범위 오류 표시", page.is_visible("#finder-error"), True)
            check_true("오류 문구", "0~120" in page.inner_text("#finder-error"), page.inner_text("#finder-error"))
            check("잘못된 제출 후 결과 숨김", page.is_visible("#results"), False)

            # 페르소나 A 입력
            page.fill("#age-input", "28")
            page.select_option("#sido-select", "서울특별시")
            page.select_option("#sggu-select", "강남구")
            page.locator("#household-chips label").nth(0).click()  # 1인 가구
            page.locator("#household-chips label").nth(1).click()  # 청년
            page.locator("#job-chips label").nth(0).click()        # 직장인
            check("1인가구 체크", page.is_checked('input[name="household"][value="alone"]'), True)
            check("청년 체크", page.is_checked('input[name="household"][value="youth"]'), True)
            check("직장인 선택", page.is_checked('input[name="job"][value="worker"]'), True)
            page.click("#finder-submit")
            check_true("결과 표시", wait_until(page, "!document.getElementById('results').hidden"))
            check_true("카드 7장(마감 제외)", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 7"))
            check("오류 배너 사라짐", page.is_visible("#finder-error"), False)
            check("결과 건수", page.inner_text("#result-count"), "7")
            check("기준 칩", page.locator("#result-criteria .criteria-chip").count(), 5)
            check("탭 전체 7", page.inner_text("#cnt-all"), "7")
            check("탭 추천 4", page.inner_text("#cnt-recommended"), "4")
            check("탭 마감임박 2", page.inner_text("#cnt-urgent"), "2")
            first = page.locator("#results-list .grant-card").nth(0)
            check("1순위 이름", first.locator(".grant-name").inner_text(), "서울 청년 월세 지원 (테스트)")
            check("1순위 상태 배지", first.locator(".grant-status").inner_text(), "마감 D-7")
            check("1순위 상태 클래스", first.locator(".grant-status").get_attribute("class"), "grant-status status-urgent")
            check_true("1순위 요약", "월세 부담을 덜어주는 청년 주거비 지원" in first.locator(".grant-summary").inner_text())
            tags_text = first.locator(".grant-tags").inner_text()
            check_true("1순위 태그", "1인 가구" in tags_text and "청년" in tags_text and "직장인" in tags_text and "온라인 신청" in tags_text, tags_text)
            check_true("URL 쿼리 반영", "age=28" in page.url and "household=alone%2Cyouth" in page.url, page.url)
            check("가로 넘침 없음(결과)", overflow_x(page) <= 0, True)
            page.screenshot(path=str(SHOTS / "ui-02-results.png"), full_page=False)

            # 탭 이동
            page.click('.result-tab[data-tab="recommended"]')
            check_true("추천 탭 4장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 4"))
            check("추천 탭 1순위", page.locator("#results-list .grant-name").nth(0).inner_text(), "서울 청년 월세 지원 (테스트)")
            page.click('.result-tab[data-tab="urgent"]')
            check_true("마감임박 탭 2장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 2"))
            check("마감임박 탭 1순위", page.locator("#results-list .grant-name").nth(0).inner_text(), "서울 청년 월세 지원 (테스트)")
            page.click('.result-tab[data-tab="all"]')
            check_true("전체 탭 복귀 7장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 7"))

            # 마감 포함
            page.check("#show-closed")
            check_true("마감 포함 9장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 9"))
            check("마감 포함 결과 건수", page.inner_text("#result-count"), "9")
            check("마감 카드 존재", page.locator("#results-list .grant-card.is-closed").count(), 2)
            check("마감 카드 첫 순위(12점)", page.locator("#results-list .grant-name").nth(0).inner_text(), "강남구 청년 취업 지원 (테스트)")
            page.uncheck("#show-closed")
            check_true("마감 제외 복귀 7장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 7"))

            # 북마크
            page.locator("#results-list .btn-bookmark").nth(0).click()
            check("북마크 aria-pressed", page.locator("#results-list .btn-bookmark").nth(0).get_attribute("aria-pressed"), "true")
            check("북마크 카운트 1", page.inner_text("#cnt-bookmark"), "1")
            stored = page.evaluate("() => JSON.parse(localStorage.getItem('welfare_finder_bookmarks_v1') || '[]')")
            check("localStorage 북마크 1개", len(stored), 1)
            check("localStorage 북마크 id", stored[0]["id"], "100000000001")
            page.click('.result-tab[data-tab="bookmark"]')
            check_true("관심 탭 카드 1장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 1"))
            check("관심 탭 1순위", page.locator("#results-list .grant-name").nth(0).inner_text(), "서울 청년 월세 지원 (테스트)")
            check("관심 탭 카드 마감 D-7(오늘 재계산)", page.locator("#results-list .grant-status").nth(0).inner_text(), "마감 D-7")
            page.screenshot(path=str(SHOTS / "ui-03-bookmark.png"), full_page=False)
            page.locator("#results-list .btn-bookmark").nth(0).click()
            check("관심 탭 해제 후 카운트 0", page.inner_text("#cnt-bookmark"), "0")
            check("관심 탭 해제 후 빈 안내", page.is_visible("#results-empty"), True)
            # 다시 등록 후 전체 탭 복귀
            page.click('.result-tab[data-tab="all"]')
            check_true("전체 탭 복귀(북마크 해제 상태)", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 7"))
            page.locator("#results-list .btn-bookmark").nth(0).click()
            check("북마크 재등록", page.inner_text("#cnt-bookmark"), "1")

            # 상세 모달
            page.locator("#results-list .grant-open").nth(0).click()
            check_true("모달 열림", wait_until(page, "!document.getElementById('detail-modal').hidden"))
            check_true("상세 내용 로드", wait_until(page, "document.querySelector('#modal-body .detail-title') && document.querySelector('#modal-body').textContent.includes('지원 내용')"))
            check("모달 제목", page.inner_text("#modal-title"), "서울 청년 월세 지원 (테스트)")
            check("모달 온라인 신청 링크", page.get_attribute('#modal-body a.detail-link >> nth=0', "href"), "https://youth.seoul.go.kr")
            check_true("모달 온라인 버튼 문구", "온라인 신청 바로가기" in page.inner_text("#modal-body"))
            check_true("모달 정부24 링크", "plus.gov.kr" in (page.get_attribute('#modal-body a.detail-link >> nth=1', "href") or ""))
            modal_text = page.inner_text("#modal-body")
            check_true("모달 구비서류", "임대차계약서 사본" in modal_text)
            check_true("모달 문의처", "02-1234-5678" in modal_text)
            check_true("모달 조건 코드", "만 19~39세" in modal_text and "1인가구" in modal_text)
            check_true("모달 신청기한", "2026-12-28" in modal_text)
            check("모달 열림 시 body 클래스", page.evaluate("document.body.classList.contains('modal-open')"), True)
            page.screenshot(path=str(SHOTS / "ui-04-modal.png"), full_page=False)
            page.click("#modal-close")
            check("모달 닫힘", page.is_visible("#detail-modal"), False)
            # ESC 닫기
            page.locator("#results-list .grant-open").nth(0).click()
            check_true("모달 재열림", wait_until(page, "!document.getElementById('detail-modal').hidden"))
            page.keyboard.press("Escape")
            check("ESC로 모달 닫힘", page.is_visible("#detail-modal"), False)

            # 인기 항목 모달 (근로·자녀장려금 → 상세 있음)
            page.locator("#popular-list .popular-open").nth(0).click()
            check_true("인기 모달 열림", wait_until(page, "!document.getElementById('detail-modal').hidden"))
            check_true("인기 모달 상세 로드", wait_until(page, "document.querySelector('#modal-body').textContent.includes('조세특례제한법')"))
            check("인기 모달 온라인 링크", page.get_attribute('#modal-body a.detail-link >> nth=0', "href"), "https://www.hometax.go.kr")
            page.click("#modal-backdrop", position={"x": 8, "y": 8})
            check("배경 클릭으로 모달 닫힘", page.is_visible("#detail-modal"), False)

            # 초기화 버튼
            page.click("#finder-reset")
            check("초기화 후 결과 숨김", page.is_visible("#results"), False)
            check("초기화 후 나이 비움", page.input_value("#age-input"), "")
            check("초기화 후 URL /", page.url.rstrip("/"), base)

            # URL 파라미터 자동 실행
            page.goto(base + "/" + PERSONA_A_QUERY, wait_until="domcontentloaded")
            check_true("URL 자동 결과 표시", wait_until(page, "!document.getElementById('results').hidden"))
            check_true("URL 자동 카드 7장", wait_until(page, "document.querySelectorAll('#results-list .grant-card').length === 7"))
            check("URL 자동 나이 채움", page.input_value("#age-input"), "28")
            check("URL 자동 시군구", page.input_value("#sggu-select"), "강남구")
            check("URL 자동 1인가구", page.is_checked('input[name="household"][value="alone"]'), True)
            check("URL 자동 직장인", page.is_checked('input[name="job"][value="worker"]'), True)
            check("URL 자동 1순위", page.locator("#results-list .grant-name").nth(0).inner_text(), "서울 청년 월세 지원 (테스트)")

            # 잘못된 URL 파라미터는 무시
            page.goto(base + "/?age=abc&sido=xxx", wait_until="domcontentloaded")
            check_true("잘못된 URL data-ready", wait_until(page, "document.documentElement.getAttribute('data-ready') === '1'"))
            check("잘못된 URL 결과 숨김", page.is_visible("#results"), False)
            check("잘못된 URL 오류 없음", page.is_visible("#finder-error"), False)

            check("pageerror 0 (데스크톱)", errs, [])
            check_true("API 호출 기록", any(a.startswith("match?") for a in apis) and any(a.startswith("popular") for a in apis) and any(a.startswith("service?id=") for a in apis), str(apis[:12]))
            ctx.close()

            # ══════════════════════ B. 모바일 390×844 ══════════════════════
            print("== B. 모바일 390×844 ==")
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR", is_mobile=True, has_touch=True)
            mctx.route("**/*", block_ads)
            mp = mctx.new_page()
            merrs = []
            mp.on("pageerror", lambda e: merrs.append(str(e)))
            mp.goto(base + "/", wait_until="domcontentloaded")
            mp.wait_for_selector("#age-input")
            check_true("모바일 data-ready", wait_until(mp, "document.documentElement.getAttribute('data-ready') === '1'"))
            check_true("모바일 홈 가로 넘침 0", overflow_x(mp) <= 0, str(overflow_x(mp)))
            mp.screenshot(path=str(SHOTS / "ui-05-mobile-home.png"), full_page=False)

            mp.goto(base + "/" + PERSONA_A_QUERY, wait_until="domcontentloaded")
            check_true("모바일 자동 결과", wait_until(mp, "document.querySelectorAll('#results-list .grant-card').length === 7"))
            check_true("모바일 결과 가로 넘침 0", overflow_x(mp) <= 0, str(overflow_x(mp)))
            check_true("모바일 카드 1열 폭", mp.evaluate("document.querySelector('#results-list .grant-card').getBoundingClientRect().width <= window.innerWidth"))
            mp.screenshot(path=str(SHOTS / "ui-06-mobile-results.png"), full_page=False)

            mp.locator("#results-list .grant-open").nth(0).click()
            check_true("모바일 모달 열림", wait_until(mp, "!document.getElementById('detail-modal').hidden"))
            check_true("모바일 모달 상세 로드", wait_until(mp, "document.querySelector('#modal-body').textContent.includes('지원 내용')"))
            check_true("모바일 모달 가로 넘침 0", mp.evaluate("document.querySelector('#modal-body').scrollWidth - document.querySelector('#modal-body').clientWidth <= 1"))
            mp.screenshot(path=str(SHOTS / "ui-07-mobile-modal.png"), full_page=False)
            mp.click("#modal-close")
            check("모바일 모달 닫힘", mp.is_visible("#detail-modal"), False)
            check("pageerror 0 (모바일)", merrs, [])
            mctx.close()

            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()

    print(f"\ntest_ui: {passes} passed, {len(fails)} failed")
    if fails:
        print("FAILED:", fails[:30])
        sys.exit(1)


if __name__ == "__main__":
    main()
