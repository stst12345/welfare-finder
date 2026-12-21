#!/usr/bin/env python3
"""🎁 welfare-finder 테스트 픽스처 — 보조금24 응답 형태의 작은 표본 + FakeGov24."""
from __future__ import annotations

# 기준 시각: 2026-12-21 12:00 KST (= 2026-12-21T03:00:00Z)
NOW = 1797822000000
TODAY = "2026-12-21"

PERSONAL_CODES = ["JA0301", "JA0302", "JA0303", "JA0313", "JA0314", "JA0315", "JA0316", "JA0317",
                  "JA0318", "JA0319", "JA0320", "JA0326", "JA0327", "JA0328", "JA0329", "JA0330"]


def _mk_cond(sid, name, *, age=None, p=None, p_none=False, h=None, h_none=False, b=None,
             income=None, gender="both"):
    row = {"서비스ID": sid, "서비스명": name}
    # 성별
    if gender == "both":
        row["JA0101"] = "Y"
        row["JA0102"] = "Y"
    elif gender == "M":
        row["JA0101"] = "Y"
        row["JA0102"] = None
    elif gender == "F":
        row["JA0101"] = None
        row["JA0102"] = "Y"
    else:
        row["JA0101"] = None
        row["JA0102"] = None
    if age is None:
        row["JA0110"] = 0
        row["JA0111"] = 120
    else:
        row["JA0110"] = age[0]
        row["JA0111"] = age[1]
    if income is None:
        for code in ["JA0201", "JA0202", "JA0203", "JA0204", "JA0205"]:
            row[code] = "Y"
    elif income == "none":
        for code in ["JA0201", "JA0202", "JA0203", "JA0204", "JA0205"]:
            row[code] = None
    else:
        for code in ["JA0201", "JA0202", "JA0203", "JA0204", "JA0205"]:
            row[code] = "Y" if code in income else None
    for code in PERSONAL_CODES:
        row[code] = "Y" if (p and code in p) else None
    row["JA0322"] = "Y" if p_none else None
    for code in ["JA0401", "JA0402", "JA0403", "JA0404", "JA0411", "JA0412", "JA0413", "JA0414"]:
        row[code] = "Y" if (h and code in h) else None
    row["JA0410"] = "Y" if h_none else None
    for code in ["JA1101", "JA1102", "JA1103", "JA1201", "JA1202", "JA1299", "JA2101", "JA2102",
                 "JA2103", "JA2201", "JA2202", "JA2203", "JA2299"]:
        row[code] = "Y" if (b and code in b) else None
    return row


def _mk_list(sid, name, agency, agency_type, user_type, period, method, views, summary, target,
             field="생활안정", dept="복지과", detail_url=None):
    return {
        "서비스ID": sid,
        "서비스명": name,
        "서비스목적요약": summary,
        "지원대상": target,
        "서비스분야": field,
        "소관기관명": agency,
        "소관기관유형": agency_type,
        "사용자구분": user_type,
        "신청기한": period,
        "신청방법": method,
        "조회수": views,
        "접수기관": "주민센터",
        "전화문의": "1234-5678",
        "부서명": dept,
        "상세조회URL": detail_url or f"https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcId={sid}",
        "수정일시": "20261215120000",
        "등록일시": "20250101000000",
        "지원내용": summary + " (지원내용 원문)",
        "지원유형": "현금",
        "소관기관코드": "1234567",
        "신청기한유형": None,
    }


def _mk_detail(sid, name, *, purpose="목적", target="대상", criteria="선정기준 원문", content="지원내용 원문",
               method="신청방법 원문", period="신청기한 원문", documents="주민등록등본 1부",
               contact="담당부서 02-1234-5678", reception="주민센터", online="https://www.gov.kr",
               law="법령", agency="기관", modified="2026-12-15"):
    return {
        "서비스ID": sid, "서비스명": name, "서비스목적": purpose, "지원대상": target,
        "선정기준": criteria, "지원내용": content, "신청방법": method, "신청기한": period,
        "구비서류": documents, "문의처": contact, "접수기관명": reception,
        "온라인신청사이트URL": online, "법령": law, "소관기관명": agency, "수정일시": modified,
    }


# ───────────────────────── 표본 목록 (18건) ─────────────────────────

LIST_ROWS = [
    _mk_list("100000000001", "서울 청년 월세 지원 (테스트)", "서울특별시", "광역시도", "개인",
             "2026.12.01~2026.12.28", "기타 온라인신청", 5000,
             "월세 부담을 덜어주는 청년 주거비 지원", "서울시에 거주하는 만 19~39세 청년 1인 가구·근로자", field="주거·자립"),
    _mk_list("100000000002", "근로·자녀장려금 (테스트)", "국세청", "중앙행정기관", "개인||가구",
             "상시신청", "정부24온라인신청||방문신청", 9000,
             "소득과 재산이 적은 근로소득자에게 장려금을 지급", "소득·재산 요건을 충족하는 가구"),
    _mk_list("100000000003", "1인가구 생활안정 지원금 (테스트)", "서울특별시 강남구", "시군구", "개인",
             "2026.12.10~2027.01.15", "방문신청", 800,
             "1인가구의 생활 안정을 돕는 지원금", "강남구에 사는 1인가구"),
    _mk_list("100000000004", "해운대구 노인 건강관리 (테스트)", "부산광역시 해운대구", "시군구", "개인",
             "상시신청", "방문신청", 300,
             "어르신의 건강관리를 돕는 프로그램", "해운대구에 사는 만 65세 이상 노인"),
    _mk_list("100000000005", "소상공인 경영안정자금 (테스트)", "중소벤처기업부", "중앙행정기관", "소상공인",
             "2027.01.01~2027.02.28", "기타 온라인신청", 2000,
             "경영에 어려움을 겪는 소상공인에게 자금을 융자", "영업 중인 소상공인", field="고용·창업"),
    _mk_list("100000000006", "대학생 장학금 (테스트)", "대전광역시", "광역시도", "개인",
             "2026.02.01~2026.03.31", "방문신청", 600,
             "지역 대학생의 학자금 부담을 덜어주는 장학금", "대전광역시에 거주하는 대학생", field="보육·교육"),
    _mk_list("100000000007", "신혼부부 주거비 지원 (테스트)", "경기도 수원시", "시군구", "가구",
             "접수기관 별 상이", "방문신청", 400,
             "신혼부부의 주거비를 지원", "수원시에 사는 신혼부부·예비부부", field="주거·자립"),
    _mk_list("100000000008", "육아휴직 급여 (테스트)", "고용노동부", "중앙행정기관", "개인",
             "상시신청", "기타 온라인신청", 7000,
             "육아휴직을 사용한 근로자를 지원", "육아휴직을 사용한 근로자", field="보육·교육"),
    _mk_list("100000000009", "마포구 육아 부모 지원 (테스트)", "마포복지재단", "지방출자_출연기관", "개인",
             "연중", "방문신청", 150,
             "마포구 육아 부모의 양육 부담을 덜어주는 지원", "마포구에 사는 육아 중 부모", field="보육·교육"),
    _mk_list("100000000010", "전국 어르신 교통비 지원 (테스트)", "한국교통복지공사", "공공기관", "개인",
             "2026.01.01~2026.12.31", "기타 온라인신청", 120,
             "어르신의 대중교통 이용을 돕는 지원", "만 65세 이상 어르신"),
    _mk_list("100000000011", "법인 시설 지원 (테스트)", "보건복지부", "중앙행정기관", "법인/시설/단체",
             "상시신청", "방문신청", 50,
             "사회복지시설 등 법인 대상 지원", "사회복지시설·법인"),
    _mk_list("100000000012", "여성 창업 지원 (테스트)", "서울특별시", "광역시도", "개인",
             "매년 3월", "기타 온라인신청", 900,
             "여성 창업자의 사업화를 지원", "서울에 사는 만 19~49세 여성 근로자·창업자", field="고용·창업"),
    _mk_list("100000000013", "장애인 활동지원 (테스트)", "보건복지부", "중앙행정기관", "개인",
             "상시신청", "방문신청", 3000,
             "장애인의 일상생활을 돕는 활동지원 서비스", "등록 장애인", field="보호·돌봄"),
    _mk_list("100000000014", "신청 불필요 지원 (테스트)", "교육부", "중앙행정기관", "개인",
             "신청 불필요", "신청불필요", 20,
             "별도 절차 없이 자동으로 제공되는 지원", "초·중·고 재학생"),
    _mk_list("100000000015", "서울 청년 면접수당 (테스트)", "서울특별시", "광역시도", "개인",
             "상시신청", "기타 온라인신청", 900,
             "구직 청년의 면접 비용을 지원", "서울에 사는 만 19~39세 구직자·1인가구", field="고용·창업"),
    _mk_list("100000000016", "수원시 청년 교통비 (테스트)", "경기도 수원시", "시군구", "개인",
             "2026.12.01~2026.12.25", "기타 온라인신청", 500,
             "청년의 교통비를 지원", "수원시에 사는 만 19~39세 대학생·근로자·구직자"),
    _mk_list("100000000017", "강남구 청년 취업 지원 (테스트)", "서울특별시 강남구", "시군구", "개인",
             "2026.01.01~2026.06.30", "방문신청", 220,
             "강남구 청년의 취업을 지원", "강남구에 사는 만 19~39세 1인가구 근로자·구직자", field="고용·창업"),
    _mk_list("100000000018", "국민기초생활 수급자 생계급여 (테스트)", "보건복지부", "중앙행정기관", "가구",
             "상시신청", "방문신청", 4000,
             "생계가 어려운 가구에 생계급여를 지급", "기준 중위소득 이하 가구"),
        _mk_list("100000000019", "청년내일저축계좌 (테스트)", "보건복지부", "중앙행정기관", "개인",
             "2026.05.04~2026.05.20", "기타 온라인신청", 4500,
             "청년의 자산 형성을 돕는 저축 지원", "만 15~39세 근로 청년", field="주거·자립"),
]

COND_ROWS = [
    # 1: 서울 청년 월세 (p JA0326, h JA0404, 19~39)
    _mk_cond("100000000001", "서울 청년 월세 지원 (테스트)", age=(19, 39), p=["JA0326"], h=["JA0404"]),
    # 2: 근로·자녀장려금 (전체 개방)
    _mk_cond("100000000002", "근로·자녀장려금 (테스트)", age=None, p_none=True, h_none=True),
    # 3: 1인가구 생활안정 (h JA0404 only, 19~64)
    _mk_cond("100000000003", "1인가구 생활안정 지원금 (테스트)", age=(19, 64), h=["JA0404"]),
    # 4: 해운대구 노인 (65~120)
    _mk_cond("100000000004", "해운대구 노인 건강관리 (테스트)", age=(65, 120)),
    # 5: 소상공인 경영안정 (b JA1102·JA1201)
    _mk_cond("100000000005", "소상공인 경영안정자금 (테스트)", age=None, b=["JA1102", "JA1201"]),
    # 6: 대학생 장학금 (19~29, p JA0320)
    _mk_cond("100000000006", "대학생 장학금 (테스트)", age=(19, 29), p=["JA0320"]),
    # 7: 신혼부부 주거비 (19~49, p JA0301)
    _mk_cond("100000000007", "신혼부부 주거비 지원 (테스트)", age=(19, 49), p=["JA0301"]),
    # 8: 육아휴직 급여 (p JA0326·JA0302·JA0303)
    _mk_cond("100000000008", "육아휴직 급여 (테스트)", age=None, p=["JA0326", "JA0302", "JA0303"]),
    # 9: 마포구 육아 부모 (19~60, p JA0302·JA0303)
    _mk_cond("100000000009", "마포구 육아 부모 지원 (테스트)", age=(19, 60), p=["JA0302", "JA0303"]),
    # 10: 전국 어르신 교통비 (65~120)
    _mk_cond("100000000010", "전국 어르신 교통비 지원 (테스트)", age=(65, 120)),
    # 11: 법인 시설
    _mk_cond("100000000011", "법인 시설 지원 (테스트)", age=None, p_none=True, h_none=True),
    # 12: 여성 창업 (19~49, p JA0326, 여성만)
    _mk_cond("100000000012", "여성 창업 지원 (테스트)", age=(19, 49), p=["JA0326"], gender="F"),
    # 13: 장애인 활동지원 (p JA0328 only)
    _mk_cond("100000000013", "장애인 활동지원 (테스트)", age=None, p=["JA0328"]),
    # 14: 신청 불필요 (전체 개방)
    _mk_cond("100000000014", "신청 불필요 지원 (테스트)", age=None, p_none=True, h_none=True),
    # 15: 서울 청년 면접수당 (19~39, p JA0327, h JA0404)
    _mk_cond("100000000015", "서울 청년 면접수당 (테스트)", age=(19, 39), p=["JA0327"], h=["JA0404"]),
    # 16: 수원시 청년 교통비 (19~39, p JA0320·JA0326·JA0327, h_none)
    _mk_cond("100000000016", "수원시 청년 교통비 (테스트)", age=(19, 39), p=["JA0320", "JA0326", "JA0327"], h_none=True),
    # 17: 강남구 청년 취업 (19~39, p JA0326·JA0327, h JA0404)
    _mk_cond("100000000017", "강남구 청년 취업 지원 (테스트)", age=(19, 39), p=["JA0326", "JA0327"], h=["JA0404"]),
    # 18: 국민기초생활 수급자 생계급여 (전체 개방)
    _mk_cond("100000000018", "국민기초생활 수급자 생계급여 (테스트)", age=None, p_none=True, h_none=True),
    # 19: 청년내일저축계좌 (15~39, p JA0326)
    _mk_cond("100000000019", "청년내일저축계좌 (테스트)", age=(15, 39), p=["JA0326"]),
]

DETAIL_ROWS = [
    _mk_detail("100000000002", "근로·자녀장려금 (테스트)",
               purpose="근로 장려금 및 자녀 장려금 지급",
               target="소득·재산 요건을 충족하는 가구",
               criteria="부부합산 총소득 기준금액 미만, 재산 2억 4천만원 미만",
               content="단독가구 최대 165만원, 홑벌이 최대 285만원, 맞벌이 최대 330만원",
               method="홈택스 온라인 신청 또는 관할 세무서 방문",
               period="2026.05.01~2026.05.31",
               documents="소득·재산 증빙자료",
               contact="국세청 상담센터 126",
               reception="관할 세무서",
               online="https://www.hometax.go.kr",
               law="조세특례제한법",
               agency="국세청", modified="2026-12-15"),
    _mk_detail("100000000001", "서울 청년 월세 지원 (테스트)",
               purpose="청년의 주거비 부담 완화",
               target="서울시 거주 만 19~39세 청년 1인 가구·근로자",
               criteria="기준 중위소득 120% 이하, 월세 20만원 이상 거주",
               content="월 최대 20만원, 최대 12개월 지원",
               method="온라인 신청 (서울시 청년몽땅정보통)",
               period="2026.12.01~2026.12.28",
               documents="임대차계약서 사본, 주민등록등본",
               contact="서울시 청년정책과 02-1234-5678",
               reception="온라인 접수",
               online="https://youth.seoul.go.kr",
               law="서울특별시 청년 기본 조례",
               agency="서울특별시", modified="2026-12-15"),
    _mk_detail("100000000003", "1인가구 생활안정 지원금 (테스트)",
               purpose="1인가구 생활 안정",
               target="강남구에 사는 1인가구",
               criteria="강남구 6개월 이상 거주 1인가구",
               content="월 10만원 생활안정 지원",
               method="방문 신청 (동 주민센터)",
               period="2026.12.10~2027.01.15",
               documents="신청서, 주민등록등본",
               contact="강남구 복지정책과 02-2222-3333",
               reception="동 주민센터",
               online="",
               law="서울특별시 강남구 조례",
               agency="서울특별시 강남구", modified="2026-12-10"),
]

BY_ID_LIST = {r["서비스ID"]: r for r in LIST_ROWS}
BY_ID_COND = {r["서비스ID"]: r for r in COND_ROWS}
BY_ID_DETAIL = {r["서비스ID"]: r for r in DETAIL_ROWS}


class FakeGov24:
    """보조금24처럼 페이지네이션된 목록·조건·상세를 돌려주는 가짜 클라이언트."""

    def __init__(self, list_rows=None, cond_rows=None, detail_rows=None, configured=True):
        self.list_rows = list_rows if list_rows is not None else LIST_ROWS
        self.cond_rows = cond_rows if cond_rows is not None else COND_ROWS
        self.detail_map = {r["서비스ID"]: r for r in (detail_rows if detail_rows is not None else DETAIL_ROWS)}
        self._configured = configured
        self.calls = {"serviceList": 0, "supportConditions": 0, "serviceDetail": 0}
        self.fail = None  # None | 'list' | 'cond' | 'detail'
        self.omit_conditions = False  # 정렬 불일치 시뮬레이션

    def configured(self):
        return self._configured

    def service_list(self, page, per_page):
        self.calls["serviceList"] += 1
        if self.fail == "list":
            raise RuntimeError("list fail")
        start = (page - 1) * per_page
        return {"data": self.list_rows[start:start + per_page], "totalCount": len(self.list_rows),
                "currentCount": len(self.list_rows[start:start + per_page]), "page": page, "perPage": per_page}

    def support_conditions(self, page, per_page):
        self.calls["supportConditions"] += 1
        if self.fail == "cond":
            raise RuntimeError("cond fail")
        rows = [] if self.omit_conditions else self.cond_rows
        start = (page - 1) * per_page
        return {"data": rows[start:start + per_page], "totalCount": len(rows),
                "currentCount": len(rows[start:start + per_page]), "page": page, "perPage": per_page}

    def service_detail(self, service_id):
        self.calls["serviceDetail"] += 1
        if self.fail == "detail":
            raise RuntimeError("detail fail")
        row = self.detail_map.get(service_id)
        return {"data": [row] if row else [], "totalCount": 1 if row else 0}
