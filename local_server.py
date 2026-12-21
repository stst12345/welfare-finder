#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 (welfare.1yeol.com) — 로컬 D1(SQLite) 에뮬레이션 + API 서버.

Cloudflare Pages Functions(`functions/api/[[path]].js`)와 같은 엔드포인트·응답 계약을
로컬 SQLite에서 그대로 구현한다. 실제 보조금24 API 호출은 env.DATA_GO_KR_API_KEY 가 있을 때
동작하며, 테스트에서는 FakeGov24 를 주입한다.

실행:
    python3 tools/build_static.py && python3 tools/make_og.py
    python3 local_server.py --port 8794 --fresh
    python3 local_server.py --db /tmp/welfare-test.db --fresh
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import mimetypes
import os
import pathlib
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
DEFAULT_DB = ROOT / "local.db"
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))

SITE_URL = DATA["site"]["url"].rstrip("/")
ADSENSE_CLIENT = DATA["adsense"]["client"]
ADSENSE_ENABLED = bool(DATA["adsense"]["enabled"])
ADSENSE_SLOTS = dict(DATA["adsense"]["slots"])

GOV24_BASE = "https://api.odcloud.kr/api/gov24/v3"
CACHE_DAYS = 7
MATCH_CACHE_HOURS = 12
RATE_WINDOW_SEC = 600
RATE_MAX = 60
DATA_DAILY_LIMIT = 3000
SYNC_PAGE_SIZE = 150
SYNC_REFRESH_HOURS = 24
MAX_AGE = 120
MATCH_LIMIT = 24
MAX_MATCH_LIMIT = 60
URGENT_DAYS = 30
RECOMMEND_SCORE = 3
RATE_PREFIX = "welfare-finder:"
KST = timezone(timedelta(hours=9))

P_CODES = ["JA0301", "JA0302", "JA0303", "JA0313", "JA0314", "JA0315", "JA0316", "JA0317",
           "JA0318", "JA0319", "JA0320", "JA0326", "JA0327", "JA0328", "JA0329", "JA0330"]
P_LABELS = ["예비부모·난임", "임산부", "출산·입양", "농업인", "어업인", "축산업인", "임업인", "초등학생",
            "중학생", "고등학생", "대학생·대학원생", "근로자·직장인", "구직자·실업자", "장애인", "국가보훈대상자", "질병·질환자"]
H_CODES = ["JA0401", "JA0402", "JA0403", "JA0404", "JA0411", "JA0412", "JA0413", "JA0414"]
H_LABELS = ["다문화가족", "북한이탈주민", "한부모·조손가정", "1인가구", "다자녀가구", "무주택세대", "신규전입", "확대가족"]
B_CODES = ["JA1101", "JA1102", "JA1103", "JA1201", "JA1202", "JA1299", "JA2101", "JA2102",
           "JA2103", "JA2201", "JA2202", "JA2203", "JA2299"]
B_LABELS = ["예비창업자", "영업중", "생계곤란·폐업예정", "음식업", "제조업(소상공인)", "기타업종(소상공인)", "중소기업", "사회복지시설",
            "기관·단체", "제조업", "농림어업", "정보통신업", "기타업종(기업)"]
I_CODES = ["JA0201", "JA0202", "JA0203", "JA0204", "JA0205"]
I_LABELS = ["중위소득 0~50%", "중위소득 51~75%", "중위소득 76~100%", "중위소득 101~200%", "중위소득 200% 초과"]

HOUSEHOLD_IDS = ["alone", "youth", "newlywed", "parent", "senior"]
JOB_IDS = ["worker", "jobseeker", "biz", "student", "none"]
HOUSEHOLD_LABELS = {"alone": "1인 가구", "youth": "청년", "newlywed": "신혼·예비부모", "parent": "육아 중", "senior": "어르신"}
JOB_LABELS = {"worker": "직장인", "jobseeker": "구직자", "biz": "소상공인", "student": "대학생", "none": "해당 없음"}

HH_KEYWORDS = {
    "alone": ["1인가구", "1인 가구", "독거", "혼자"],
    "youth": ["청년", "청년층", "MZ", "사회초년생"],
    "newlywed": ["신혼", "예비부부", "예비부모", "결혼"],
    "parent": ["육아", "보육", "출산", "임신", "아이돌봄", "영유아", "양육", "다자녀"],
    "senior": ["노인", "어르신", "고령", "기초연금", "노후"],
}
JOB_KEYWORDS = {
    "worker": ["직장인", "근로자", "재직"],
    "jobseeker": ["구직", "취업", "실업", "일자리", "재취업"],
    "student": ["대학생", "대학원", "장학", "학자금"],
    "biz": ["소상공인", "자영업", "사업자", "창업", "소기업"],
}

HOUSEHOLD_H_BITS = {"alone": 1 << 3, "parent": 1 << 4}
HOUSEHOLD_P_BITS = {"newlywed": 1 << 0, "parent": (1 << 1) | (1 << 2)}
JOB_P_BITS = {"worker": 1 << 11, "jobseeker": 1 << 12, "student": 1 << 10}
BIZ_B_BITS = 0b111111

REGIONS = json.loads((ROOT / "data" / "regions.json").read_text(encoding="utf-8"))
ORG_REGIONS = json.loads((ROOT / "data" / "org_regions.json").read_text(encoding="utf-8"))
SIDO_NAMES = [s["name"] for s in REGIONS["sidos"]]
SGGU_BY_SIDO = {s["name"]: list(s["sggus"]) for s in REGIONS["sidos"]}

SERVICE_COLUMNS = [
    "service_id", "name", "summary", "target", "field", "agency", "agency_type", "scope",
    "region_sido", "region_sggu", "apply_method", "period_text", "period_kind", "end_date",
    "detail_url", "views", "mod_at", "age_min", "age_max", "ut_flag", "g_mask", "p_mask",
    "p_none", "h_mask", "h_none", "b_mask", "i_mask", "synced_at",
]

DEFAULT_LIMITS = {
    "cache_days": CACHE_DAYS,
    "match_cache_hours": MATCH_CACHE_HOURS,
    "rate_window_sec": RATE_WINDOW_SEC,
    "rate_max": RATE_MAX,
    "data_daily_limit": DATA_DAILY_LIMIT,
    "sync_page_size": SYNC_PAGE_SIZE,
    "sync_refresh_hours": SYNC_REFRESH_HOURS,
}


class Gov24Error(Exception):
    pass


# ───────────────────────────── 유틸 (JS와 동일 계약) ─────────────────────────────

def kst_day_key(ms: int) -> str:
    dt = _dt.datetime.fromtimestamp(ms / 1000, tz=timezone.utc) + timedelta(hours=9)
    return dt.strftime("%Y-%m-%d")


def utc_iso(ms: int) -> str:
    dt = _dt.datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def client_key(ip: str) -> str:
    return RATE_PREFIX + hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]


_ENTITIES = {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&apos;": "'", "&nbsp;": " "}


def clean_text(s, max_len: int = 0) -> str:
    t = "" if s is None else str(s)
    t = re.sub(r"<script[\s\S]*?</script>", " ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"&(amp|lt|gt|quot|#39|apos|nbsp);", lambda m: _ENTITIES.get(m.group(0).lower(), " "), t, flags=re.I)
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if max_len > 0 and len(t) > max_len:
        t = t[:max_len].strip()
    return t


def clean_long(s, max_len: int = 4000) -> str:
    t = "" if s is None else str(s)
    t = re.sub(r"<script[\s\S]*?</script>", " ", t, flags=re.I)
    t = re.sub(r"<style[\s\S]*?</style>", " ", t, flags=re.I)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"&(amp|lt|gt|quot|#39|apos|nbsp);", lambda m: _ENTITIES.get(m.group(0).lower(), " "), t, flags=re.I)
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t\x0b\x0c]+", " ", t)
    t = re.sub(r"[ \t]*\n[ \t]*", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    if max_len > 0 and len(t) > max_len:
        t = t[:max_len].strip()
    return t


def safe_url(u) -> str:
    s = ("" if u is None else str(u)).strip()
    if not re.match(r"^https?://", s, flags=re.I):
        return ""
    if len(s) > 500:
        return ""
    return s


def _last_day(y: int, m: int) -> int:
    return (_dt.date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1) - timedelta(days=1)).day


def _iso(y: int, m: int, d: int) -> str:
    return f"{y:04d}-{m:02d}-{d:02d}"


def _valid_ymd(y: int, m: int, d: int) -> str:
    if not (2000 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31):
        return ""
    try:
        _dt.date(y, m, d)
    except ValueError:
        return ""
    return _iso(y, m, d)


_HAS_YEAR = re.compile(r"(?:19|20)\d{2}|(?:^|\D)[2-9]\d\s*[.\-/년]\s*\d{1,2}")
_RE_ALWAYS = re.compile(r"상시|연중|수시|상시\s*모집")
_RE_NONEEDED = re.compile(r"신청\s*불필요|신청불요|신청\s*불요|신청\s*없음|절차가\s*없|개인\s*신청\s*절차\s*없|해당\s*없음")
_RE_UNCERTAIN = re.compile(r"매년|매년도|예정|예상|공고|추후|상반기|하반기|별도|미정|변동|협의|소진")
_RE_SAME_YEAR = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]?\s*[~∼\-]\s*(\d{1,2})\s*(?:[.\-/월]\s*(\d{1,2}))?")
_RE_FULL = re.compile(r"(20\d{2}|[2-9]\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?")
_RE_COMPACT = re.compile(r"(20\d{2})(\d{2})(\d{2})")
_RE_MONTH = re.compile(r"((?:19|20)\d{2}|[2-9]\d)\s*[.\-/년]\s*(\d{1,2})\s*월?")
_RE_YEAR = re.compile(r"((?:19|20)\d{2}|[2-9]\d)\s*년?")


def parse_period_kind(text) -> dict:
    t = clean_text(text)
    if not t:
        return {"kind": "check", "end": ""}
    if not _HAS_YEAR.search(t):
        if _RE_ALWAYS.search(t):
            return {"kind": "always", "end": ""}
        if _RE_NONEEDED.search(t):
            return {"kind": "noneeded", "end": ""}
        return {"kind": "check", "end": ""}
    uncertain = bool(_RE_UNCERTAIN.search(t))
    out: list[str] = []

    def push(iso: str):
        if iso:
            out.append(iso)

    m = _RE_SAME_YEAR.search(t)
    if m:
        y, m1, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d2 = int(m.group(4)) if m.group(4) else 0
        if 1 <= m1 <= 12 and 1 <= m2 <= 12:
            push(_valid_ymd(y, m1, 1))
            push(_valid_ymd(y, m2, d2 if d2 > 0 else _last_day(y, m2)))
    fulls = list(_RE_FULL.finditer(t))
    for m in fulls:
        y = int(m.group(1))
        if y < 100:
            y += 2000
        push(_valid_ymd(y, int(m.group(2)), int(m.group(3))))
    for m in _RE_COMPACT.finditer(t):
        push(_valid_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    # 같은 해 범위의 끝 날짜: "2026. 7. 2. ~ 8. 13." / "2026년 6월 1일 ~ 6월 19일"
    tilde = t.find("~")
    if tilde < 0:
        tilde = t.find("∼")
    if tilde >= 0 and fulls:
        after = t[tilde + 1:]
        if not re.match(r"^\s*(?:(?:19|20)\d{2}|[2-9]\d)\s*[.\-/년]", after):
            mm2 = re.match(r"^\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?", after)
            if mm2:
                y1 = int(fulls[0].group(1))
                if y1 < 100:
                    y1 += 2000
                push(_valid_ymd(y1, int(mm2.group(1)), int(mm2.group(2))))
    if not out:
        for m in _RE_MONTH.finditer(t):
            y, mo = int(m.group(1)), int(m.group(2))
            if y < 100:
                y += 2000
            if 1 <= mo <= 12:
                push(_valid_ymd(y, mo, _last_day(y, mo)))
    if not out:
        for m in _RE_YEAR.finditer(t):
            y = int(m.group(1))
            if y < 100:
                y += 2000
            push(_valid_ymd(y, 12, 31))
    if not out:
        return {"kind": "check", "end": ""}
    out.sort()
    end = out[-1]
    if uncertain:
        return {"kind": "check", "end": end}
    return {"kind": "dated", "end": end}


def days_between(from_iso: str, to_iso: str):
    try:
        a = _dt.date.fromisoformat(from_iso[:10])
        b = _dt.date.fromisoformat(to_iso[:10])
    except (ValueError, TypeError):
        return None
    return (b - a).days


def period_status(kind: str, end_date: str, today_iso: str) -> dict:
    if kind == "always":
        return {"status": "always", "dday": None}
    if kind == "noneeded":
        return {"status": "noneeded", "dday": None}
    if kind == "dated" and end_date:
        d = days_between(today_iso, end_date)
        if d is None:
            return {"status": "check", "dday": None}
        return {"status": "open", "dday": d} if d >= 0 else {"status": "closed", "dday": d}
    return {"status": "check", "dday": None}


def derive_region(agency_type, agency) -> dict:
    t = "" if agency_type is None else str(agency_type)
    org = clean_text(agency)
    if t in ("시군구", "광역시도"):
        parts = org.split(" ")
        sido = parts[0] if parts and parts[0] else ""
        sggu = " ".join(parts[1:]) if t == "시군구" else ""
        return {"scope": "local", "sido": sido, "sggu": sggu}
    if t in ("지방출자_출연기관", "지방공기업"):
        mapped = ORG_REGIONS.get(org)
        if mapped and mapped[0]:
            return {"scope": "local", "sido": mapped[0], "sggu": mapped[1] if len(mapped) > 1 else ""}
    return {"scope": "national", "sido": "", "sggu": ""}


def _num(v, default=0) -> float:
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return float(v) if v == v else default
    s = str(v if v is not None else "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return default


def build_service_row(list_row: dict, cond_row: dict | None, now_ms: int) -> dict | None:
    r = list_row or {}
    c = cond_row or {}
    service_id = str(r.get("서비스ID") or "").strip()
    if not service_id:
        return None
    name = clean_text(r.get("서비스명"), 200)
    summary = clean_text(r.get("서비스목적요약"), 220)
    if not summary or summary == "상동" or len(summary) < 4:
        summary = clean_text(r.get("지원내용") or r.get("지원대상") or "", 220)
    target = clean_text(r.get("지원대상"), 600)
    field = clean_text(r.get("서비스분야"), 40)
    agency = clean_text(r.get("소관기관명"), 80)
    agency_type = clean_text(r.get("소관기관유형"), 40)
    reg = derive_region(agency_type, agency)
    apply_method = clean_text(r.get("신청방법"), 120)
    period_text = clean_text(r.get("신청기한"), 140)
    pk = parse_period_kind(period_text)
    detail_url = safe_url(r.get("상세조회URL"))
    views = max(0, int(round(_num(str(r.get("조회수") or "0").replace(",", ""), 0))))
    mod_at = clean_text(r.get("수정일시"), 20)

    ut = str(r.get("사용자구분") or "")
    ut_flag = 0
    if "개인" in ut or "가구" in ut:
        ut_flag |= 1
    if "소상공인" in ut:
        ut_flag |= 2
    if "법인" in ut:
        ut_flag |= 4

    g_mask = 0
    if c.get("JA0101") == "Y":
        g_mask |= 1
    if c.get("JA0102") == "Y":
        g_mask |= 2

    age_min = _num(c.get("JA0110"), 0)
    age_min = int(age_min) if age_min >= 0 else 0
    age_max = _num(c.get("JA0111"), 0)
    if age_max <= 0 or age_max > MAX_AGE:
        age_max = MAX_AGE
    age_max = int(age_max)
    if age_max < age_min:
        age_max = MAX_AGE

    p_mask = 0
    for i, code in enumerate(P_CODES):
        if c.get(code) == "Y":
            p_mask |= 1 << i
    h_mask = 0
    for i, code in enumerate(H_CODES):
        if c.get(code) == "Y":
            h_mask |= 1 << i
    b_mask = 0
    for i, code in enumerate(B_CODES):
        if c.get(code) == "Y":
            b_mask |= 1 << i
    i_mask = 0
    for i, code in enumerate(I_CODES):
        if c.get(code) == "Y":
            i_mask |= 1 << i

    return {
        "service_id": service_id,
        "name": name,
        "summary": summary,
        "target": target,
        "field": field,
        "agency": agency,
        "agency_type": agency_type,
        "scope": reg["scope"],
        "region_sido": reg["sido"],
        "region_sggu": reg["sggu"],
        "apply_method": apply_method,
        "period_text": period_text,
        "period_kind": pk["kind"],
        "end_date": pk["end"] or "",
        "detail_url": detail_url,
        "views": views,
        "mod_at": mod_at,
        "age_min": age_min,
        "age_max": age_max,
        "ut_flag": ut_flag,
        "g_mask": g_mask,
        "p_mask": p_mask,
        "p_none": 1 if c.get("JA0322") == "Y" else 0,
        "h_mask": h_mask,
        "h_none": 1 if c.get("JA0410") == "Y" else 0,
        "b_mask": b_mask,
        "i_mask": i_mask,
        "synced_at": now_ms or 0,
    }


def service_row_params(row: dict) -> tuple:
    return tuple(row.get(k) for k in SERVICE_COLUMNS)


# ───────────────────────── 사용자 조건 해석 ─────────────────────────

def _param(params, key: str) -> str:
    if params is None:
        return ""
    if isinstance(params, dict) and not hasattr(params, "getlist"):
        v = params.get(key)
        if isinstance(v, (list, tuple)):
            return str(v[0]) if v else ""
        return "" if v is None else str(v)
    try:
        v = params.get(key)
    except Exception:
        return ""
    if isinstance(v, (list, tuple)):
        return str(v[0]) if v else ""
    return "" if v is None else str(v)


def decode_user(params) -> dict:
    age_raw = _param(params, "age").strip()
    if not re.match(r"^\d{1,3}$", age_raw or ""):
        return {"error": "invalid_age", "message": "나이는 0~120 사이 숫자로 입력해 주세요."}
    age = int(age_raw)
    if age < 0 or age > MAX_AGE:
        return {"error": "invalid_age", "message": "나이는 0~120 사이 숫자로 입력해 주세요."}
    sido = _param(params, "sido").strip()
    if sido not in SIDO_NAMES:
        return {"error": "invalid_region", "message": "시/도를 선택해 주세요."}
    sggu = _param(params, "sggu").strip()
    if sggu in ("전체", "all"):
        sggu = ""
    if sggu and sggu not in SGGU_BY_SIDO.get(sido, []):
        return {"error": "invalid_region", "message": "선택한 시/도에 없는 시/군/구예요."}
    households: list[str] = []
    for part in _param(params, "household").split(","):
        h = part.strip()
        if not h:
            continue
        if h not in HOUSEHOLD_IDS:
            return {"error": "invalid_household", "message": "가구형태 선택값이 올바르지 않아요."}
        if h not in households:
            households.append(h)
    job = _param(params, "job").strip() or "none"
    if job not in JOB_IDS:
        return {"error": "invalid_job", "message": "직업/상황 선택값이 올바르지 않아요."}
    p_user = 0
    h_user = 0
    for h in households:
        if h in HOUSEHOLD_P_BITS:
            p_user |= HOUSEHOLD_P_BITS[h]
        if h in HOUSEHOLD_H_BITS:
            h_user |= HOUSEHOLD_H_BITS[h]
    if job in JOB_P_BITS:
        p_user |= JOB_P_BITS[job]
    return {"user": {
        "age": age, "sido": sido, "sggu": sggu, "households": households, "job": job,
        "pUser": p_user, "hUser": h_user, "bUser": BIZ_B_BITS if job == "biz" else 0,
    }}


def match_cache_key(user: dict, day: str) -> str:
    hh = "+".join(sorted(user.get("households") or []))
    return "|".join(["match", day or "", str(user["age"]), user["sido"], user.get("sggu") or "-", hh or "-", user["job"]])


def age_text_of(age_min: int, age_max: int) -> str:
    lo = age_min > 0
    hi = age_max < MAX_AGE
    if lo and hi:
        return f"만 {age_min}~{age_max}세"
    if lo:
        return f"만 {age_min}세 이상"
    if hi:
        return f"만 {age_max}세 이하"
    return ""


def cond_labels_of(row: dict) -> list[str]:
    out: list[str] = []
    at = age_text_of(row["age_min"], row["age_max"])
    if at:
        out.append(at)
    if row.get("g_mask") in (1, 2):
        out.append("남성" if row["g_mask"] == 1 else "여성")
    if row.get("p_mask") and not row.get("p_none"):
        for i, lab in enumerate(P_LABELS):
            if row["p_mask"] & (1 << i):
                out.append(lab)
    if row.get("h_mask") and not row.get("h_none"):
        for i, lab in enumerate(H_LABELS):
            if row["h_mask"] & (1 << i):
                out.append(lab)
    if row.get("b_mask"):
        for i, lab in enumerate(B_LABELS):
            if row["b_mask"] & (1 << i):
                out.append(lab)
    if row.get("i_mask") and row["i_mask"] != 31:
        for i, lab in enumerate(I_LABELS):
            if row["i_mask"] & (1 << i):
                out.append(lab)
    return out[:10]


def evaluate_service(row: dict, user: dict) -> dict | None:
    ut = int(row.get("ut_flag") or 0)
    if user["job"] == "biz":
        if not (ut & 1) and not (ut & 2):
            return None
    elif not (ut & 1):
        return None
    if user["age"] < row["age_min"] or user["age"] > row["age_max"]:
        return None
    p_mask = int(row.get("p_mask") or 0)
    h_mask = int(row.get("h_mask") or 0)
    b_mask = int(row.get("b_mask") or 0)
    if p_mask and not row.get("p_none") and not (p_mask & user["pUser"]):
        return None
    if h_mask and not row.get("h_none") and not (h_mask & user["hUser"]):
        return None
    if b_mask:
        if user["job"] != "biz":
            return None
        if not (b_mask & user["bUser"]):
            return None

    score = 0
    tags: list[str] = []
    if p_mask and not row.get("p_none") and (p_mask & user["pUser"]):
        score += 3
    if h_mask and not row.get("h_none") and (h_mask & user["hUser"]):
        score += 3
    if b_mask and (b_mask & user["bUser"]):
        score += 3
    if row["age_min"] > 0 or row["age_max"] < MAX_AGE:
        score += 1

    text = (str(row.get("name") or "") + " " + str(row.get("summary") or "") + " " + str(row.get("target") or "")).lower()
    kw_hit = 0
    for h in user["households"]:
        if any(k.lower() in text for k in HH_KEYWORDS.get(h, [])):
            kw_hit += 1
            label = HOUSEHOLD_LABELS[h]
            if label not in tags:
                tags.append(label)
    if user["job"] != "none":
        if any(k.lower() in text for k in JOB_KEYWORDS.get(user["job"], [])):
            kw_hit += 1
            label = JOB_LABELS[user["job"]]
            if label not in tags:
                tags.append(label)
    score += min(4, kw_hit)

    if row.get("scope") == "local":
        score += 2 if row.get("region_sggu") else 1

    at = age_text_of(row["age_min"], row["age_max"])
    if at and len(tags) < 3:
        tags.insert(0, at)
    return {"score": score, "tags": tags[:4]}


def _status_weight(status: str) -> int:
    if status in ("always", "open"):
        return 0
    if status in ("check", "noneeded"):
        return 1
    return 2


def build_match_result(rows: list[dict], user: dict, today_iso: str) -> dict:
    items = []
    for row in rows or []:
        ev = evaluate_service(row, user)
        if not ev:
            continue
        st = period_status(row.get("period_kind") or "check", row.get("end_date") or "", today_iso)
        online = "온라인" in str(row.get("apply_method") or "")
        items.append({
            "id": row["service_id"],
            "name": row["name"],
            "summary": row["summary"],
            "field": row["field"],
            "agency": row["agency"],
            "scope": row["scope"],
            "region": (row["region_sido"] + (" " + row["region_sggu"] if row["region_sggu"] else "")) if row.get("scope") == "local" else "",
            "method": row["apply_method"],
            "online": online,
            "period": {"kind": row["period_kind"], "end": row.get("end_date") or ""},
            "status": st["status"],
            "dday": st["dday"],
            "views": int(row.get("views") or 0),
            "score": ev["score"],
            "tags": ev["tags"],
            "cond": cond_labels_of(row),
            "detailUrl": row.get("detail_url") or "",
        })
    items.sort(key=lambda it: (
        -it["score"],
        _status_weight(it["status"]),
        it["dday"] if (it["status"] == "open" and it["dday"] is not None) else 9999,
        -it["views"],
        it["name"],
    ))
    counts = {"total": len(items), "open": 0, "closed": 0, "urgent": 0, "recommended": 0}
    for it in items:
        if it["status"] == "closed":
            counts["closed"] += 1
        else:
            counts["open"] += 1
            if it["status"] == "open" and it["dday"] is not None and it["dday"] <= URGENT_DAYS:
                counts["urgent"] += 1
            if it["score"] >= RECOMMEND_SCORE:
                counts["recommended"] += 1
    return {"items": items, "counts": counts}


def decorate_item(it: dict, today_iso: str) -> dict:
    p = it.get("period") or {}
    st = period_status(p.get("kind") or "check", p.get("end") or "", today_iso)
    out = dict(it)
    out["status"] = st["status"]
    out["dday"] = st["dday"]
    return out


def build_detail_payload(d: dict, now_ms: int) -> dict:
    row = d or {}
    return {
        "id": str(row.get("서비스ID") or ""),
        "name": clean_text(row.get("서비스명"), 200),
        "purpose": clean_long(row.get("서비스목적")),
        "target": clean_long(row.get("지원대상")),
        "criteria": clean_long(row.get("선정기준")),
        "content": clean_long(row.get("지원내용")),
        "method": clean_long(row.get("신청방법")),
        "period": clean_long(row.get("신청기한"), 400),
        "documents": clean_long(row.get("구비서류"), 2000),
        "contact": clean_long(row.get("문의처") or row.get("전화문의") or "", 600),
        "reception": clean_long(row.get("접수기관명") or row.get("접수기관") or "", 300),
        "onlineUrl": safe_url(row.get("온라인신청사이트URL")),
        "law": clean_long(row.get("법령"), 500),
        "agency": clean_text(row.get("소관기관명"), 80),
        "modifiedAt": clean_text(row.get("수정일시"), 20),
        "fetchedAt": utc_iso(now_ms or int(time.time() * 1000)),
    }


def public_criteria(user: dict) -> dict:
    return {
        "age": user["age"], "sido": user["sido"], "sggu": user.get("sggu") or "",
        "households": list(user.get("households") or []), "job": user["job"],
    }


# ───────────────────────── 보조금24 클라이언트 ─────────────────────────

class Gov24Client:
    """실제 보조금24 API 호출 (env.DATA_GO_KR_API_KEY)."""

    def __init__(self, key: str | None = None, timeout: float = 30.0, base: str = GOV24_BASE):
        self.key = key if key is not None else os.environ.get("DATA_GO_KR_API_KEY", "")
        self.timeout = timeout
        self.base = base

    def configured(self) -> bool:
        return bool(self.key)

    def _get(self, path: str, params: dict) -> dict:
        q = urllib.parse.urlencode(params, quote_via=urllib.parse.quote, safe="")
        url = f"{self.base}/{path}?{q}&serviceKey={urllib.parse.quote(self.key, safe='')}"
        try:
            with urllib.request.urlopen(url, timeout=self.timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            raise Gov24Error(f"http_{e.code}") from e
        except Exception as e:  # noqa: BLE001
            raise Gov24Error(str(e)) from e
        try:
            return json.loads(body.decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            raise Gov24Error("bad_json") from e

    def service_list(self, page: int, per_page: int) -> dict:
        return self._get("serviceList", {"page": page, "perPage": per_page})

    def support_conditions(self, page: int, per_page: int) -> dict:
        return self._get("supportConditions", {"page": page, "perPage": per_page})

    def service_detail(self, service_id: str) -> dict:
        return self._get("serviceDetail", {"page": 1, "perPage": 1, "cond[서비스ID::EQ]": service_id})


# ───────────────────────── DB ─────────────────────────

def init_db(db_path: pathlib.Path, fresh: bool = False) -> None:
    if fresh and db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        sql = (ROOT / "schema.sql").read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.commit()
    finally:
        conn.close()


def seed_services(conn: sqlite3.Connection, rows: list[dict]) -> int:
    """테스트·로컬 프리뷰용: build_service_row 결과(dict) 목록을 wf_services에 upsert."""
    cols = SERVICE_COLUMNS
    sql = (
        "INSERT INTO wf_services (" + ", ".join(cols) + ") VALUES (" + ", ".join("?" for _ in cols) + ") "
        "ON CONFLICT(service_id) DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in cols if c != "service_id")
    )
    conn.executemany(sql, [service_row_params(r) for r in rows])
    conn.commit()
    return len(rows)


def read_sync_state(conn: sqlite3.Connection) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT key, value FROM wf_sync_state").fetchall()}


def set_sync_state(conn: sqlite3.Connection, pairs: dict, now_ms: int) -> None:
    for k, v in pairs.items():
        conn.execute(
            "INSERT INTO wf_sync_state (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (k, str(v), now_ms),
        )


def get_api_usage(conn: sqlite3.Connection, day: str, source: str) -> int:
    row = conn.execute("SELECT calls FROM wf_api_usage WHERE day = ? AND source = ?", (day, source)).fetchone()
    return int(row[0] or 0) if row else 0


def add_api_usage(conn: sqlite3.Connection, day: str, source: str, delta: int) -> None:
    conn.execute(
        "INSERT INTO wf_api_usage (day, source, calls) VALUES (?, ?, ?) "
        "ON CONFLICT(day, source) DO UPDATE SET calls = calls + ?",
        (day, source, delta, delta),
    )


_UPSERT_SQL = (
    "INSERT INTO wf_services (" + ", ".join(SERVICE_COLUMNS) + ") VALUES (" + ", ".join("?" for _ in SERVICE_COLUMNS) + ") "
    "ON CONFLICT(service_id) DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in SERVICE_COLUMNS if c != "service_id")
)


def sync_chunk_core(conn: sqlite3.Connection, gov24, phase: str, cursor: int, now_ms: int, limits: dict) -> dict:
    if gov24 is None or not gov24.configured():
        raise Gov24Error("not_configured")
    per_page = int(limits["sync_page_size"])
    j_l = gov24.service_list(cursor, per_page)
    j_c = gov24.support_conditions(cursor, per_page)
    lst = j_l.get("data") if isinstance(j_l, dict) else None
    cnd = j_c.get("data") if isinstance(j_c, dict) else None
    lst = lst if isinstance(lst, list) else []
    cnd = cnd if isinstance(cnd, list) else []
    cond_map = {}
    for c in cnd:
        sid = str((c or {}).get("서비스ID") or "").strip()
        if sid:
            cond_map[sid] = c
    matched = sum(1 for lr in lst if str((lr or {}).get("서비스ID") or "").strip() in cond_map)
    if lst and matched < math.ceil(len(lst) * 0.9):
        raise Gov24Error("condition_alignment_mismatch")

    rows = []
    for lr in lst:
        sid = str((lr or {}).get("서비스ID") or "").strip()
        if not sid:
            continue
        row = build_service_row(lr, cond_map.get(sid), now_ms)
        if row:
            rows.append(row)
    if rows:
        conn.executemany(_UPSERT_SQL, [service_row_params(r) for r in rows])

    total = int(j_l.get("totalCount") or 0) if isinstance(j_l, dict) else 0
    pages = max(1, math.ceil(total / per_page)) if total else 1
    is_last = cursor >= pages or (len(lst) > 0 and len(lst) < per_page)
    day = kst_day_key(now_ms)
    if is_last:
        set_sync_state(conn, {"phase": "idle", "cursor": "1", "last_full_at": str(now_ms), "total": str(total), "last_error": ""}, now_ms)
    else:
        set_sync_state(conn, {"phase": phase, "cursor": str(cursor + 1), "total": str(total), "last_error": ""}, now_ms)
    add_api_usage(conn, day, "gov24", 2)
    conn.execute("DELETE FROM wf_api_usage WHERE day < ?", (kst_day_key(now_ms - 14 * 86400000),))
    conn.commit()
    return {"phase": phase, "cursor": cursor, "pages": pages, "total": total, "written": len(rows), "isLast": is_last}


def maybe_sync(conn: sqlite3.Connection, gov24, now_ms: int, limits: dict) -> dict:
    st = read_sync_state(conn)
    phase = st.get("phase") or "idle"
    cursor = int(st.get("cursor") or "1") if str(st.get("cursor") or "1").isdigit() else 1
    last_full = int(st.get("last_full_at") or 0) if str(st.get("last_full_at") or "0").isdigit() else 0
    if phase == "idle":
        if not last_full:
            phase, cursor = "bootstrap", 1
        elif now_ms - last_full > int(limits["sync_refresh_hours"]) * 3600 * 1000:
            phase, cursor = "refresh", 1
        else:
            return {"skipped": "fresh"}
    if int(st.get("lock_until") or 0) > now_ms:
        return {"skipped": "locked"}
    day = kst_day_key(now_ms)
    if get_api_usage(conn, day, "gov24") + 2 > int(limits["data_daily_limit"]):
        return {"skipped": "daily_limit"}
    if gov24 is None or not gov24.configured():
        return {"skipped": "not_configured"}
    set_sync_state(conn, {"lock_until": str(now_ms + 15000), "phase": phase}, now_ms)
    conn.commit()
    try:
        out = sync_chunk_core(conn, gov24, phase, cursor, now_ms, limits)
        set_sync_state(conn, {"lock_until": "0"}, now_ms)
        conn.commit()
        return out
    except Exception as e:  # noqa: BLE001
        set_sync_state(conn, {"lock_until": "0", "last_error": str(e)[:200]}, now_ms)
        conn.commit()
        return {"error": str(e)}


# ───────────────────────── 서버 ─────────────────────────

class WelfareServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, db_path: pathlib.Path, adsense_enabled: bool = True,
                 runtime: str = "local-sqlite", fail_mode: str | None = None, quiet: bool = True,
                 now_ms: int | None = None, gov24=None, sync_enabled: bool = False,
                 limits: dict | None = None):
        self.db_path = db_path
        self.adsense_enabled = adsense_enabled
        self.runtime = runtime
        self.fail_mode = fail_mode  # None | 'match' | 'service' | 'popular' | 'health' | 'all'
        self.quiet = quiet
        self.now_ms = now_ms
        self.gov24 = gov24 if gov24 is not None else Gov24Client()
        self.sync_enabled = sync_enabled
        self.limits = dict(DEFAULT_LIMITS)
        if limits:
            self.limits.update(limits)
        super().__init__(addr, Handler)


class Handler(SimpleHTTPRequestHandler):
    server: WelfareServer

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def log_message(self, fmt, *args):
        if not getattr(self.server, "quiet", True):
            super().log_message(fmt, *args)

    def _now_ms(self) -> int:
        if self.server.now_ms is not None:
            return int(self.server.now_ms)
        return int(time.time() * 1000)

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.server.db_path, timeout=15)

    def _fail(self, mode: str) -> bool:
        fm = self.server.fail_mode
        return fm == "all" or fm == mode

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def do_GET(self):
        path = self._path()
        if path.startswith("/api/"):
            self._api_get(path[len("/api/"):].strip("/"), urllib.parse.urlsplit(self.path).query)
            return
        self._serve_static(path)

    def do_HEAD(self):
        path = self._path()
        if path.startswith("/api/"):
            self._api_get(path[len("/api/"):].strip("/"), urllib.parse.urlsplit(self.path).query, head=True)
            return
        self._serve_static(path, head=True)

    def do_POST(self):
        path = self._path()
        if path.startswith("/api/"):
            name = path[len("/api/"):].strip("/")
            if name in ("health", "config", "match", "service", "popular"):
                self._send_json({"ok": False, "error": "method_not_allowed"}, 405)
            else:
                self._send_json({"ok": False, "error": "not_found"}, 404)
            return
        self._send_json({"ok": False, "error": "not_found"}, 404)

    def _client_ip(self) -> str:
        hdr = self.headers.get("CF-Connecting-IP") or ""
        if not hdr:
            xff = self.headers.get("X-Forwarded-For") or ""
            hdr = xff.split(",")[0].strip() if xff else ""
        return hdr or self.client_address[0] or "unknown"

    def _maybe_sync_bg(self, conn: sqlite3.Connection):
        if self.server.sync_enabled and self.server.gov24 is not None:
            try:
                maybe_sync(conn, self.server.gov24, self._now_ms(), self.server.limits)
            except Exception:  # noqa: BLE001
                pass

    def _api_get(self, name: str, query: str = "", head: bool = False):
        if name == "health":
            try:
                if self._fail("health"):
                    raise sqlite3.OperationalError("simulated")
                conn = self._db()
                try:
                    conn.execute("SELECT 1").fetchone()
                    st = read_sync_state(conn)
                finally:
                    conn.close()
                self._send_json({
                    "ok": True, "db": "ok", "runtime": self.server.runtime,
                    "wf_services": int(st.get("total") or 0),
                    "phase": st.get("phase") or "idle",
                    "cursor": int(st.get("cursor") or 1) if str(st.get("cursor") or "1").isdigit() else 1,
                    "lastSync": utc_iso(int(st["last_full_at"])) if str(st.get("last_full_at") or "0").isdigit() and int(st.get("last_full_at") or 0) else None,
                    "lastError": st.get("last_error") or "",
                })
            except Exception:
                self._send_json({"ok": False, "db": "error", "runtime": self.server.runtime}, 500)
            return

        if name == "config":
            try:
                conn = self._db()
                try:
                    st = read_sync_state(conn)
                    last_full = int(st.get("last_full_at") or 0) if str(st.get("last_full_at") or "0").isdigit() else 0
                    self._send_json({
                        "ok": True,
                        "siteUrl": SITE_URL,
                        "adsense": {"enabled": self.server.adsense_enabled, "client": ADSENSE_CLIENT, "slots": ADSENSE_SLOTS},
                        "limits": {
                            "cacheDays": self.server.limits["cache_days"],
                            "matchCacheHours": self.server.limits["match_cache_hours"],
                            "rateWindowSec": self.server.limits["rate_window_sec"],
                            "rateMax": self.server.limits["rate_max"],
                            "dataDailyLimit": self.server.limits["data_daily_limit"],
                            "syncRefreshHours": self.server.limits["sync_refresh_hours"],
                            "maxAge": MAX_AGE,
                            "matchLimit": MATCH_LIMIT,
                            "maxMatchLimit": MAX_MATCH_LIMIT,
                            "urgentDays": URGENT_DAYS,
                            "recommendScore": RECOMMEND_SCORE,
                        },
                        "sync": {
                            "total": int(st.get("total") or 0),
                            "lastSync": utc_iso(last_full) if last_full else None,
                            "phase": st.get("phase") or "idle",
                        },
                    })
                finally:
                    conn.close()
            except Exception:
                self._send_json({"ok": False, "error": "server_error"}, 500)
            return

        if name == "match":
            self._api_match(query)
            return

        if name == "service":
            self._api_service(query)
            return

        if name == "popular":
            self._api_popular()
            return

        self._send_json({"ok": False, "error": "not_found"}, 404)

    def _api_popular(self):
        try:
            if self._fail("popular"):
                raise sqlite3.OperationalError("simulated")
            conn = self._db()
            try:
                today = kst_day_key(self._now_ms())
                rows = conn.execute(
                    "SELECT service_id, name, summary, field, agency, scope, region_sido, region_sggu, apply_method, "
                    "period_kind, end_date, views FROM wf_services WHERE (ut_flag & 1) != 0 ORDER BY views DESC LIMIT 8"
                ).fetchall()
            finally:
                conn.close()
            items = []
            for r in rows:
                st = period_status(r[9], r[10] or "", today)
                items.append({
                    "id": r[0], "name": r[1], "summary": r[2], "field": r[3], "agency": r[4],
                    "scope": r[5],
                    "region": (r[6] + (" " + r[7] if r[7] else "")) if r[5] == "local" else "",
                    "status": st["status"], "dday": st["dday"],
                    "period": {"kind": r[9], "end": r[10] or ""},
                    "views": int(r[11] or 0), "online": "온라인" in str(r[8] or ""),
                })
            self._send_json({"ok": True, "day": today, "items": items})
        except Exception:
            self._send_json({"ok": False, "error": "server_error"}, 500)

    def _slice(self, payload: dict, today: str, params: dict) -> dict:
        try:
            offset = max(0, int(_param(params, "offset") or 0))
        except ValueError:
            offset = 0
        try:
            limit = int(_param(params, "limit") or MATCH_LIMIT)
        except ValueError:
            limit = MATCH_LIMIT
        limit = min(MAX_MATCH_LIMIT, max(1, limit))
        tab_raw = (_param(params, "tab") or "all").lower()
        tab = tab_raw if tab_raw in ("recommended", "urgent") else "all"
        ic = _param(params, "includeClosed") or ""
        include_closed = ic in ("1", "true")
        all_items = [decorate_item(it, today) for it in (payload.get("items") or [])]
        if not include_closed:
            all_items = [it for it in all_items if it.get("status") != "closed"]
        if tab == "recommended":
            all_items = [it for it in all_items if int(it.get("score") or 0) >= RECOMMEND_SCORE]
        elif tab == "urgent":
            all_items = [it for it in all_items if it.get("status") == "open" and it.get("dday") is not None and it["dday"] <= URGENT_DAYS]
        total = len(all_items)
        items = all_items[offset:offset + limit]
        return {
            "items": items, "offset": offset, "limit": limit, "total": total,
            "hasMore": offset + limit < total, "counts": payload.get("counts") or {}, "tab": tab,
        }

    def _api_match(self, query: str):
        try:
            params = urllib.parse.parse_qs(query, keep_blank_values=True)
            decoded = decode_user({k: (v[0] if v else "") for k, v in params.items()})
            if "error" in decoded:
                self._send_json({"ok": False, "error": decoded["error"], "message": decoded["message"]}, 400)
                return
            user = decoded["user"]
            if self._fail("match"):
                raise sqlite3.OperationalError("simulated")
            now_ms = self._now_ms()
            today = kst_day_key(now_ms)
            limits = self.server.limits
            conn = self._db()
            try:
                ck = client_key(self._client_ip())
                window_start = now_ms - limits["rate_window_sec"] * 1000
                used = conn.execute(
                    "SELECT COUNT(*) FROM wf_rate_events WHERE client_key = ? AND created_at >= ?", (ck, window_start)
                ).fetchone()[0]
                if used >= limits["rate_max"]:
                    oldest = conn.execute(
                        "SELECT MIN(created_at) FROM wf_rate_events WHERE client_key = ? AND created_at >= ?", (ck, window_start)
                    ).fetchone()[0]
                    base = int(oldest or window_start)
                    retry = max(1, int((base + limits["rate_window_sec"] * 1000 - now_ms + 999) // 1000))
                    self._send_json({
                        "ok": False, "error": "rate_limited",
                        "message": f"짧은 시간에 너무 많이 찾았어요. {max(1, (retry + 59) // 60)}분 뒤에 다시 시도해 주세요.",
                        "retryAfterSec": retry,
                    }, 429)
                    return
                conn.execute("INSERT INTO wf_rate_events (client_key, created_at) VALUES (?, ?)", (ck, now_ms))
                conn.execute("DELETE FROM wf_rate_events WHERE created_at < ?", (now_ms - 24 * 3600 * 1000,))
                conn.commit()

                ck_key = match_cache_key(user, today)
                row = conn.execute("SELECT payload FROM wf_match_cache WHERE cache_key = ? AND expires_at > ?", (ck_key, now_ms)).fetchone()
                if row is not None:
                    try:
                        payload = json.loads(row[0])
                    except Exception:
                        payload = None
                    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
                        self._maybe_sync_bg(conn)
                        out = {"ok": True, "cached": True, "criteria": public_criteria(user)}
                        out.update(self._slice(payload, today, params))
                        self._send_json(out)
                        return

                ut_mask = 3 if user["job"] == "biz" else 1
                sggu = user.get("sggu") or ""
                region_cond = (
                    "(region_sido = '' OR (region_sido = ? AND (region_sggu = '' OR region_sggu = ?)))"
                    if sggu else "(region_sido = '' OR region_sido = ?)"
                )
                sql = (
                    "SELECT service_id, name, summary, target, field, agency, agency_type, scope, region_sido, region_sggu, "
                    "apply_method, period_kind, end_date, detail_url, views, age_min, age_max, ut_flag, g_mask, p_mask, p_none, "
                    "h_mask, h_none, b_mask, i_mask FROM wf_services WHERE " + region_cond +
                    " AND age_min <= ? AND age_max >= ? AND (ut_flag & ?) != 0"
                )
                binds = ((user["sido"], sggu, user["age"], user["age"], ut_mask) if sggu
                         else (user["sido"], user["age"], user["age"], ut_mask))
                rows_raw = conn.execute(sql, binds).fetchall()
                cols = ["service_id", "name", "summary", "target", "field", "agency", "agency_type", "scope", "region_sido",
                        "region_sggu", "apply_method", "period_kind", "end_date", "detail_url", "views", "age_min", "age_max",
                        "ut_flag", "g_mask", "p_mask", "p_none", "h_mask", "h_none", "b_mask", "i_mask"]
                rows = [dict(zip(cols, r)) for r in rows_raw]
                built = build_match_result(rows, user, today)
                # 최초 동기화(bootstrap)가 끝나기 전에는 부분 데이터를 캐시하지 않는다
                sync_st = read_sync_state(conn)
                last_full = sync_st.get("last_full_at") or "0"
                complete = str(last_full).isdigit() and int(last_full) > 0 and (sync_st.get("phase") or "idle") != "bootstrap"
                expires_at = now_ms + limits["match_cache_hours"] * 3600 * 1000
                if complete:
                    conn.execute(
                        "INSERT OR REPLACE INTO wf_match_cache (cache_key, payload, created_at, expires_at) VALUES (?, ?, ?, ?)",
                        (ck_key, json.dumps({"items": built["items"], "counts": built["counts"], "generatedAt": utc_iso(now_ms)}, ensure_ascii=False), now_ms, expires_at),
                    )
                    conn.execute("DELETE FROM wf_match_cache WHERE expires_at < ?", (now_ms,))
                conn.commit()
                self._maybe_sync_bg(conn)
            finally:
                conn.close()
            out = {"ok": True, "cached": False, "cacheUntil": utc_iso(expires_at) if complete else None, "criteria": public_criteria(user)}
            out.update(self._slice(built, today, params))
            self._send_json(out)
        except Exception:
            self._send_json({"ok": False, "error": "server_error", "message": "일시적인 오류가 발생했어요. 잠시 후 다시 시도해 주세요."}, 500)

    def _api_service(self, query: str):
        try:
            params = urllib.parse.parse_qs(query, keep_blank_values=True)
            sid = _param(params, "id").strip()
            if not re.match(r"^[0-9A-Za-z]{4,24}$", sid or ""):
                self._send_json({"ok": False, "error": "invalid_id", "message": "지원금 번호가 올바르지 않아요."}, 400)
                return
            if self._fail("service"):
                raise sqlite3.OperationalError("simulated")
            now_ms = self._now_ms()
            limits = self.server.limits
            conn = self._db()
            try:
                ck = client_key(self._client_ip())
                window_start = now_ms - limits["rate_window_sec"] * 1000
                used = conn.execute(
                    "SELECT COUNT(*) FROM wf_rate_events WHERE client_key = ? AND created_at >= ?", (ck, window_start)
                ).fetchone()[0]
                if used >= limits["rate_max"]:
                    oldest = conn.execute(
                        "SELECT MIN(created_at) FROM wf_rate_events WHERE client_key = ? AND created_at >= ?", (ck, window_start)
                    ).fetchone()[0]
                    base = int(oldest or window_start)
                    retry = max(1, int((base + limits["rate_window_sec"] * 1000 - now_ms + 999) // 1000))
                    self._send_json({"ok": False, "error": "rate_limited", "message": "짧은 시간에 너무 많이 열었어요. 잠시 후 다시 시도해 주세요.", "retryAfterSec": retry}, 429)
                    return
                conn.execute("INSERT INTO wf_rate_events (client_key, created_at) VALUES (?, ?)", (ck, now_ms))
                conn.execute("DELETE FROM wf_rate_events WHERE created_at < ?", (now_ms - 24 * 3600 * 1000,))
                conn.commit()

                row = conn.execute("SELECT payload FROM wf_detail_cache WHERE service_id = ? AND expires_at > ?", (sid, now_ms)).fetchone()
                if row is not None:
                    try:
                        detail = json.loads(row[0])
                    except Exception:
                        detail = None
                    if detail:
                        self._maybe_sync_bg(conn)
                        self._send_json({"ok": True, "cached": True, "detail": detail})
                        return

                gov = self.server.gov24
                if gov is None or not gov.configured():
                    self._send_json({"ok": False, "error": "not_configured", "message": "공공데이터 API 설정이 준비되지 않았어요."}, 503)
                    return
                day = kst_day_key(now_ms)
                if get_api_usage(conn, day, "gov24") + 1 > limits["data_daily_limit"]:
                    self._send_json({"ok": False, "error": "daily_limit", "message": "오늘의 공공데이터 조회 한도에 도달했어요. 내일 다시 시도해 주세요."}, 503)
                    return
                try:
                    j = gov.service_detail(sid)
                except Exception:
                    self._send_json({"ok": False, "error": "upstream_error", "message": "공공데이터에서 상세내용을 불러오지 못했어요. 잠시 후 다시 시도해 주세요."}, 502)
                    return
                data = j.get("data") if isinstance(j, dict) else None
                d = data[0] if isinstance(data, list) and data else None
                if not d:
                    self._send_json({"ok": False, "error": "not_found", "message": "해당 지원금의 상세내용을 찾을 수 없어요."}, 404)
                    return
                detail = build_detail_payload(d, now_ms)
                expires_at = now_ms + limits["cache_days"] * 24 * 3600 * 1000
                conn.execute(
                    "INSERT OR REPLACE INTO wf_detail_cache (service_id, payload, created_at, expires_at) VALUES (?, ?, ?, ?)",
                    (sid, json.dumps(detail, ensure_ascii=False), now_ms, expires_at),
                )
                add_api_usage(conn, day, "gov24", 1)
                conn.execute("DELETE FROM wf_detail_cache WHERE expires_at < ?", (now_ms,))
                conn.commit()
                self._maybe_sync_bg(conn)
            finally:
                conn.close()
            self._send_json({"ok": True, "cached": False, "cacheUntil": utc_iso(expires_at), "detail": detail})
        except Exception:
            self._send_json({"ok": False, "error": "server_error", "message": "일시적인 오류가 발생했어요. 잠시 후 다시 시도해 주세요."}, 500)

    # ── 정적 파일 ──
    def _serve_static(self, path: str, head: bool = False):
        rel = path.lstrip("/")
        if rel == "":
            rel = "index.html"
        candidates = [rel]
        if rel.endswith("/"):
            candidates = [rel + "index.html"]
        elif "." not in pathlib.Path(rel).name:
            candidates.append(rel + ".html")
            candidates.append(rel + "/index.html")
        target = None
        for cand in candidates:
            p = (PUBLIC / cand).resolve()
            if PUBLIC.resolve() in p.parents and p.is_file():
                target = p
                break
        if target is None:
            not_found = PUBLIC / "404.html"
            if not_found.is_file():
                data = not_found.read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if not head:
                    self.wfile.write(data)
                return
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            if not head:
                self.wfile.write(b"404 Not Found")
            return
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "application/xml"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if not head:
            self.wfile.write(data)


def create_server(port: int = 0, db_path: pathlib.Path | str | None = None, fresh: bool = True,
                  adsense_enabled: bool = True, runtime: str = "local-sqlite",
                  fail_mode: str | None = None, now_ms: int | None = None,
                  gov24=None, sync_enabled: bool = False, limits: dict | None = None) -> WelfareServer:
    db = pathlib.Path(db_path) if db_path else DEFAULT_DB
    init_db(db, fresh=fresh)
    return WelfareServer(("127.0.0.1", port), db, adsense_enabled=adsense_enabled, runtime=runtime,
                         fail_mode=fail_mode, now_ms=now_ms, gov24=gov24, sync_enabled=sync_enabled, limits=limits)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8794)
    ap.add_argument("--db", type=str, default=str(DEFAULT_DB))
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--no-ads", action="store_true")
    ap.add_argument("--sync", action="store_true", help="env.DATA_GO_KR_API_KEY 가 있으면 백그라운드 동기화 사용")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    srv = create_server(port=args.port, db_path=args.db, fresh=args.fresh,
                        adsense_enabled=not args.no_ads, sync_enabled=args.sync)
    srv.quiet = not args.verbose
    print(f"welfare-finder local server: http://127.0.0.1:{srv.server_address[1]}  db={args.db}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
