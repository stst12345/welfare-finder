// 🎁 우리 동네 숨은 지원금·복지 찾기 (welfare.1yeol.com) — Cloudflare Pages Functions API (D1)
// 라우트: /api/*  (functions/api/[[path]].js)
//  · GET  /api/health          — D1 연결·동기화 상태 확인
//  · GET  /api/config          — 사이트·애드센스 슬롯·한도·선택지 설정 (비밀값 없음)
//  · GET  /api/match?age=&sido=&sggu=&household=&job= — 보조금24 조건 매칭 (D1 캐시 12시간)
//  · GET  /api/service?id=…    — 지원금 상세내용 (구비서류·온라인신청 URL, 7일 D1 캐시)
//  · GET  /api/popular         — 조회수 많은 지원금 TOP 8
// 데이터: 행정안전부 보조금24 '대한민국 공공서비스(혜택) 정보' v3 API
//  · serviceList / supportConditions 를 150건씩 나눠 하루 1회 백그라운드(D1) 동기화
//  · 방문자가 몰려도 외부 API 호출을 최소화 (D1 캐시 · IP 해시 속도제한 · 일일 호출 상한)
// 비밀 키는 Cloudflare Pages Secrets(env.DATA_GO_KR_API_KEY)로만 두며 응답·로그·정적 파일에 넣지 않는다.

import { ORG_REGIONS } from './org_regions.js';
import { REGIONS } from './regions.js';

export const SITE_URL = 'https://welfare.1yeol.com';
export const ADSENSE_CLIENT = 'ca-pub-3132562341790872';
export const ADSENSE_ENABLED = true;
export const ADSENSE_SLOTS = { top: '1636441172', mid: '2757951155', bottom: '7440624162' };

export const GOV24_BASE = 'https://api.odcloud.kr/api/gov24/v3';
export const CACHE_DAYS = 7;
export const MATCH_CACHE_HOURS = 12;
export const RATE_WINDOW_SEC = 600;
export const RATE_MAX = 60;
export const DATA_DAILY_LIMIT = 3000;
export const SYNC_PAGE_SIZE = 150;
export const SYNC_REFRESH_HOURS = 24;
export const MAX_AGE = 120;
export const MATCH_LIMIT = 24;
export const MAX_MATCH_LIMIT = 60;
export const URGENT_DAYS = 30;
export const RECOMMEND_SCORE = 3;
export const RATE_PREFIX = 'welfare-finder:';

// ───────────────────────── 조건 코드 비트마스크 ─────────────────────────
// 보조금24 supportConditions 의 JA 코드(값 "Y" = 해당)
export const P_CODES = [
  'JA0301', 'JA0302', 'JA0303', 'JA0313', 'JA0314', 'JA0315', 'JA0316', 'JA0317',
  'JA0318', 'JA0319', 'JA0320', 'JA0326', 'JA0327', 'JA0328', 'JA0329', 'JA0330',
];
export const P_LABELS = [
  '예비부모·난임', '임산부', '출산·입양', '농업인', '어업인', '축산업인', '임업인', '초등학생',
  '중학생', '고등학생', '대학생·대학원생', '근로자·직장인', '구직자·실업자', '장애인', '국가보훈대상자', '질병·질환자',
];
export const H_CODES = [
  'JA0401', 'JA0402', 'JA0403', 'JA0404', 'JA0411', 'JA0412', 'JA0413', 'JA0414',
];
export const H_LABELS = [
  '다문화가족', '북한이탈주민', '한부모·조손가정', '1인가구', '다자녀가구', '무주택세대', '신규전입', '확대가족',
];
export const B_CODES = [
  'JA1101', 'JA1102', 'JA1103', 'JA1201', 'JA1202', 'JA1299', 'JA2101', 'JA2102',
  'JA2103', 'JA2201', 'JA2202', 'JA2203', 'JA2299',
];
export const B_LABELS = [
  '예비창업자', '영업중', '생계곤란·폐업예정', '음식업', '제조업(소상공인)', '기타업종(소상공인)', '중소기업', '사회복지시설',
  '기관·단체', '제조업', '농림어업', '정보통신업', '기타업종(기업)',
];
export const I_CODES = ['JA0201', 'JA0202', 'JA0203', 'JA0204', 'JA0205'];
export const I_LABELS = ['중위소득 0~50%', '중위소득 51~75%', '중위소득 76~100%', '중위소득 101~200%', '중위소득 200% 초과'];

export const HOUSEHOLD_IDS = ['alone', 'youth', 'newlywed', 'parent', 'senior'];
export const JOB_IDS = ['worker', 'jobseeker', 'biz', 'student', 'none'];
export const HOUSEHOLD_LABELS = { alone: '1인 가구', youth: '청년', newlywed: '신혼·예비부모', parent: '육아 중', senior: '어르신' };
export const JOB_LABELS = { worker: '직장인', jobseeker: '구직자', biz: '소상공인', student: '대학생', none: '해당 없음' };

export const HH_KEYWORDS = {
  alone: ['1인가구', '1인 가구', '독거', '혼자'],
  youth: ['청년', '청년층', 'MZ', '사회초년생'],
  newlywed: ['신혼', '예비부부', '예비부모', '결혼'],
  parent: ['육아', '보육', '출산', '임신', '아이돌봄', '영유아', '양육', '다자녀'],
  senior: ['노인', '어르신', '고령', '기초연금', '노후'],
};
export const JOB_KEYWORDS = {
  worker: ['직장인', '근로자', '재직'],
  jobseeker: ['구직', '취업', '실업', '일자리', '재취업'],
  student: ['대학생', '대학원', '장학', '학자금'],
  biz: ['소상공인', '자영업', '사업자', '창업', '소기업'],
};

// 사용자 선택 → 조건 비트
export const HOUSEHOLD_H_BITS = { alone: 1 << 3, parent: 1 << 4 }; // JA0404 1인가구 / JA0411 다자녀가구
export const HOUSEHOLD_P_BITS = { newlywed: 1 << 0, parent: (1 << 1) | (1 << 2) }; // JA0301 / JA0302·JA0303
export const JOB_P_BITS = { worker: 1 << 11, jobseeker: 1 << 12, student: 1 << 10 }; // JA0326 / JA0327 / JA0320
export const BIZ_B_BITS = 0b111111; // JA1101·1102·1103·1201·1202·1299

const SIDO_NAMES = (REGIONS.sidos || []).map((s) => s.name);
const SGGU_BY_SIDO = {};
for (const s of REGIONS.sidos || []) SGGU_BY_SIDO[s.name] = s.sggus || [];

const JSON_HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
};

export function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: JSON_HEADERS });
}

// 한국 시간(UTC+9) 기준 'YYYY-MM-DD'
export function kstDayKey(ms) {
  return new Date(ms + 9 * 3600 * 1000).toISOString().slice(0, 10);
}

// ───────────────────────── 텍스트·날짜 유틸 (순수 함수) ─────────────────────────

const ENTITIES = { '&amp;': '&', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&apos;': "'", '&nbsp;': ' ' };

// HTML 태그·엔티티 제거, 제어문자·중복 공백 정리
export function cleanText(s, maxLen = 0) {
  let t = String(s == null ? '' : s);
  t = t.replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<[^>]+>/g, ' ');
  t = t.replace(/&(amp|lt|gt|quot|#39|apos|nbsp);/gi, (m) => ENTITIES[m.toLowerCase()] || ' ');
  t = t.replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim();
  if (maxLen > 0 && t.length > maxLen) t = t.slice(0, maxLen).trim();
  return t;
}

// 줄바꿈을 살려 상세 본문을 정리 (상세 필드용)
export function cleanLong(s, maxLen = 4000) {
  let t = String(s == null ? '' : s);
  t = t.replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<style[\s\S]*?<\/style>/gi, ' ');
  t = t.replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, ' ');
  t = t.replace(/&(amp|lt|gt|quot|#39|apos|nbsp);/gi, (m) => ENTITIES[m.toLowerCase()] || ' ');
  t = t.replace(/\r\n?/g, '\n').replace(/[ \t\u000b\u000c]+/g, ' ').replace(/[ \t]*\n[ \t]*/g, '\n');
  t = t.replace(/\n{3,}/g, '\n\n').trim();
  if (maxLen > 0 && t.length > maxLen) t = t.slice(0, maxLen).trim();
  return t;
}

export function safeUrl(u) {
  const s = String(u == null ? '' : u).trim();
  if (!/^https?:\/\//i.test(s)) return '';
  if (s.length > 500) return '';
  return s;
}

function lastDayOfMonth(y, m) {
  return new Date(Date.UTC(y, m, 0)).getUTCDate();
}

function isoDate(y, m, d) {
  return String(y).padStart(4, '0') + '-' + String(m).padStart(2, '0') + '-' + String(d).padStart(2, '0');
}

function validYmd(y, m, d) {
  if (!(y >= 2000 && y <= 2100 && m >= 1 && m <= 12 && d >= 1 && d <= 31)) return '';
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return '';
  return isoDate(y, m, d);
}

// 신청기한 원문 → { kind: always|noneeded|dated|check, end: 'YYYY-MM-DD' }
export function parsePeriodKind(text) {
  const t = cleanText(text);
  if (!t) return { kind: 'check', end: '' };
  const hasYear = /(?:19|20)\d{2}|(?:^|\D)[2-9]\d\s*[.\-/년]\s*\d{1,2}/.test(t);
  if (!hasYear) {
    if (/상시|연중|수시|상시\s*모집/.test(t)) return { kind: 'always', end: '' };
    if (/신청\s*불필요|신청불요|신청\s*불요|신청\s*없음|절차가\s*없|개인\s*신청\s*절차\s*없|해당\s*없음/.test(t)) return { kind: 'noneeded', end: '' };
    return { kind: 'check', end: '' };
  }
  // 반복·예정·변동 문구가 있으면 날짜가 있어도 '기한 확인'으로 둔다 (오판 방지)
  const uncertain = /매년|매년도|예정|예상|공고|추후|상반기|하반기|별도|미정|변동|협의|소진/.test(t);

  const out = [];
  const push = (iso) => { if (iso) out.push(iso); };

  // 1) 같은 해 월~월 범위: 2026. 3. ~ 12.  /  2026.3.~12.11.
  const sameYear = t.match(/(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]?\s*[~∼\-]\s*(\d{1,2})\s*(?:[.\-/월]\s*(\d{1,2}))?/);
  if (sameYear) {
    const y = Number(sameYear[1]), m1 = Number(sameYear[2]), m2 = Number(sameYear[3]);
    const d2 = sameYear[4] ? Number(sameYear[4]) : 0;
    if (m1 >= 1 && m1 <= 12 && m2 >= 1 && m2 <= 12) {
      push(validYmd(y, m1, 1));
      push(validYmd(y, m2, d2 > 0 ? d2 : lastDayOfMonth(y, m2)));
    }
  }

  // 2) 전체 날짜: 2026.05.04 / 2026-5-4 / 2026년 5월 4일 / 26. 3. 2.
  const reFull = /(20\d{2}|[2-9]\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?/g;
  let m;
  let firstFull = null;
  while ((m = reFull.exec(t)) !== null) {
    let y = Number(m[1]);
    if (y < 100) y += 2000;
    if (!firstFull) firstFull = { year: y };
    push(validYmd(y, Number(m[2]), Number(m[3])));
  }
  // 3) 8자리 압축: 20260101
  const reCompact = /(20\d{2})(\d{2})(\d{2})/g;
  while ((m = reCompact.exec(t)) !== null) {
    push(validYmd(Number(m[1]), Number(m[2]), Number(m[3])));
  }
  // 같은 해 범위의 끝 날짜: "2026. 7. 2. ~ 8. 13." / "2026년 6월 1일 ~ 6월 19일"
  let tilde = t.indexOf('~');
  if (tilde < 0) tilde = t.indexOf('∼');
  if (tilde >= 0 && firstFull) {
    const after = t.slice(tilde + 1);
    if (!/^\s*(?:(?:19|20)\d{2}|[2-9]\d)\s*[.\-/년]/.test(after)) {
      const mm2 = after.match(/^\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?/);
      if (mm2) push(validYmd(firstFull.year, Number(mm2[1]), Number(mm2[2])));
    }
  }
  // 4) 연·월만: 2026. 11. / 2026년 11월
  if (!out.length) {
    const reMonth = /((?:19|20)\d{2}|[2-9]\d)\s*[.\-/년]\s*(\d{1,2})\s*월?/g;
    while ((m = reMonth.exec(t)) !== null) {
      let y = Number(m[1]), mo = Number(m[2]);
      if (y < 100) y += 2000;
      if (mo >= 1 && mo <= 12) push(validYmd(y, mo, lastDayOfMonth(y, mo)));
    }
  }
  // 5) 연도만: 2026년
  if (!out.length) {
    const reYear = /((?:19|20)\d{2}|[2-9]\d)\s*년?/g;
    while ((m = reYear.exec(t)) !== null) {
      let y = Number(m[1]);
      if (y < 100) y += 2000;
      push(validYmd(y, 12, 31));
    }
  }

  if (!out.length) return { kind: 'check', end: '' };
  out.sort();
  const end = out[out.length - 1];
  if (uncertain) return { kind: 'check', end };
  return { kind: 'dated', end };
}

export function daysBetween(fromIso, toIso) {
  const a = Date.parse(fromIso.slice(0, 10) + 'T00:00:00Z');
  const b = Date.parse(toIso.slice(0, 10) + 'T00:00:00Z');
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return Math.round((b - a) / 86400000);
}

// 기간 상태: always | noneeded | open | closed | check
export function periodStatus(kind, endDate, todayIso) {
  if (kind === 'always') return { status: 'always', dday: null };
  if (kind === 'noneeded') return { status: 'noneeded', dday: null };
  if (kind === 'dated' && endDate) {
    const d = daysBetween(todayIso, endDate);
    if (d === null) return { status: 'check', dday: null };
    return d >= 0 ? { status: 'open', dday: d } : { status: 'closed', dday: d };
  }
  return { status: 'check', dday: null };
}

// ───────────────────────── 보조금24 행 → 서비스 레코드 ─────────────────────────

export function deriveRegion(agencyType, agency) {
  const t = String(agencyType || '');
  const org = cleanText(agency);
  if (t === '시군구' || t === '광역시도') {
    const parts = org.split(' ');
    const sido = parts[0] || '';
    const sggu = t === '시군구' ? parts.slice(1).join(' ') : '';
    return { scope: 'local', sido, sggu };
  }
  if (t === '지방출자_출연기관' || t === '지방공기업') {
    const mapped = ORG_REGIONS[org];
    if (mapped && mapped[0]) return { scope: 'local', sido: mapped[0], sggu: mapped[1] || '' };
  }
  return { scope: 'national', sido: '', sggu: '' };
}

export function buildServiceRow(listRow, condRow, nowMs) {
  const r = listRow || {};
  const c = condRow || {};
  const serviceId = String(r['서비스ID'] || '').trim();
  if (!serviceId) return null;
  const name = cleanText(r['서비스명'], 200);
  let summary = cleanText(r['서비스목적요약'], 220);
  if (!summary || summary === '상동' || summary.length < 4) {
    summary = cleanText(r['지원내용'] || r['지원대상'] || '', 220);
  }
  const target = cleanText(r['지원대상'], 600);
  const field = cleanText(r['서비스분야'], 40);
  const agency = cleanText(r['소관기관명'], 80);
  const agencyType = cleanText(r['소관기관유형'], 40);
  const reg = deriveRegion(agencyType, agency);

  const applyMethod = cleanText(r['신청방법'], 120);
  const periodText = cleanText(r['신청기한'], 140);
  const pk = parsePeriodKind(periodText);
  const detailUrl = safeUrl(r['상세조회URL']);
  const views = Math.max(0, Math.round(Number(String(r['조회수'] || '0').replace(/,/g, '')) || 0));
  const modAt = cleanText(r['수정일시'], 20);

  // 사용자구분: 개인·가구(bit0) | 소상공인(bit1) | 법인·시설·단체(bit2)
  const ut = String(r['사용자구분'] || '');
  let utFlag = 0;
  if (ut.includes('개인') || ut.includes('가구')) utFlag |= 1;
  if (ut.includes('소상공인')) utFlag |= 2;
  if (ut.includes('법인')) utFlag |= 4;

  // 성별 (bit0 남성 | bit1 여성)
  let gMask = 0;
  if (c['JA0101'] === 'Y') gMask |= 1;
  if (c['JA0102'] === 'Y') gMask |= 2;

  // 나이
  let ageMin = Number(c['JA0110']);
  if (!Number.isFinite(ageMin) || ageMin < 0) ageMin = 0;
  let ageMax = Number(c['JA0111']);
  if (!Number.isFinite(ageMax) || ageMax <= 0 || ageMax > MAX_AGE) ageMax = MAX_AGE;
  if (ageMax < ageMin) ageMax = MAX_AGE;

  let pMask = 0;
  for (let i = 0; i < P_CODES.length; i++) if (c[P_CODES[i]] === 'Y') pMask |= 1 << i;
  let hMask = 0;
  for (let i = 0; i < H_CODES.length; i++) if (c[H_CODES[i]] === 'Y') hMask |= 1 << i;
  let bMask = 0;
  for (let i = 0; i < B_CODES.length; i++) if (c[B_CODES[i]] === 'Y') bMask |= 1 << i;
  let iMask = 0;
  for (let i = 0; i < I_CODES.length; i++) if (c[I_CODES[i]] === 'Y') iMask |= 1 << i;

  return {
    service_id: serviceId,
    name,
    summary,
    target,
    field,
    agency,
    agency_type: agencyType,
    scope: reg.scope,
    region_sido: reg.sido,
    region_sggu: reg.sggu,
    apply_method: applyMethod,
    period_text: periodText,
    period_kind: pk.kind,
    end_date: pk.end || '',
    detail_url: detailUrl,
    views,
    mod_at: modAt,
    age_min: ageMin,
    age_max: ageMax,
    ut_flag: utFlag,
    g_mask: gMask,
    p_mask: pMask,
    p_none: c['JA0322'] === 'Y' ? 1 : 0,
    h_mask: hMask,
    h_none: c['JA0410'] === 'Y' ? 1 : 0,
    b_mask: bMask,
    i_mask: iMask,
    synced_at: nowMs || 0,
  };
}

export const SERVICE_COLUMNS = [
  'service_id', 'name', 'summary', 'target', 'field', 'agency', 'agency_type', 'scope',
  'region_sido', 'region_sggu', 'apply_method', 'period_text', 'period_kind', 'end_date',
  'detail_url', 'views', 'mod_at', 'age_min', 'age_max', 'ut_flag', 'g_mask', 'p_mask',
  'p_none', 'h_mask', 'h_none', 'b_mask', 'i_mask', 'synced_at',
];

export function serviceRowParams(row) {
  return SERVICE_COLUMNS.map((k) => row[k]);
}

// ───────────────────────── 사용자 조건 해석 ─────────────────────────

function validSido(sido) {
  return SIDO_NAMES.indexOf(sido) >= 0;
}

function validSggu(sido, sggu) {
  if (!sggu) return true;
  return (SGGU_BY_SIDO[sido] || []).indexOf(sggu) >= 0;
}

// 쿼리 파라미터 → 사용자 조건 객체 (오류면 { error, message })
export function decodeUser(params) {
  const get = (k) => (params && typeof params.get === 'function' ? params.get(k) : (params ? params[k] : null));
  const ageRaw = String(get('age') == null ? '' : get('age')).trim();
  if (!/^\d{1,3}$/.test(ageRaw)) {
    return { error: 'invalid_age', message: '나이는 0~120 사이 숫자로 입력해 주세요.' };
  }
  const age = parseInt(ageRaw, 10);
  if (age < 0 || age > MAX_AGE) {
    return { error: 'invalid_age', message: '나이는 0~120 사이 숫자로 입력해 주세요.' };
  }
  const sido = String(get('sido') == null ? '' : get('sido')).trim();
  if (!validSido(sido)) {
    return { error: 'invalid_region', message: '시/도를 선택해 주세요.' };
  }
  let sggu = String(get('sggu') == null ? '' : get('sggu')).trim();
  if (sggu === '전체' || sggu === 'all') sggu = '';
  if (sggu && !validSggu(sido, sggu)) {
    return { error: 'invalid_region', message: '선택한 시/도에 없는 시/군/구예요.' };
  }

  const rawHouse = String(get('household') == null ? '' : get('household'));
  const households = [];
  for (const part of rawHouse.split(',')) {
    const h = part.trim();
    if (!h) continue;
    if (HOUSEHOLD_IDS.indexOf(h) < 0) {
      return { error: 'invalid_household', message: '가구형태 선택값이 올바르지 않아요.' };
    }
    if (households.indexOf(h) < 0) households.push(h);
  }

  let job = String(get('job') == null ? '' : get('job')).trim();
  if (!job) job = 'none';
  if (JOB_IDS.indexOf(job) < 0) {
    return { error: 'invalid_job', message: '직업/상황 선택값이 올바르지 않아요.' };
  }

  let pUser = 0, hUser = 0;
  for (const h of households) {
    if (HOUSEHOLD_P_BITS[h]) pUser |= HOUSEHOLD_P_BITS[h];
    if (HOUSEHOLD_H_BITS[h]) hUser |= HOUSEHOLD_H_BITS[h];
  }
  if (JOB_P_BITS[job]) pUser |= JOB_P_BITS[job];

  return {
    user: {
      age,
      sido,
      sggu,
      households,
      job,
      pUser,
      hUser,
      bUser: job === 'biz' ? BIZ_B_BITS : 0,
    },
  };
}

export function matchCacheKey(user, day) {
  const hh = user.households.slice().sort().join('+');
  return ['match', day || '', user.age, user.sido, user.sggu || '-', hh || '-', user.job].join('|');
}

// ───────────────────────── 매칭 평가·점수 ─────────────────────────

export function ageTextOf(ageMin, ageMax) {
  const lo = ageMin > 0, hi = ageMax < MAX_AGE;
  if (lo && hi) return '만 ' + ageMin + '~' + ageMax + '세';
  if (lo) return '만 ' + ageMin + '세 이상';
  if (hi) return '만 ' + ageMax + '세 이하';
  return '';
}

export function condLabelsOf(row) {
  const out = [];
  const at = ageTextOf(row.age_min, row.age_max);
  if (at) out.push(at);
  if (row.g_mask === 1 || row.g_mask === 2) out.push(row.g_mask === 1 ? '남성' : '여성');
  if (row.p_mask && !row.p_none) {
    for (let i = 0; i < P_CODES.length; i++) if (row.p_mask & (1 << i)) out.push(P_LABELS[i]);
  }
  if (row.h_mask && !row.h_none) {
    for (let i = 0; i < H_CODES.length; i++) if (row.h_mask & (1 << i)) out.push(H_LABELS[i]);
  }
  if (row.b_mask) {
    for (let i = 0; i < B_CODES.length; i++) if (row.b_mask & (1 << i)) out.push(B_LABELS[i]);
  }
  if (row.i_mask && row.i_mask !== 31) {
    for (let i = 0; i < I_CODES.length; i++) if (row.i_mask & (1 << i)) out.push(I_LABELS[i]);
  }
  return out.slice(0, 10);
}

// 조건에 맞지 않으면 null, 맞으면 { score, tags }
export function evaluateService(row, user) {
  const ut = row.ut_flag | 0;
  if (user.job === 'biz') {
    if (!(ut & 1) && !(ut & 2)) return null;
  } else if (!(ut & 1)) {
    return null;
  }
  if (user.age < row.age_min || user.age > row.age_max) return null;

  const pMask = row.p_mask | 0;
  const hMask = row.h_mask | 0;
  const bMask = row.b_mask | 0;
  if (pMask && !row.p_none && !(pMask & user.pUser)) return null;
  if (hMask && !row.h_none && !(hMask & user.hUser)) return null;
  if (bMask) {
    if (user.job !== 'biz') return null;
    if (!(bMask & user.bUser)) return null;
  }

  let score = 0;
  const tags = [];
  if (pMask && !row.p_none && (pMask & user.pUser)) score += 3;
  if (hMask && !row.h_none && (hMask & user.hUser)) score += 3;
  if (bMask && (bMask & user.bUser)) score += 3;
  if (row.age_min > 0 || row.age_max < MAX_AGE) score += 1;

  const text = (row.name + ' ' + row.summary + ' ' + row.target).toLowerCase();
  let kwHit = 0;
  for (const h of user.households) {
    const kws = HH_KEYWORDS[h] || [];
    if (kws.some((k) => text.indexOf(k.toLowerCase()) >= 0)) {
      kwHit++;
      const label = HOUSEHOLD_LABELS[h];
      if (tags.indexOf(label) < 0) tags.push(label);
    }
  }
  if (user.job !== 'none') {
    const kws = JOB_KEYWORDS[user.job] || [];
    if (kws.some((k) => text.indexOf(k.toLowerCase()) >= 0)) {
      kwHit++;
      const label = JOB_LABELS[user.job];
      if (tags.indexOf(label) < 0) tags.push(label);
    }
  }
  score += Math.min(4, kwHit);

  if (row.scope === 'local') score += row.region_sggu ? 2 : 1;

  const at = ageTextOf(row.age_min, row.age_max);
  if (at && tags.length < 3) tags.unshift(at);

  return { score, tags: tags.slice(0, 4) };
}

function statusWeight(status) {
  if (status === 'always' || status === 'open') return 0;
  if (status === 'check' || status === 'noneeded') return 1;
  return 2; // closed
}

export function buildMatchResult(rows, user, todayIso) {
  const items = [];
  for (const row of rows || []) {
    const ev = evaluateService(row, user);
    if (!ev) continue;
    const st = periodStatus(row.period_kind, row.end_date, todayIso);
    const online = /온라인/.test(row.apply_method || '');
    items.push({
      id: row.service_id,
      name: row.name,
      summary: row.summary,
      field: row.field,
      agency: row.agency,
      scope: row.scope,
      region: row.scope === 'local' ? (row.region_sido + (row.region_sggu ? ' ' + row.region_sggu : '')) : '',
      method: row.apply_method,
      online,
      period: { kind: row.period_kind, end: row.end_date || '' },
      status: st.status,
      dday: st.dday,
      views: row.views | 0,
      score: ev.score,
      tags: ev.tags,
      cond: condLabelsOf(row),
      detailUrl: row.detail_url || '',
    });
  }
  items.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    const wa = statusWeight(a.status), wb = statusWeight(b.status);
    if (wa !== wb) return wa - wb;
    if (a.status === 'open' && b.status === 'open' && a.dday !== b.dday) return a.dday - b.dday;
    if (b.views !== a.views) return b.views - a.views;
    return String(a.name).localeCompare(String(b.name));
  });
  const counts = { total: items.length, open: 0, closed: 0, urgent: 0, recommended: 0 };
  for (const it of items) {
    if (it.status === 'closed') counts.closed++;
    else {
      counts.open++;
      if (it.status === 'open' && it.dday !== null && it.dday <= URGENT_DAYS) counts.urgent++;
      if (it.score >= RECOMMEND_SCORE) counts.recommended++;
    }
  }
  return { items, counts };
}

// 응답 직전 오늘 기준으로 상태·D-day를 다시 계산 (캐시·요청 공통)
export function decorateItem(it, todayIso) {
  const st = periodStatus(it.period ? it.period.kind : 'check', it.period ? it.period.end : '', todayIso);
  return Object.assign({}, it, { status: st.status, dday: st.dday });
}

// ───────────────────────── 보조금24 상세 ─────────────────────────

export function buildDetailPayload(d, nowMs) {
  const row = d || {};
  return {
    id: String(row['서비스ID'] || ''),
    name: cleanText(row['서비스명'], 200),
    purpose: cleanLong(row['서비스목적']),
    target: cleanLong(row['지원대상']),
    criteria: cleanLong(row['선정기준']),
    content: cleanLong(row['지원내용']),
    method: cleanLong(row['신청방법']),
    period: cleanLong(row['신청기한'], 400),
    documents: cleanLong(row['구비서류'], 2000),
    contact: cleanLong(row['문의처'] || row['전화문의'] || '', 600),
    reception: cleanLong(row['접수기관명'] || row['접수기관'] || '', 300),
    onlineUrl: safeUrl(row['온라인신청사이트URL']),
    law: cleanLong(row['법령'], 500),
    agency: cleanText(row['소관기관명'], 80),
    modifiedAt: cleanText(row['수정일시'], 20),
    fetchedAt: new Date(nowMs || Date.now()).toISOString(),
  };
}

// ───────────────────────── D1 상태·제한 ─────────────────────────

function envInt(env, name, fallback) {
  const n = Number(env && env[name]);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : fallback;
}

export function getLimits(env) {
  const cacheDays = envInt(env, 'CACHE_DAYS', CACHE_DAYS);
  const matchCacheHours = envInt(env, 'MATCH_CACHE_HOURS', MATCH_CACHE_HOURS);
  const rateWindowSec = envInt(env, 'RATE_WINDOW_SEC', RATE_WINDOW_SEC);
  const rateMax = envInt(env, 'RATE_MAX', RATE_MAX);
  const dataDailyLimit = envInt(env, 'DATA_DAILY_LIMIT', DATA_DAILY_LIMIT);
  const syncPageSize = envInt(env, 'SYNC_PAGE_SIZE', SYNC_PAGE_SIZE);
  const syncRefreshHours = envInt(env, 'SYNC_REFRESH_HOURS', SYNC_REFRESH_HOURS);
  return {
    cacheDays,
    cacheTtlMs: cacheDays * 24 * 3600 * 1000,
    matchCacheHours,
    matchCacheTtlMs: matchCacheHours * 3600 * 1000,
    rateWindowSec,
    rateWindowMs: rateWindowSec * 1000,
    rateMax,
    dataDailyLimit,
    syncPageSize,
    syncRefreshHours,
    syncRefreshMs: syncRefreshHours * 3600 * 1000,
  };
}

export async function sha256Hex(text) {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

export function clientIpOf(request) {
  const h = request && request.headers;
  if (!h || typeof h.get !== 'function') return 'unknown';
  const ip = h.get('CF-Connecting-IP') || h.get('X-Forwarded-For') || '';
  return String(ip).split(',')[0].trim() || 'unknown';
}

// IP 해시 기준 속도 제한. 한도 초과면 { limited: true, retryAfterSec } 반환
export async function checkRateLimit(db, ip, nowMs, limits) {
  const clientKey = RATE_PREFIX + (await sha256Hex(ip)).slice(0, 16);
  const windowStart = nowMs - limits.rateWindowMs;
  const rl = await db
    .prepare('SELECT COUNT(*) AS n FROM wf_rate_events WHERE client_key = ? AND created_at >= ?')
    .bind(clientKey, windowStart)
    .first();
  const used = Number(rl && rl.n) || 0;
  if (used >= limits.rateMax) {
    const oldest = await db
      .prepare('SELECT MIN(created_at) AS t FROM wf_rate_events WHERE client_key = ? AND created_at >= ?')
      .bind(clientKey, windowStart)
      .first();
    const base = Number(oldest && oldest.t) || windowStart;
    const retryAfterSec = Math.max(1, Math.ceil((base + limits.rateWindowMs - nowMs) / 1000));
    return { limited: true, retryAfterSec };
  }
  await db.prepare('INSERT INTO wf_rate_events (client_key, created_at) VALUES (?, ?)').bind(clientKey, nowMs).run();
  await db.prepare('DELETE FROM wf_rate_events WHERE created_at < ?').bind(nowMs - 24 * 3600 * 1000).run();
  return { limited: false };
}

export async function readSyncState(db) {
  const res = await db.prepare('SELECT key, value FROM wf_sync_state').all();
  const map = {};
  for (const r of (res && res.results) || []) map[r.key] = r.value;
  return map;
}

export async function setSyncState(db, pairs, nowMs) {
  const stmts = [];
  for (const k of Object.keys(pairs)) {
    stmts.push(
      db.prepare('INSERT INTO wf_sync_state (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at')
        .bind(k, String(pairs[k]), nowMs)
    );
  }
  if (stmts.length) await db.batch(stmts);
}

async function addApiUsage(db, day, source, delta) {
  await db
    .prepare('INSERT INTO wf_api_usage (day, source, calls) VALUES (?, ?, ?) ON CONFLICT(day, source) DO UPDATE SET calls = wf_api_usage.calls + ?')
    .bind(day, source, delta, delta)
    .run();
}

async function getApiUsage(db, day, source) {
  const r = await db.prepare('SELECT calls FROM wf_api_usage WHERE day = ? AND source = ?').bind(day, source).first();
  return Number(r && r.calls) || 0;
}

// ───────────────────────── 동기화 (보조금24 → D1) ─────────────────────────

const UPSERT_SQL =
  'INSERT INTO wf_services (' + SERVICE_COLUMNS.join(', ') + ') VALUES (' + SERVICE_COLUMNS.map(() => '?').join(', ') + ')' +
  ' ON CONFLICT(service_id) DO UPDATE SET ' +
  SERVICE_COLUMNS.filter((c) => c !== 'service_id').map((c) => c + ' = excluded.' + c).join(', ');

// 한 페이지(150건)씩 serviceList + supportConditions 를 받아 D1에 upsert
export async function syncChunkCore(env, phase, cursor, nowMs, fetchImpl = fetch) {
  const db = env.DB;
  const key = env.DATA_GO_KR_API_KEY;
  if (!key) throw new Error('not_configured');
  const limits = getLimits(env);
  const perPage = limits.syncPageSize;
  const q = 'page=' + cursor + '&perPage=' + perPage + '&serviceKey=' + encodeURIComponent(key);
  const [resL, resC] = await Promise.all([
    fetchImpl(GOV24_BASE + '/serviceList?' + q),
    fetchImpl(GOV24_BASE + '/supportConditions?' + q),
  ]);
  if (!resL.ok) throw new Error('gov24_list_http_' + resL.status);
  if (!resC.ok) throw new Error('gov24_cond_http_' + resC.status);
  const [jL, jC] = await Promise.all([resL.json(), resC.json()]);
  const list = Array.isArray(jL && jL.data) ? jL.data : [];
  const condList = Array.isArray(jC && jC.data) ? jC.data : [];

  const condMap = new Map();
  for (const c of condList) {
    const id = String((c && c['서비스ID']) || '').trim();
    if (id) condMap.set(id, c);
  }
  let matchedCond = 0;
  for (const lr of list) if (condMap.has(String((lr && lr['서비스ID']) || '').trim())) matchedCond++;
  // 두 응답의 정렬이 어긋나면 잘못된 조건을 붙이지 않도록 이번 청크를 건너뛴다
  if (list.length && matchedCond < Math.ceil(list.length * 0.9)) {
    throw new Error('condition_alignment_mismatch');
  }

  const stmts = [];
  for (const lr of list) {
    const id = String((lr && lr['서비스ID']) || '').trim();
    if (!id) continue;
    const row = buildServiceRow(lr, condMap.get(id) || null, nowMs);
    if (row) stmts.push(db.prepare(UPSERT_SQL).bind(...serviceRowParams(row)));
  }
  if (stmts.length) await db.batch(stmts);

  const total = Number(jL && jL.totalCount) || 0;
  const pages = Math.max(1, Math.ceil(total / perPage));
  const isLast = cursor >= pages || (list.length > 0 && list.length < perPage);
  const day = kstDayKey(nowMs);
  const nextState = isLast
    ? { phase: 'idle', cursor: '1', last_full_at: String(nowMs), total: String(total), last_error: '' }
    : { phase, cursor: String(cursor + 1), total: String(total), last_error: '' };
  await setSyncState(db, nextState, nowMs);
  await db.batch([
    db.prepare("INSERT INTO wf_api_usage (day, source, calls) VALUES (?, 'gov24', 2) ON CONFLICT(day, source) DO UPDATE SET calls = wf_api_usage.calls + 2").bind(day),
    db.prepare('DELETE FROM wf_api_usage WHERE day < ?').bind(kstDayKey(nowMs - 14 * 86400000)),
  ]);
  return { phase, cursor, pages, total, written: stmts.length, isLast };
}

// 방문 요청마다 백그라운드(waitUntil)로 한 청크씩: 최초 부트스트랩 · 24시간마다 전체 갱신
export async function maybeSync(env) {
  const db = env.DB;
  const now = Date.now();
  const limits = getLimits(env);
  const st = await readSyncState(db);
  let phase = st.phase || 'idle';
  let cursor = parseInt(st.cursor || '1', 10) || 1;
  const lastFull = Number(st.last_full_at || 0);
  if (phase === 'idle') {
    if (!lastFull) {
      phase = 'bootstrap';
      cursor = 1;
    } else if (now - lastFull > limits.syncRefreshMs) {
      phase = 'refresh';
      cursor = 1;
    } else {
      return { skipped: 'fresh' };
    }
  }
  if (Number(st.lock_until || 0) > now) return { skipped: 'locked' };
  const day = kstDayKey(now);
  if ((await getApiUsage(db, day, 'gov24')) + 2 > limits.dataDailyLimit) return { skipped: 'daily_limit' };
  if (!env.DATA_GO_KR_API_KEY) return { skipped: 'not_configured' };

  await setSyncState(db, { lock_until: String(now + 15000), phase: phase }, now);
  try {
    const out = await syncChunkCore(env, phase, cursor, now);
    await setSyncState(db, { lock_until: '0' }, Date.now());
    return out;
  } catch (e) {
    await setSyncState(db, { lock_until: '0', last_error: String((e && e.message) || e).slice(0, 200) }, Date.now());
    return { error: String((e && e.message) || e) };
  }
}

// ───────────────────────── 핸들러 ─────────────────────────

async function handleHealth(env) {
  try {
    await env.DB.prepare('SELECT 1 AS one').first();
    const st = await readSyncState(env.DB);
    return json({
      ok: true,
      db: 'ok',
      runtime: 'cloudflare-pages-functions',
      wf_services: Number(st.total || 0),
      phase: st.phase || 'idle',
      cursor: Number(st.cursor || 1),
      lastSync: Number(st.last_full_at || 0) ? new Date(Number(st.last_full_at)).toISOString() : null,
      lastError: st.last_error || '',
    });
  } catch (e) {
    return json({ ok: false, db: 'error', runtime: 'cloudflare-pages-functions' }, 500);
  }
}

async function handleConfig(env) {
  const l = getLimits(env);
  const st = await readSyncState(env.DB);
  return json({
    ok: true,
    siteUrl: SITE_URL,
    adsense: { enabled: ADSENSE_ENABLED, client: ADSENSE_CLIENT, slots: ADSENSE_SLOTS },
    limits: {
      cacheDays: l.cacheDays,
      matchCacheHours: l.matchCacheHours,
      rateWindowSec: l.rateWindowSec,
      rateMax: l.rateMax,
      dataDailyLimit: l.dataDailyLimit,
      syncRefreshHours: l.syncRefreshHours,
      maxAge: MAX_AGE,
      matchLimit: MATCH_LIMIT,
      maxMatchLimit: MAX_MATCH_LIMIT,
      urgentDays: URGENT_DAYS,
      recommendScore: RECOMMEND_SCORE,
    },
    sync: {
      total: Number(st.total || 0),
      lastSync: Number(st.last_full_at || 0) ? new Date(Number(st.last_full_at)).toISOString() : null,
      phase: st.phase || 'idle',
    },
  });
}

function sliceResponse(payload, todayIso, url) {
  const offset = Math.max(0, parseInt(url.searchParams.get('offset') || '0', 10) || 0);
  const limitRaw = parseInt(url.searchParams.get('limit') || String(MATCH_LIMIT), 10) || MATCH_LIMIT;
  const limit = Math.min(MAX_MATCH_LIMIT, Math.max(1, limitRaw));
  const tabRaw = String(url.searchParams.get('tab') || 'all').toLowerCase();
  const tab = tabRaw === 'recommended' || tabRaw === 'urgent' ? tabRaw : 'all';
  const ic = String(url.searchParams.get('includeClosed') || '');
  const includeClosed = ic === '1' || ic === 'true';
  let all = (payload.items || []).map((it) => decorateItem(it, todayIso));
  if (!includeClosed) all = all.filter((it) => it.status !== 'closed');
  if (tab === 'recommended') all = all.filter((it) => (it.score | 0) >= RECOMMEND_SCORE);
  else if (tab === 'urgent') all = all.filter((it) => it.status === 'open' && it.dday !== null && it.dday <= URGENT_DAYS);
  const total = all.length;
  const items = all.slice(offset, offset + limit);
  return { items, offset, limit, total, hasMore: offset + limit < total, counts: payload.counts || {}, tab };
}

async function handleMatch(context, url, env) {
  const db = env.DB;
  const now = Date.now();
  const limits = getLimits(env);
  const decoded = decodeUser(url.searchParams);
  if (decoded.error) return json({ ok: false, error: decoded.error, message: decoded.message }, 400);
  const user = decoded.user;
  const todayIso = kstDayKey(now);

  const rl = await checkRateLimit(db, clientIpOf(context.request), now, limits);
  if (rl.limited) {
    return json(
      {
        ok: false,
        error: 'rate_limited',
        message: '짧은 시간에 너무 많이 찾았어요. ' + Math.max(1, Math.ceil(rl.retryAfterSec / 60)) + '분 뒤에 다시 시도해 주세요.',
        retryAfterSec: rl.retryAfterSec,
      },
      429
    );
  }

  const cacheKey = matchCacheKey(user, todayIso);
  const cachedRow = await db.prepare('SELECT payload FROM wf_match_cache WHERE cache_key = ? AND expires_at > ?').bind(cacheKey, now).first();
  if (cachedRow) {
    let payload = null;
    try {
      payload = JSON.parse(cachedRow.payload);
    } catch (e) {
      payload = null;
    }
    if (payload && Array.isArray(payload.items)) {
      return json(Object.assign({ ok: true, cached: true, criteria: publicCriteria(user) }, sliceResponse(payload, todayIso, url)));
    }
  }

  const utMask = user.job === 'biz' ? 3 : 1;
  const sggu = user.sggu || '';
  // 전국(region_sido = '') + 내 시도(시군구 일치 또는 시도 단위 region_sggu = ''). sggu 미선택이면 시도 전체
  const regionCond = sggu
    ? "(region_sido = '' OR (region_sido = ? AND (region_sggu = '' OR region_sggu = ?)))"
    : "(region_sido = '' OR region_sido = ?)";
  const sql =
    'SELECT service_id, name, summary, target, field, agency, agency_type, scope, region_sido, region_sggu, ' +
    'apply_method, period_kind, end_date, detail_url, views, age_min, age_max, ut_flag, g_mask, p_mask, p_none, h_mask, h_none, b_mask, i_mask ' +
    'FROM wf_services WHERE ' + regionCond + ' AND age_min <= ? AND age_max >= ? AND (ut_flag & ?) != 0';
  const binds = sggu ? [user.sido, sggu, user.age, user.age, utMask] : [user.sido, user.age, user.age, utMask];
  const res = await db.prepare(sql).bind(...binds).all();
  const rows = (res && res.results) || [];
  const built = buildMatchResult(rows, user, todayIso);
  // 최초 동기화(bootstrap)가 끝나기 전에는 부분 데이터를 캐시하지 않는다
  const syncSt = await readSyncState(db);
  const complete = Number(syncSt.last_full_at || 0) > 0 && (syncSt.phase || 'idle') !== 'bootstrap';
  const expiresAt = now + limits.matchCacheTtlMs;
  if (complete) {
    await db.batch([
      db
        .prepare('INSERT OR REPLACE INTO wf_match_cache (cache_key, payload, created_at, expires_at) VALUES (?, ?, ?, ?)')
        .bind(cacheKey, JSON.stringify({ items: built.items, counts: built.counts, generatedAt: new Date(now).toISOString() }), now, expiresAt),
      db.prepare('DELETE FROM wf_match_cache WHERE expires_at < ?').bind(now),
    ]);
  }

  return json(
    Object.assign(
      { ok: true, cached: false, cacheUntil: complete ? new Date(expiresAt).toISOString() : null, criteria: publicCriteria(user) },
      sliceResponse(built, todayIso, url)
    )
  );
}

export function publicCriteria(user) {
  return {
    age: user.age,
    sido: user.sido,
    sggu: user.sggu || '',
    households: user.households.slice(),
    job: user.job,
  };
}

async function handleService(context, url, env) {
  const db = env.DB;
  const now = Date.now();
  const limits = getLimits(env);
  const id = String(url.searchParams.get('id') || '').trim();
  if (!/^[0-9A-Za-z]{4,24}$/.test(id)) {
    return json({ ok: false, error: 'invalid_id', message: '지원금 번호가 올바르지 않아요.' }, 400);
  }
  const rl = await checkRateLimit(db, clientIpOf(context.request), now, limits);
  if (rl.limited) {
    return json(
      { ok: false, error: 'rate_limited', message: '짧은 시간에 너무 많이 열었어요. 잠시 후 다시 시도해 주세요.', retryAfterSec: rl.retryAfterSec },
      429
    );
  }

  const cachedRow = await db.prepare('SELECT payload FROM wf_detail_cache WHERE service_id = ? AND expires_at > ?').bind(id, now).first();
  if (cachedRow) {
    let detail = null;
    try {
      detail = JSON.parse(cachedRow.payload);
    } catch (e) {
      detail = null;
    }
    if (detail) return json({ ok: true, cached: true, detail });
  }

  if (!env.DATA_GO_KR_API_KEY) {
    return json({ ok: false, error: 'not_configured', message: '공공데이터 API 설정이 준비되지 않았어요.' }, 503);
  }
  const day = kstDayKey(now);
  if ((await getApiUsage(db, day, 'gov24')) + 1 > limits.dataDailyLimit) {
    return json({ ok: false, error: 'daily_limit', message: '오늘의 공공데이터 조회 한도에 도달했어요. 내일 다시 시도해 주세요.' }, 503);
  }

  const q = 'page=1&perPage=1&cond[%EC%84%9C%EB%B9%84%EC%8A%A4ID%3A%3AEQ]=' + encodeURIComponent(id) + '&serviceKey=' + encodeURIComponent(env.DATA_GO_KR_API_KEY);
  let res;
  try {
    res = await fetch(GOV24_BASE + '/serviceDetail?' + q);
  } catch (e) {
    return json({ ok: false, error: 'upstream_error', message: '공공데이터에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.' }, 502);
  }
  if (!res.ok) {
    return json({ ok: false, error: 'upstream_error', message: '공공데이터에서 상세내용을 불러오지 못했어요. 잠시 후 다시 시도해 주세요.' }, 502);
  }
  let j = null;
  try {
    j = await res.json();
  } catch (e) {
    j = null;
  }
  const d = j && Array.isArray(j.data) ? j.data[0] : null;
  if (!d) {
    return json({ ok: false, error: 'not_found', message: '해당 지원금의 상세내용을 찾을 수 없어요.' }, 404);
  }
  const detail = buildDetailPayload(d, now);
  // 목록 행에 없던 부가 정보 보강 (가능하면)
  const expiresAt = now + limits.cacheTtlMs;
  await db.batch([
    db
      .prepare('INSERT OR REPLACE INTO wf_detail_cache (service_id, payload, created_at, expires_at) VALUES (?, ?, ?, ?)')
      .bind(id, JSON.stringify(detail), now, expiresAt),
    db
      .prepare("INSERT INTO wf_api_usage (day, source, calls) VALUES (?, 'gov24', 1) ON CONFLICT(day, source) DO UPDATE SET calls = wf_api_usage.calls + 1")
      .bind(day),
    db.prepare('DELETE FROM wf_detail_cache WHERE expires_at < ?').bind(now),
  ]);
  return json({ ok: true, cached: false, cacheUntil: new Date(expiresAt).toISOString(), detail });
}

async function handlePopular(env) {
  const db = env.DB;
  const now = Date.now();
  const todayIso = kstDayKey(now);
  const res = await db
    .prepare(
      'SELECT service_id, name, summary, field, agency, scope, region_sido, region_sggu, apply_method, period_kind, end_date, views, p_mask, h_mask, b_mask, age_min, age_max, p_none, h_none ' +
      'FROM wf_services WHERE (ut_flag & 1) != 0 ORDER BY views DESC LIMIT 8'
    )
    .all();
  const items = [];
  for (const r of (res && res.results) || []) {
    const st = periodStatus(r.period_kind, r.end_date, todayIso);
    items.push({
      id: r.service_id,
      name: r.name,
      summary: r.summary,
      field: r.field,
      agency: r.agency,
      scope: r.scope,
      region: r.scope === 'local' ? r.region_sido + (r.region_sggu ? ' ' + r.region_sggu : '') : '',
      status: st.status,
      dday: st.dday,
      period: { kind: r.period_kind, end: r.end_date || '' },
      views: r.views | 0,
      online: /온라인/.test(r.apply_method || ''),
    });
  }
  return json({ ok: true, day: todayIso, items });
}

function methodNotAllowed() {
  return json({ ok: false, error: 'method_not_allowed' }, 405);
}

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const path = url.pathname.replace(/^\/api\/?/, '').replace(/\/+$/, '');
  const method = (request.method || 'GET').toUpperCase();
  try {
    if (path === 'health') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      return handleHealth(env);
    }
    if (path === 'config') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      return handleConfig(env);
    }
    if (path === 'match') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      if (!env.DB) return json({ ok: false, error: 'db_error', message: '저장소 설정이 준비되지 않았어요.' }, 503);
      const out = await handleMatch(context, url, env);
      if (typeof context.waitUntil === 'function') context.waitUntil(maybeSync(env).catch(() => null));
      return out;
    }
    if (path === 'service') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      if (!env.DB) return json({ ok: false, error: 'db_error', message: '저장소 설정이 준비되지 않았어요.' }, 503);
      const out = await handleService(context, url, env);
      if (typeof context.waitUntil === 'function') context.waitUntil(maybeSync(env).catch(() => null));
      return out;
    }
    if (path === 'popular') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      if (!env.DB) return json({ ok: false, error: 'db_error', message: '저장소 설정이 준비되지 않았어요.' }, 503);
      return handlePopular(env);
    }
    return json({ ok: false, error: 'not_found' }, 404);
  } catch (e) {
    return json({ ok: false, error: 'server_error', message: '일시적인 오류가 발생했어요. 잠시 후 다시 시도해 주세요.' }, 500);
  }
}
