#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 (welfare.1yeol.com) — 정적 산출물 빌더.

data/site_data.json(단일 원본) + data/regions.json + tools/index.template.html →
public/index.html · public/data.js
나머지 정적 파일(privacy.html·robots.txt·sitemap.xml·ads.txt·404.html·_headers·og-image.png)은
public에 직접 둔다.
"""
from __future__ import annotations

import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
REGIONS = json.loads((ROOT / "data" / "regions.json").read_text(encoding="utf-8"))
PUBLIC = ROOT / "public"
TOOLS = ROOT / "tools"

SITE_URL = DATA["site"]["url"].rstrip("/")
ADS = DATA["adsense"]
SLOTS = ADS["slots"]
PH = re.compile(r"\[\[([A-Za-z0-9_.]+)\]\]")


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def build_jsonld() -> dict:
    faq = [
        {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": f["a"]}}
        for f in DATA["faq"]
    ]
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebApplication",
                "name": DATA["site"]["name"],
                "url": SITE_URL + "/",
                "description": DATA["site"]["description"],
                "applicationCategory": "UtilityApplication",
                "operatingSystem": "Any",
                "inLanguage": "ko",
                "isAccessibleForFree": True,
                "browserRequirements": "JavaScript 지원 브라우저",
                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "KRW"},
                "featureList": [
                    "나이·거주지·가구형태·직업 4가지 조건으로 지원금·복지 매칭",
                    "마감 임박(D-day) 배지와 신청기한 안내",
                    "신청방법·온라인 신청 바로가기·정부24 원문 링크",
                    "지원금 상세(지원내용·선정기준·구비서류·문의처)",
                    "관심 지원금 북마크(브라우저 저장)",
                    "행정안전부 보조금24 공공서비스(혜택) 정보 연동",
                ],
            },
            {"@type": "FAQPage", "inLanguage": "ko", "mainEntity": faq},
        ],
    }


def render(template: str, mapping: dict, jsonld: dict) -> str:
    def sub(m):
        key = m.group(1)
        if key not in mapping:
            raise KeyError(f"missing placeholder: {key}")
        return mapping[key]

    out = PH.sub(sub, template)
    out = out.replace("<!--JSONLD-->", json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/"))
    left = PH.findall(out)
    if left:
        raise ValueError(f"unreplaced placeholders: {left}")
    return out


def build_data_js() -> str:
    payload = {
        "site": DATA["site"],
        "adsense": ADS,
        "limits": DATA["limits"],
        "options": DATA["options"],
        "regions": REGIONS,
        "related": DATA["related"],
        "guide": {"steps": DATA["guide"]["steps"], "notes": DATA["guide"]["notes"]},
    }
    return (
        "// 🎁 우리 동네 숨은 지원금·복지 찾기 — data/site_data.json·data/regions.json에서 생성된 파일 (직접 수정하지 마세요)\n"
        "window.WELFARE_CONFIG = " + json.dumps(payload, ensure_ascii=False) + ";\n"
    )


def main() -> None:
    site = DATA["site"]
    related = DATA["related"]
    sido_options = "\n              ".join(
        f'<option value="{esc(s["name"])}">{esc(s["name"])}</option>' for s in REGIONS["sidos"]
    )
    household_chips = "\n            ".join(
        f'<label class="chip chip-check"><input type="checkbox" name="household" value="{esc(h["id"])}">'
        f'<span class="chip-body"><span class="chip-emoji" aria-hidden="true">{esc(h["emoji"])}</span>'
        f'<span class="chip-label">{esc(h["label"])}</span></span></label>'
        for h in DATA["options"]["households"]
    )
    job_chips = "\n            ".join(
        f'<label class="chip chip-radio"><input type="radio" name="job" value="{esc(j["id"])}"'
        + (" checked" if j["id"] == "none" else "")
        + f'><span class="chip-body"><span class="chip-emoji" aria-hidden="true">{esc(j["emoji"])}</span>'
        f'<span class="chip-label">{esc(j["label"])}</span></span></label>'
        for j in DATA["options"]["jobs"]
    )
    guide_steps = "\n        ".join(
        f'<div class="guide-step"><h3>{esc(st["title"])}</h3><p>{esc(st["text"])}</p></div>'
        for st in DATA["guide"]["steps"]
    )
    guide_notes = "\n        ".join(f"<li>{esc(n)}</li>" for n in DATA["guide"]["notes"])
    tools_html = "\n        ".join(
        f'<a class="tool-chip" href="{esc(t["url"])}" target="_blank" rel="noopener">{esc(t["label"])}</a>'
        for t in related["tools"]
    )
    faq_html = "\n      ".join(
        f'<details class="faq-item"><summary>{esc(f["q"])}</summary><p>{esc(f["a"])}</p></details>'
        for f in DATA["faq"]
    )
    mapping = {
        "title": esc(site["title"]),
        "description": esc(site["description"]),
        "shortDescription": esc(site["shortDescription"]),
        "canonical": esc(SITE_URL + "/"),
        "ogImage": esc(site["ogImage"]),
        "ad.client": esc(ADS["client"]),
        "ad.top": esc(SLOTS["top"]),
        "ad.mid": esc(SLOTS["mid"]),
        "ad.bottom": esc(SLOTS["bottom"]),
        "sidoOptions": sido_options,
        "householdChips": household_chips,
        "jobChips": job_chips,
        "relatedGuideUrl": esc(related["guide"]["url"]),
        "relatedGuideLabel": esc(related["guide"]["label"]),
        "relatedGuideNote": esc(related["guide"]["note"]),
        "relatedBizUrl": esc(related["biz"]["url"]),
        "relatedBizLabel": esc(related["biz"]["label"]),
        "relatedBizNote": esc(related["biz"]["note"]),
        "guideStepsHtml": guide_steps,
        "guideNotesHtml": guide_notes,
        "relatedToolsHtml": tools_html,
        "faqHtml": faq_html,
    }
    template = (TOOLS / "index.template.html").read_text(encoding="utf-8")
    index_html = render(template, mapping, build_jsonld())
    (PUBLIC / "index.html").write_text(index_html, encoding="utf-8")
    data_js = build_data_js()
    (PUBLIC / "data.js").write_text(data_js, encoding="utf-8")
    print("wrote public/index.html", len(index_html), "bytes")
    print("wrote public/data.js", len(data_js), "bytes")


if __name__ == "__main__":
    main()
