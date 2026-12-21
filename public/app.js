/* 🎁 우리 동네 숨은 지원금·복지 찾기 (welfare.1yeol.com) — 프론트엔드 코어 */
(function (global) {
  'use strict';

  var CONFIG = (typeof window !== 'undefined' && window.WELFARE_CONFIG) || {};
  var SITE = (CONFIG.site && CONFIG.site.url) || 'https://welfare.1yeol.com';
  var OPTIONS = CONFIG.options || { households: [], jobs: [] };
  var REGIONS = CONFIG.regions || { sidos: [] };
  var LIMITS = CONFIG.limits || {};
  var MAX_AGE = LIMITS.maxAge || 120;
  var MATCH_LIMIT = LIMITS.matchLimit || 24;
  var URGENT_DAYS = LIMITS.urgentDays || 30;
  var RECOMMEND_SCORE = LIMITS.recommendScore || 3;
  var BOOKMARK_KEY = 'welfare_finder_bookmarks_v1';
  var BOOKMARK_MAX = 100;

  var HOUSEHOLD_LABEL = {};
  var JOB_LABEL = {};
  (OPTIONS.households || []).forEach(function (h) { HOUSEHOLD_LABEL[h.id] = h.label; });
  (OPTIONS.jobs || []).forEach(function (j) { JOB_LABEL[j.id] = j.label; });

  // ── 순수 함수 (API functions/api/[[path]].js와 같은 규칙) ──

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function formatNumber(n) {
    var v = Math.round(Number(n) || 0);
    var neg = v < 0;
    var s = String(Math.abs(v)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '-' : '') + s;
  }

  function kstToday(nowMs) {
    var ms = (nowMs == null ? Date.now() : nowMs) + 9 * 3600 * 1000;
    return new Date(ms).toISOString().slice(0, 10);
  }

  function daysBetween(fromIso, toIso) {
    var a = Date.parse(String(fromIso).slice(0, 10) + 'T00:00:00Z');
    var b = Date.parse(String(toIso).slice(0, 10) + 'T00:00:00Z');
    if (!isFinite(a) || !isFinite(b)) return null;
    return Math.round((b - a) / 86400000);
  }

  // 기간(kind·end)과 기준일 → { status, dday }
  function localPeriodStatus(kind, endIso, todayIso) {
    if (kind === 'always') return { status: 'always', dday: null };
    if (kind === 'noneeded') return { status: 'noneeded', dday: null };
    if (kind === 'dated' && endIso) {
      var d = daysBetween(todayIso, endIso);
      if (d === null) return { status: 'check', dday: null };
      return d >= 0 ? { status: 'open', dday: d } : { status: 'closed', dday: d };
    }
    return { status: 'check', dday: null };
  }

  // 상태 배지: { cls, label, urgent }
  function statusMeta(it) {
    var st = it && it.status;
    if (st === 'always') return { cls: 'always', label: '상시신청', urgent: false };
    if (st === 'noneeded') return { cls: 'always', label: '신청 불필요', urgent: false };
    if (st === 'open') {
      var d = Number(it.dday);
      if (!isFinite(d)) return { cls: 'open', label: '접수 중', urgent: false };
      if (d <= 0) return { cls: 'urgent', label: '오늘 마감', urgent: true };
      if (d <= 7) return { cls: 'urgent', label: '마감 D-' + d, urgent: true };
      if (d <= URGENT_DAYS) return { cls: 'soon', label: '마감 D-' + d, urgent: false };
      return { cls: 'open', label: 'D-' + d, urgent: false };
    }
    if (st === 'closed') return { cls: 'closed', label: '마감', urgent: false };
    return { cls: 'check', label: '기한 확인', urgent: false };
  }

  function buildCriteria(criteria) {
    var out = [];
    if (criteria.age !== null && criteria.age !== undefined && criteria.age !== '') out.push('만 ' + criteria.age + '세');
    var region = (criteria.sido || '') + (criteria.sggu ? ' ' + criteria.sggu : (criteria.sido ? ' 전체' : ''));
    if (region) out.push(region);
    (criteria.households || []).forEach(function (h) { if (HOUSEHOLD_LABEL[h]) out.push(HOUSEHOLD_LABEL[h]); });
    if (criteria.job && criteria.job !== 'none' && JOB_LABEL[criteria.job]) out.push(JOB_LABEL[criteria.job]);
    return out;
  }

  function buildQuery(criteria) {
    var parts = [];
    parts.push('age=' + encodeURIComponent(String(criteria.age)));
    parts.push('sido=' + encodeURIComponent(criteria.sido || ''));
    if (criteria.sggu) parts.push('sggu=' + encodeURIComponent(criteria.sggu));
    if (criteria.households && criteria.households.length) parts.push('household=' + encodeURIComponent(criteria.households.join(',')));
    if (criteria.job) parts.push('job=' + encodeURIComponent(criteria.job));
    return parts.join('&');
  }

  function parseCriteriaFromSearch(search) {
    var s = String(search || '').replace(/^\?/, '');
    var map = {};
    s.split('&').forEach(function (kv) {
      if (!kv) return;
      var i = kv.indexOf('=');
      var k = i >= 0 ? kv.slice(0, i) : kv;
      var v = i >= 0 ? kv.slice(i + 1) : '';
      try { map[k] = decodeURIComponent(v.replace(/\+/g, ' ')); } catch (e) { /* noop */ }
    });
    if (!map.age || !/^\d{1,3}$/.test(map.age)) return null;
    var age = parseInt(map.age, 10);
    if (age < 0 || age > MAX_AGE) return null;
    if (!map.sido) return null;
    var ok = false;
    (REGIONS.sidos || []).forEach(function (sd) { if (sd.name === map.sido) ok = true; });
    if (!ok) return null;
    var households = (map.household || '').split(',').filter(function (h) { return h && HOUSEHOLD_LABEL[h]; });
    var job = map.job && JOB_LABEL[map.job] ? map.job : 'none';
    return { age: age, sido: map.sido, sggu: map.sggu || '', households: households, job: job };
  }

  function shareUrl(criteria) {
    return SITE.replace(/\/+$/, '') + '/?' + buildQuery(criteria);
  }

  // ── 북마크 (localStorage) ──

  function loadBookmarks(storage) {
    try {
      var raw = storage && storage.getItem(BOOKMARK_KEY);
      var arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.filter(function (x) { return x && x.id; }) : [];
    } catch (e) {
      return [];
    }
  }

  function saveBookmarks(storage, arr) {
    try {
      if (storage) storage.setItem(BOOKMARK_KEY, JSON.stringify(arr.slice(0, BOOKMARK_MAX)));
    } catch (e) { /* 저장 실패는 조용히 무시 */ }
  }

  function isBookmarked(arr, id) {
    for (var i = 0; i < (arr || []).length; i++) if (arr[i] && arr[i].id === id) return true;
    return false;
  }

  function bookmarkSnapshot(item) {
    return {
      id: item.id, name: item.name, summary: item.summary, field: item.field, agency: item.agency,
      scope: item.scope, region: item.region, method: item.method, online: !!item.online,
      period: item.period || { kind: 'check', end: '' }, status: item.status, dday: item.dday,
      views: item.views || 0, score: item.score || 0, tags: item.tags || [], cond: item.cond || [],
      detailUrl: item.detailUrl || '',
    };
  }

  // 추가/제거 후 새 배열 반환
  function toggleBookmark(storage, item) {
    var arr = loadBookmarks(storage);
    var idx = -1;
    for (var i = 0; i < arr.length; i++) if (arr[i].id === item.id) { idx = i; break; }
    if (idx >= 0) {
      arr.splice(idx, 1);
    } else {
      arr.unshift(bookmarkSnapshot(item));
    }
    saveBookmarks(storage, arr);
    return arr;
  }

  // 북마크 탭에 보여줄 항목: 오늘 기준으로 상태 재계산
  function decorateBookmarks(arr, todayIso) {
    return (arr || []).map(function (b) {
      var p = b.period || { kind: 'check', end: '' };
      var st = localPeriodStatus(p.kind, p.end, todayIso);
      var out = {};
      for (var k in b) if (Object.prototype.hasOwnProperty.call(b, k)) out[k] = b[k];
      out.status = st.status;
      out.dday = st.dday;
      return out;
    });
  }

  // 결과 목록 필터 (클라이언트 테스트용 — 실제 목록은 API tab 파라미터로 가져옴)
  function filterItems(items, tab, showClosed) {
    var list = (items || []).slice();
    if (!showClosed) list = list.filter(function (it) { return it.status !== 'closed'; });
    if (tab === 'recommended') list = list.filter(function (it) { return (it.score || 0) >= RECOMMEND_SCORE; });
    else if (tab === 'urgent') list = list.filter(function (it) { return it.status === 'open' && it.dday !== null && it.dday <= URGENT_DAYS; });
    return list;
  }

  // ── 카드 렌더 ──

  function renderCard(it, bookmarkedIds, opts) {
    opts = opts || {};
    var m = statusMeta(it);
    var bm = isBookmarked(bookmarkedIds, it.id);
    var tagsHtml = (it.tags || []).map(function (t) {
      return '<span class="tag">' + escapeHtml(t) + '</span>';
    }).join('');
    if (it.online) tagsHtml += '<span class="tag tag-online">온라인 신청</span>';
    if (it.scope === 'local' && it.region) tagsHtml += '<span class="tag tag-local">' + escapeHtml(it.region) + '</span>';
    return '' +
      '<article class="grant-card' + (m.cls === 'closed' ? ' is-closed' : '') + '" data-id="' + escapeHtml(it.id) + '">' +
        '<div class="grant-top">' +
          '<span class="grant-field">' + escapeHtml(it.field || '지원금') + '</span>' +
          '<span class="grant-status status-' + m.cls + '">' + escapeHtml(m.label) + '</span>' +
        '</div>' +
        '<h3 class="grant-name"><button type="button" class="grant-open" data-id="' + escapeHtml(it.id) + '">' + escapeHtml(it.name) + '</button></h3>' +
        '<p class="grant-agency">' + escapeHtml(it.agency || '') + '</p>' +
        '<p class="grant-summary">' + escapeHtml(it.summary || '') + '</p>' +
        '<div class="grant-tags">' + tagsHtml + '</div>' +
        '<div class="grant-actions">' +
          '<button type="button" class="btn-detail grant-open" data-id="' + escapeHtml(it.id) + '">자세히 보기</button>' +
          '<button type="button" class="btn-bookmark' + (bm ? ' is-on' : '') + '" data-id="' + escapeHtml(it.id) + '" aria-pressed="' + (bm ? 'true' : 'false') + '">' + (bm ? '★ 관심' : '☆ 관심') + '</button>' +
        '</div>' +
      '</article>';
  }

  function renderDetailHtml(detail, item) {
    var d = detail || {};
    var it = item || {};
    var m = statusMeta(it);
    function block(title, text) {
      if (!text) return '';
      return '<section class="detail-block"><h3>' + escapeHtml(title) + '</h3><p>' + escapeHtml(text).replace(/\n/g, '<br>') + '</p></section>';
    }
    var cond = (it.cond || []);
    var condHtml = cond.length
      ? '<section class="detail-block"><h3>지원 조건 코드</h3><div class="detail-cond">' + cond.map(function (c) { return '<span class="tag">' + escapeHtml(c) + '</span>'; }).join('') + '</div><p class="detail-hint">나이·가구·직업 등 조건 코드를 기준으로 추린 조건이에요. 소득·재산 등 세부 요건은 아래 선정기준 원문을 확인하세요.</p></section>'
      : '';
    var actions = '';
    if (d.onlineUrl) {
      actions += '<a class="btn-primary detail-link" href="' + escapeHtml(d.onlineUrl) + '" target="_blank" rel="noopener">온라인 신청 바로가기 →</a>';
    }
    if (it.detailUrl || d.detailUrl) {
      actions += '<a class="btn-ghost detail-link" href="' + escapeHtml(it.detailUrl || '') + '" target="_blank" rel="noopener">정부24에서 확인하기 →</a>';
    }
    return '' +
      '<div class="detail-head">' +
        '<span class="grant-field">' + escapeHtml(it.field || '지원금') + '</span>' +
        '<span class="grant-status status-' + m.cls + '">' + escapeHtml(m.label) + '</span>' +
      '</div>' +
      '<h2 id="modal-title" class="detail-title">' + escapeHtml(d.name || it.name || '') + '</h2>' +
      '<p class="detail-agency">' + escapeHtml(d.agency || it.agency || '') + '</p>' +
      (it.period && it.period.kind === 'dated' && it.period.end ? '<p class="detail-period">신청기한: ' + escapeHtml(it.period.end) + ' 까지</p>' : '') +
      '<div class="detail-actions">' + actions + '</div>' +
      block('지원 내용', d.content) +
      block('지원 대상', d.target) +
      block('선정 기준', d.criteria) +
      block('신청 방법', d.method) +
      block('신청 기한', d.period) +
      block('구비 서류', d.documents) +
      block('접수 기관', d.reception) +
      block('문의처', d.contact) +
      block('지원 목적', d.purpose) +
      block('근거 법령', d.law) +
      condHtml +
      '<p class="detail-foot">데이터 기준: 행정안전부 보조금24 공공서비스(혜택) 정보 · 최종 수정 ' + escapeHtml(d.modifiedAt || '—') + '</p>';
  }

  // ── DOM (브라우저에서만 실행) ──

  function init() {
    if (typeof document === 'undefined') return;
    var $ = function (id) { return document.getElementById(id); };
    var form = $('finder-form');
    var ageInput = $('age-input');
    var sidoSelect = $('sido-select');
    var sgguSelect = $('sggu-select');
    var errorBox = $('finder-error');
    var resultsSection = $('results');
    var resultsList = $('results-list');
    var resultsEmpty = $('results-empty');
    var btnMore = $('btn-more');
    var storage = null;
    try { storage = window.localStorage; } catch (e) { storage = null; }

    var state = {
      criteria: null,
      items: [],
      counts: {},
      total: 0,
      offset: 0,
      hasMore: false,
      tab: 'all',
      showClosed: false,
      cached: false,
      bookmarks: loadBookmarks(storage),
      popular: [],
      currentModalItem: null,
    };

    function showError(msg) {
      if (!errorBox) return;
      errorBox.textContent = msg;
      errorBox.hidden = false;
    }
    function clearError() {
      if (!errorBox) return;
      errorBox.textContent = '';
      errorBox.hidden = true;
    }

    function fillSggu(sido, keep) {
      var sggus = [];
      (REGIONS.sidos || []).forEach(function (sd) { if (sd.name === sido) sggus = sd.sggus || []; });
      var html = '<option value="">' + (sggus.length ? '시/군/구 선택 (전체)' : '시/군/구 없음 (시 전체)') + '</option>';
      sggus.forEach(function (g) { html += '<option value="' + escapeHtml(g) + '">' + escapeHtml(g) + '</option>'; });
      sgguSelect.innerHTML = html;
      sgguSelect.value = keep && sggus.indexOf(keep) >= 0 ? keep : '';
    }

    function readForm() {
      var ageRaw = String(ageInput.value || '').trim();
      if (!/^\d{1,3}$/.test(ageRaw)) return { error: '나이를 숫자로 입력해 주세요 (0~' + MAX_AGE + '세).' };
      var age = parseInt(ageRaw, 10);
      if (age < 0 || age > MAX_AGE) return { error: '나이는 0~' + MAX_AGE + '세 사이로 입력해 주세요.' };
      var sido = sidoSelect.value;
      if (!sido) return { error: '시/도를 선택해 주세요.' };
      var households = [];
      var checked = form.querySelectorAll('input[name="household"]:checked');
      for (var i = 0; i < checked.length; i++) households.push(checked[i].value);
      var jobEl = form.querySelector('input[name="job"]:checked');
      var job = jobEl ? jobEl.value : 'none';
      return { criteria: { age: age, sido: sido, sggu: sgguSelect.value || '', households: households, job: job } };
    }

    function applyForm(criteria) {
      if (!criteria) return;
      ageInput.value = String(criteria.age);
      sidoSelect.value = criteria.sido;
      fillSggu(criteria.sido, criteria.sggu || '');
      var boxes = form.querySelectorAll('input[name="household"]');
      for (var i = 0; i < boxes.length; i++) boxes[i].checked = (criteria.households || []).indexOf(boxes[i].value) >= 0;
      var jobs = form.querySelectorAll('input[name="job"]');
      for (var j = 0; j < jobs.length; j++) jobs[j].checked = (jobs[j].value === (criteria.job || 'none'));
    }

    function updateBookmarkButtons() {
      var cards = resultsList.querySelectorAll('.btn-bookmark');
      for (var i = 0; i < cards.length; i++) {
        var id = cards[i].getAttribute('data-id');
        var on = isBookmarked(state.bookmarks, id);
        cards[i].classList.toggle('is-on', on);
        cards[i].setAttribute('aria-pressed', on ? 'true' : 'false');
        cards[i].textContent = on ? '★ 관심' : '☆ 관심';
      }
      $('cnt-bookmark').textContent = String(state.bookmarks.length);
    }

    function renderTabs() {
      var tabs = document.querySelectorAll('.result-tab');
      for (var i = 0; i < tabs.length; i++) {
        var on = tabs[i].getAttribute('data-tab') === state.tab;
        tabs[i].classList.toggle('is-active', on);
        tabs[i].setAttribute('aria-selected', on ? 'true' : 'false');
      }
      var c = state.counts || {};
      $('cnt-all').textContent = String(state.showClosed ? (c.total || 0) : (c.open || 0));
      $('cnt-recommended').textContent = String(c.recommended || 0);
      $('cnt-urgent').textContent = String(c.urgent || 0);
      $('cnt-bookmark').textContent = String(state.bookmarks.length);
    }

    function renderResultsHead() {
      var cr = state.criteria || {};
      $('result-criteria').innerHTML = buildCriteria(cr).map(function (t) {
        return '<span class="criteria-chip">' + escapeHtml(t) + '</span>';
      }).join('');
      $('result-count').textContent = formatNumber(state.total);
      var badge = $('cache-badge');
      if (badge) {
        badge.hidden = false;
        badge.textContent = state.cached ? '저장된 결과(캐시)' : '방금 조회';
      }
      renderTabs();
    }

    function renderList() {
      var items = state.items;
      if (state.tab === 'bookmark') {
        items = decorateBookmarks(state.bookmarks, kstToday());
        resultsList.innerHTML = items.map(function (it) { return renderCard(it, state.bookmarks); }).join('');
        resultsEmpty.hidden = items.length > 0;
        resultsEmpty.textContent = '아직 관심 지원금이 없어요. 카드의 ☆ 관심 버튼을 누르면 여기에 저장돼요.';
        btnMore.hidden = true;
        updateBookmarkButtons();
        return;
      }
      resultsList.innerHTML = items.map(function (it) { return renderCard(it, state.bookmarks); }).join('');
      resultsEmpty.hidden = items.length > 0;
      resultsEmpty.textContent = state.tab === 'urgent'
        ? '신청기한이 30일 이내로 남은 지원금이 없어요.'
        : (state.tab === 'recommended' ? '추천 매칭이 없어요. 다른 조건으로 찾아보세요.' : '조건에 맞는 지원금이 없어요. 나이·지역·가구형태를 바꿔 다시 찾아보세요.');
      btnMore.hidden = !state.hasMore;
      updateBookmarkButtons();
    }

    function fetchMatch(opts) {
      opts = opts || {};
      var cr = state.criteria;
      if (!cr) return;
      var append = !!opts.append;
      var params = buildQuery(cr) +
        '&tab=' + encodeURIComponent(state.tab === 'bookmark' ? 'all' : state.tab) +
        '&includeClosed=' + (state.showClosed ? '1' : '0') +
        '&offset=' + (append ? state.offset : 0) + '&limit=' + MATCH_LIMIT;
      if (btnMore) btnMore.disabled = true;
      fetch('/api/match?' + params, { headers: { Accept: 'application/json' } })
        .then(function (res) {
          return res.json().catch(function () { return { ok: false, error: 'server_error' }; }).then(function (data) {
            return { status: res.status, data: data };
          });
        })
        .then(function (out) {
          var data = out.data || {};
          if (out.status !== 200 || !data.ok) {
            showError(data.message || '지원금을 찾지 못했어요. 잠시 후 다시 시도해 주세요.');
            return;
          }
          clearError();
          state.cached = !!data.cached;
          state.counts = data.counts || {};
          state.total = Number(data.total) || 0;
          state.offset = (append ? state.offset : 0) + (data.items || []).length;
          state.hasMore = !!data.hasMore;
          if (append) state.items = state.items.concat(data.items || []);
          else state.items = data.items || [];
          resultsSection.hidden = false;
          renderResultsHead();
          renderList();
          if (!append && resultsSection.scrollIntoView) {
            resultsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        })
        .catch(function () {
          showError('네트워크 연결을 확인하고 다시 시도해 주세요.');
        })
        .then(function () { if (btnMore) btnMore.disabled = false; });
    }

    function runSearch(criteria, opts) {
      opts = opts || {};
      state.criteria = criteria;
      state.tab = opts.tab || 'all';
      state.showClosed = false;
      state.items = [];
      state.offset = 0;
      $('show-closed').checked = false;
      $('results-note').textContent = '';
      if (!opts.skipUrl) {
        try {
          if (window.history && window.history.replaceState) window.history.replaceState(null, '', '/?' + buildQuery(criteria));
        } catch (e) { /* noop */ }
      }
      fetchMatch();
    }

    // ── 상세 모달 ──
    function openModal(item) {
      var modal = $('detail-modal');
      var body = $('modal-body');
      state.currentModalItem = item;
      body.innerHTML = renderDetailHtml(null, item) + '<p class="detail-loading">상세 내용을 불러오는 중…</p>';
      var detailActions = body.querySelector('.detail-actions');
      if (detailActions) detailActions.innerHTML = '<span class="detail-loading">불러오는 중…</span>';
      modal.hidden = false;
      document.body.classList.add('modal-open');
      $('modal-close').focus();
      fetch('/api/service?id=' + encodeURIComponent(item.id), { headers: { Accept: 'application/json' } })
        .then(function (res) {
          return res.json().catch(function () { return { ok: false }; }).then(function (data) { return { status: res.status, data: data }; });
        })
        .then(function (out) {
          if (state.currentModalItem !== item) return;
          var data = out.data || {};
          if (out.status === 200 && data.ok && data.detail) {
            body.innerHTML = renderDetailHtml(data.detail, item);
          } else {
            var loading = body.querySelector('.detail-loading');
            if (loading) loading.textContent = (data && data.message) || '상세 내용을 불러오지 못했어요. 잠시 후 다시 시도해 주세요.';
          }
        })
        .catch(function () {
          var loading = body.querySelector('.detail-loading');
          if (loading) loading.textContent = '네트워크 연결을 확인하고 다시 시도해 주세요.';
        });
    }

    function closeModal() {
      var modal = $('detail-modal');
      modal.hidden = true;
      state.currentModalItem = null;
      document.body.classList.remove('modal-open');
    }

    function findItem(id) {
      for (var i = 0; i < state.items.length; i++) if (state.items[i].id === id && state.tab !== 'bookmark') return state.items[i];
      for (var j = 0; j < state.bookmarks.length; j++) if (state.bookmarks[j].id === id) return state.bookmarks[j];
      for (var k = 0; k < state.popular.length; k++) if (state.popular[k].id === id) return state.popular[k];
      return null;
    }

    // ── 인기 지원금 ──
    function loadPopular() {
      fetch('/api/popular', { headers: { Accept: 'application/json' } })
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (!data || !data.ok) return;
          state.popular = data.items || [];
          var list = $('popular-list');
          list.innerHTML = state.popular.map(function (it, idx) {
            var m = statusMeta(it);
            return '<li class="popular-item">' +
              '<span class="popular-rank">' + (idx + 1) + '</span>' +
              '<span class="popular-main">' +
                '<button type="button" class="popular-open" data-id="' + escapeHtml(it.id) + '">' + escapeHtml(it.name) + '</button>' +
                '<span class="popular-meta">' + escapeHtml(it.agency || '') + ' · 조회 ' + formatNumber(it.views) + '</span>' +
              '</span>' +
              '<span class="grant-status status-' + m.cls + '">' + escapeHtml(m.label) + '</span>' +
            '</li>';
          }).join('');
          $('popular-empty').hidden = state.popular.length > 0;
        })
        .catch(function () { /* 인기 목록 실패는 조용히 무시 */ });
    }

    // ── 이벤트 ──
    sidoSelect.addEventListener('change', function () { fillSggu(sidoSelect.value, ''); });

    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      clearError();
      var r = readForm();
      if (r.error) { showError(r.error); return; }
      runSearch(r.criteria);
    });

    $('finder-reset').addEventListener('click', function () {
      form.reset();
      fillSggu('', '');
      clearError();
      try { if (window.history && window.history.replaceState) window.history.replaceState(null, '', '/'); } catch (e) { /* noop */ }
      resultsSection.hidden = true;
      state.criteria = null;
      state.items = [];
    });

    document.addEventListener('click', function (ev) {
      var t = ev.target;
      // 탭
      var tabBtn = t.closest ? t.closest('.result-tab') : null;
      if (tabBtn) {
        state.tab = tabBtn.getAttribute('data-tab') || 'all';
        state.items = [];
        state.offset = 0;
        if (state.tab === 'bookmark') {
          renderTabs();
          renderList();
          $('results-note').textContent = '이 브라우저에만 저장된 관심 지원금이에요.';
        } else if (state.criteria) {
          $('results-note').textContent = '';
          fetchMatch();
        }
        return;
      }
      // 관심(북마크) 버튼
      var bmBtn = t.closest ? t.closest('.btn-bookmark') : null;
      if (bmBtn) {
        var bid = bmBtn.getAttribute('data-id');
        var item = findItem(bid);
        if (item) {
          state.bookmarks = toggleBookmark(storage, item);
          updateBookmarkButtons();
          if (state.tab === 'bookmark') renderList();
          renderTabs();
        }
        return;
      }
      // 카드 열기
      var openBtn = t.closest ? t.closest('.grant-open') : null;
      if (openBtn) {
        var oid = openBtn.getAttribute('data-id');
        var oitem = findItem(oid);
        if (oitem) openModal(oitem);
        return;
      }
      var popBtn = t.closest ? t.closest('.popular-open') : null;
      if (popBtn) {
        var pid = popBtn.getAttribute('data-id');
        var pitem = findItem(pid);
        if (pitem) openModal(pitem);
        return;
      }
      if (t && (t.id === 'modal-close' || t.id === 'modal-backdrop')) closeModal();
    });

    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && !$('detail-modal').hidden) closeModal();
    });

    $('show-closed').addEventListener('change', function () {
      state.showClosed = !!this.checked;
      if (state.tab !== 'bookmark' && state.criteria) fetchMatch();
      renderTabs();
    });

    btnMore.addEventListener('click', function () {
      if (!state.hasMore) return;
      fetchMatch({ append: true });
    });

    // ── 초기화 ──
    fillSggu('', '');
    renderTabs();
    var initial = parseCriteriaFromSearch(window.location ? window.location.search : '');
    if (initial) {
      applyForm(initial);
      runSearch(initial, { skipUrl: true });
    }
    loadPopular();
    document.documentElement.setAttribute('data-ready', '1');
  }

  global.WelfareCore = {
    escapeHtml: escapeHtml,
    formatNumber: formatNumber,
    kstToday: kstToday,
    daysBetween: daysBetween,
    localPeriodStatus: localPeriodStatus,
    statusMeta: statusMeta,
    buildCriteria: buildCriteria,
    buildQuery: buildQuery,
    parseCriteriaFromSearch: parseCriteriaFromSearch,
    shareUrl: shareUrl,
    loadBookmarks: loadBookmarks,
    saveBookmarks: saveBookmarks,
    isBookmarked: isBookmarked,
    bookmarkSnapshot: bookmarkSnapshot,
    toggleBookmark: toggleBookmark,
    decorateBookmarks: decorateBookmarks,
    filterItems: filterItems,
    renderCard: renderCard,
    renderDetailHtml: renderDetailHtml,
    BOOKMARK_KEY: BOOKMARK_KEY,
    matchLimit: MATCH_LIMIT,
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
