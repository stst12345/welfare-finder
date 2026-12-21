-- 🎁 우리 동네 숨은 지원금·복지 찾기 (welfare.1yeol.com) — Cloudflare D1 schema (welfare-finder-db)

-- services: 보조금24 공공서비스(혜택) 목록 + 지원조건 코드(비트마스크) — 하루 1회 동기화
CREATE TABLE IF NOT EXISTS services (
  service_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  target TEXT NOT NULL DEFAULT '',
  field TEXT NOT NULL DEFAULT '',
  agency TEXT NOT NULL DEFAULT '',
  agency_type TEXT NOT NULL DEFAULT '',
  scope TEXT NOT NULL DEFAULT 'national',      -- national | local
  region_sido TEXT NOT NULL DEFAULT '',
  region_sggu TEXT NOT NULL DEFAULT '',
  apply_method TEXT NOT NULL DEFAULT '',
  period_text TEXT NOT NULL DEFAULT '',
  period_kind TEXT NOT NULL DEFAULT 'check',   -- always | noneeded | dated | check
  end_date TEXT NOT NULL DEFAULT '',           -- YYYY-MM-DD (period_kind = dated)
  detail_url TEXT NOT NULL DEFAULT '',
  views INTEGER NOT NULL DEFAULT 0,
  mod_at TEXT NOT NULL DEFAULT '',
  age_min INTEGER NOT NULL DEFAULT 0,
  age_max INTEGER NOT NULL DEFAULT 200,
  ut_flag INTEGER NOT NULL DEFAULT 0,          -- 1 개인·가구 | 2 소상공인 | 4 법인·시설·단체
  g_mask INTEGER NOT NULL DEFAULT 0,           -- bit0 남성 | bit1 여성
  p_mask INTEGER NOT NULL DEFAULT 0,           -- 개인 특성 JA03xx 비트마스크
  p_none INTEGER NOT NULL DEFAULT 0,           -- JA0322 해당사항없음(개인특성)
  h_mask INTEGER NOT NULL DEFAULT 0,           -- 가구 특성 JA04xx 비트마스크
  h_none INTEGER NOT NULL DEFAULT 0,           -- JA0410 해당사항없음(가구특성)
  b_mask INTEGER NOT NULL DEFAULT 0,           -- 사업자 특성 JA11xx·JA2xxx 비트마스크
  i_mask INTEGER NOT NULL DEFAULT 0,           -- 중위소득 JA0201~JA0205 비트마스크
  synced_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_services_region ON services(region_sido, region_sggu);
CREATE INDEX IF NOT EXISTS idx_services_age ON services(age_min, age_max);
CREATE INDEX IF NOT EXISTS idx_services_views ON services(views DESC);

-- detail_cache: 서비스별 상세내용(구비서류·온라인신청 URL 등) 7일 캐싱
CREATE TABLE IF NOT EXISTS detail_cache (
  service_id TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_detail_cache_expires ON detail_cache(expires_at);

-- match_cache: 조건 조합별 매칭 결과 12시간 캐싱 (개인 식별 정보 없음)
CREATE TABLE IF NOT EXISTS match_cache (
  cache_key TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_match_cache_expires ON match_cache(expires_at);

-- rate_events: IP 원문 대신 'welfare-finder:' + SHA-256 16자 해시만 단기 보관
CREATE TABLE IF NOT EXISTS rate_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_key TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_events_key ON rate_events(client_key, created_at);

-- api_usage: 날짜별 외부 API(보조금24) 호출 횟수 — 일일 상한 가드
CREATE TABLE IF NOT EXISTS api_usage (
  day TEXT NOT NULL,
  source TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, source)
);

-- sync_state: 동기화 진행 상태 (phase·cursor·last_full_at·lock_until·total)
CREATE TABLE IF NOT EXISTS sync_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);
