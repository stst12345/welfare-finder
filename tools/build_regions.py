#!/usr/bin/env python3
"""gov24 스냅샷(serviceList)에서 지역 카탈로그(data/regions.json)와
지방출자·출연기관/지방공기업 기관명→지역 매핑(data/org_regions.json)을 만든다.

개발용 1회 스크립트 — 결과 JSON은 저장소에 커밋한다.
"""
from __future__ import annotations

import collections
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SNAP = ROOT / "data_snapshot" / "serviceList.json"
OUT_REGIONS = ROOT / "data" / "regions.json"
OUT_ORGS = ROOT / "data" / "org_regions.json"
OUT_ORGS_JS = ROOT / "functions" / "api" / "org_regions.js"
OUT_REGIONS_JS = ROOT / "functions" / "api" / "regions.js"

AREA = {
    "02": "서울특별시", "051": "부산광역시", "053": "대구광역시", "032": "인천광역시",
    "062": "전남광주통합특별시", "042": "대전광역시", "052": "울산광역시", "044": "세종특별자치시",
    "031": "경기도", "033": "강원특별자치도", "043": "충청북도", "041": "충청남도",
    "063": "전북특별자치도", "061": "전남광주통합특별시", "054": "경상북도", "055": "경상남도",
    "064": "제주특별자치도",
}
SIDO_SHORT = {
    "서울특별시": ["서울"], "부산광역시": ["부산"], "대구광역시": ["대구"], "인천광역시": ["인천"],
    "대전광역시": ["대전"], "울산광역시": ["울산"], "세종특별자치시": ["세종"], "경기도": ["경기"],
    "강원특별자치도": ["강원"], "충청북도": ["충북"], "충청남도": ["충남"], "전북특별자치도": ["전북"],
    "전남광주통합특별시": ["전남광주", "전남", "광주"], "경상북도": ["경북"], "경상남도": ["경남"],
    "제주특별자치도": ["제주"],
}
PHONE_FIX = {  # 동명이지·부분문자열 오매칭 보정 (수동 확인: 전화 지역번호·서비스명 기준)
    "광주도시관리공사": ("전남광주통합특별시", ""),
    "광주환경공단": ("전남광주통합특별시", ""),
    "광주교통공사": ("전남광주통합특별시", ""),
    "광주신용보증재단": ("전남광주통합특별시", ""),
    "(재)전남바이오산업진흥원": ("전남광주통합특별시", ""),
    "인천광역시남제물포구도시관리공단": ("인천광역시", "제물포구"),
    "부산서구장학회": ("부산광역시", "서구"),
    "재단법인고성교육재단": ("경상남도", "고성군"),
    "재단법인동작문화재단": ("서울특별시", "동작구"),
    "재단법인용산복지재단": ("서울특별시", "용산구"),
    "재단법인포천문화관광재단": ("경기도", "포천시"),
}


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def main():
    rows = json.loads(SNAP.read_text(encoding="utf-8"))

    sido_list = sorted({r["소관기관명"] for r in rows if r.get("소관기관유형") == "광역시도"})
    sgg_by_sido = collections.defaultdict(set)
    for r in rows:
        if r.get("소관기관유형") == "시군구":
            p = r["소관기관명"].split()
            if len(p) >= 2:
                sgg_by_sido[p[0]].add(" ".join(p[1:]))
    sidos = []
    for s in sido_list:
        sidos.append({"name": s, "sggus": sorted(sgg_by_sido.get(s, set()))})
    regions_obj = {"sidos": sidos}
    OUT_REGIONS.write_text(json.dumps(regions_obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    OUT_REGIONS_JS.write_text(
        "// 지역 카탈로그(시도·시군구) — tools/build_regions.py 생성 (data/regions.json과 같은 내용)\n"
        "export const REGIONS = " + json.dumps(regions_obj, ensure_ascii=False) + ";\n", encoding="utf-8")
    print("regions:", len(sidos), "sidos,", sum(len(x["sggus"]) for x in sidos), "sggus")

    # 기관명 → 지역 매핑
    sgg_to_sido = {}
    for sd in sidos:
        for g in sd["sggus"]:
            sgg_to_sido.setdefault(g, []).append(sd["name"])
    # 짧은 이름(시/군/구 제거)별 후보
    short_to_full = collections.defaultdict(set)
    for g in sgg_to_sido:
        short = re.sub(r"(시|군|구)$", "", g)
        if len(short) >= 2:
            short_to_full[short].add(g)

    org_rows = [r for r in rows if r.get("소관기관유형") in ("지방출자_출연기관", "지방공기업")]
    orgs = sorted({r["소관기관명"] for r in org_rows})
    phone_by_org = {}
    for r in org_rows:
        o = r["소관기관명"]
        if o not in phone_by_org and r.get("전화문의"):
            phone_by_org[o] = r["전화문의"]

    mapping = {}
    issues = []
    for org in orgs:
        if org in PHONE_FIX:
            mapping[org] = list(PHONE_FIX[org])
            continue
        name = clean(org)
        # 0) 기관명이 시도 짧은 이름으로 시작하면 그 시도를 우선 (예: 부산서구장학회 → 부산)
        head_sido = None
        compact = name.replace(" ", "")
        for s in sido_list:
            if compact.startswith(s) or any(compact.startswith(sh) for sh in SIDO_SHORT.get(s, [])):
                head_sido = s
                break
        # 1) 전체 시도명 포함
        hit_sido = next((s for s in sido_list if s in name), None) or head_sido
        # 2) 시군구 전체명 포함
        hit_sgg = [g for g in sgg_to_sido if g in name]
        cand = None
        if len(hit_sgg) == 1:
            h = hit_sgg[0]
            if hit_sido is None or hit_sido in sgg_to_sido[h]:
                cand = (hit_sido or sgg_to_sido[h][0], h)
        if cand is None and len(hit_sgg) > 1 and hit_sido:
            hs = [h for h in hit_sgg if hit_sido in sgg_to_sido[h]]
            if len(hs) == 1:
                cand = (hit_sido, hs[0])
        # 3) 짧은 시군구 이름 포함
        if cand is None:
            hits = set()
            for short, fulls in short_to_full.items():
                if short in name:
                    for f in fulls:
                        hits.add(f)
            if hit_sido:
                hits = {h for h in hits if hit_sido in sgg_to_sido[h]}
            if len(hits) == 1:
                h = next(iter(hits))
                cand = (hit_sido or sgg_to_sido[h][0], h)
            elif len(hits) > 1 and hit_sido:
                pass
            elif not hits and hit_sido:
                cand = (hit_sido, "")
        # 4) 시도 짧은 이름
        if cand is None and hit_sido is None:
            for s in sido_list:
                for sh in SIDO_SHORT.get(s, []):
                    if sh in name:
                        hit_sido = s
                        break
                if hit_sido:
                    break
            if hit_sido:
                cand = (hit_sido, "")
        # 5) 전화 지역번호
        if cand is None:
            ph = phone_by_org.get(org, "")
            m = re.search(r"(0\d{1,2})[)\-]\s?\d{3,4}", ph)
            if m and m.group(1) in AREA:
                cand = (AREA[m.group(1)], "")
        if cand is None:
            issues.append(org)
            mapping[org] = ["", ""]
        else:
            mapping[org] = [cand[0], cand[1]]

    OUT_ORGS.write_text(json.dumps(mapping, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    js = "// gov24 지방출자·출연기관/지방공기업 기관명 → [시도, 시군구] 매핑 (tools/build_regions.py 생성)\n"
    js += "export const ORG_REGIONS = " + json.dumps(mapping, ensure_ascii=False) + ";\n"
    OUT_ORGS_JS.write_text(js, encoding="utf-8")
    print("orgs:", len(orgs), "unresolved:", len(issues))
    for o in issues:
        print("  ?", o, "|", phone_by_org.get(o))
    # 검증: 시군구가 시도에 속하는지
    bad = [(o, v) for o, v in mapping.items() if v[0] and v[1] and v[1] not in sgg_by_sido.get(v[0], set())]
    print("invalid sggu pairs:", len(bad), bad[:10])
    # 샘플 출력
    for o in list(mapping)[:12]:
        print("  ", o, "->", mapping[o])


if __name__ == "__main__":
    main()
