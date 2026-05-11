// Shared auth + API utilities for ClaudeBidding dashboard

const API = {
  // Fetch Supabase config from backend
  async getSupabaseConfig() {
    const r = await fetch('/api/supabase-config');
    return r.json();
  },

  // Get stored token
  getToken() {
    return localStorage.getItem('cb_token');
  },

  setToken(token) {
    localStorage.setItem('cb_token', token);
  },

  clearToken() {
    localStorage.removeItem('cb_token');
    localStorage.removeItem('cb_email');
  },

  getEmail() {
    return localStorage.getItem('cb_email') || '';
  },

  setEmail(email) {
    localStorage.setItem('cb_email', email);
  },

  // Authenticated fetch — redirects to /login on 401/403
  async fetch(url, options = {}) {
    const token = this.getToken();
    const headers = {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    };
    if (token) headers['Authorization'] = `Bearer ${token}`;

    const res = await fetch(url, { ...options, headers });

    if (res.status === 401 || res.status === 403) {
      this.clearToken();
      window.location.href = '/login';
      return null;
    }
    return res;
  },

  async get(url) {
    const res = await this.fetch(url);
    if (!res) return null;
    return res.json();
  },

  async post(url, body = {}) {
    const res = await this.fetch(url, {
      method: 'POST',
      body: JSON.stringify(body),
    });
    if (!res) return null;
    return res.json();
  },
};

// Redirect to login if not authenticated
function requireAuth() {
  if (!API.getToken()) {
    window.location.href = '/login';
  }
}

// Format American odds for display (+110, -115)
function fmtOdds(odds) {
  if (odds == null) return '—';
  return odds > 0 ? `+${odds}` : `${odds}`;
}

// Format edge with color class
function edgeClass(edge) {
  if (edge == null) return 'edge-nil';
  if (edge > 0) return 'edge-pos';
  return 'edge-neg';
}

function fmtEdge(edge) {
  if (edge == null) return '—';
  return edge > 0 ? `+${edge.toFixed(1)}` : edge.toFixed(1);
}

// AI score → CSS class
function aiScoreClass(score) {
  if (score >= 7) return 'ai-score-hi';
  if (score >= 4) return 'ai-score-md';
  return 'ai-score-lo';
}

// Rank → CSS class
function rankClass(rank) {
  if (rank === 1) return 'rank rank-1';
  if (rank === 2) return 'rank rank-2';
  if (rank === 3) return 'rank rank-3';
  return 'rank';
}

// Format date for display
function fmtDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

// Over/under badge HTML
function ouBadge(result) {
  if (!result) return '<span class="badge badge-pending">Pending</span>';
  const cls = result === 'over' ? 'badge-over' : result === 'under' ? 'badge-under' : 'badge-push';
  return `<span class="badge ${cls}">${result.toUpperCase()}</span>`;
}

// Bet recommendation HTML
function betRec(edge, bookLine, aiScore) {
  if (bookLine == null || edge == null) return '<span style="color:var(--muted)">No line</span>';
  const minScore = parseInt(localStorage.getItem('cb_min_score') || '6');
  if (Math.abs(edge) < 0.5) return '<span style="color:var(--muted)">No edge</span>';
  if (aiScore < minScore) return '<span style="color:var(--muted)">Low confidence</span>';
  const dir = edge > 0 ? 'OVER' : 'UNDER';
  const cls = edge > 0 ? 'badge-over' : 'badge-under';
  return `<span class="badge ${cls}">Bet ${dir}</span>`;
}

// Nav highlight
function setActiveNav(path) {
  document.querySelectorAll('.nav a').forEach(a => {
    a.classList.toggle('active', a.getAttribute('href') === path);
  });
}

// Shared nav HTML (insert into page)
function renderNav(email) {
  return `
    <nav class="nav">
      <a href="/" class="nav-brand">🎯 Prop<span>Genius</span></a>
      <a href="/">Today</a>
      <a href="/history">History</a>
      <a href="/accuracy">Accuracy</a>
      <a href="/parameters">Model Tuning</a>
      <div class="nav-right">
        <span style="color:var(--muted);font-size:12px">${email}</span>
        <button class="btn btn-sm" onclick="signOut()">Sign out</button>
      </div>
    </nav>`;
}

// Sport management
function getSport() {
  return localStorage.getItem('cb_sport') || 'mlb';
}

function setSport(sport) {
  localStorage.setItem('cb_sport', sport);
}

function renderSidebar(activeSport) {
  const sports = [
    { key: 'mlb', icon: '⚾', name: 'MLB Baseball' },
    { key: 'nba', icon: '🏀', name: 'NBA Basketball' },
  ];
  const items = sports.map(s =>
    `<div class="sport-item ${s.key === activeSport ? 'active' : ''}" onclick="switchSport('${s.key}')">
      <span class="sport-icon">${s.icon}</span>
      <span class="sport-name">${s.name}</span>
    </div>`
  ).join('');
  return `<div class="sidebar">
    <div class="sidebar-label">Sport</div>
    ${items}
  </div>`;
}

async function signOut() {
  const cfg = await API.getSupabaseConfig();
  if (cfg && cfg.url && cfg.anon_key) {
    const { createClient } = supabase;
    const client = createClient(cfg.url, cfg.anon_key);
    await client.auth.signOut();
  }
  API.clearToken();
  window.location.href = '/login';
}
