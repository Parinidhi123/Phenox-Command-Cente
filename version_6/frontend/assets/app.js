const API = '/api';
const TOKEN = 'aurelia_v6_token';
const app = document.querySelector('#app');
const COLUMNS = [
  ['TODO', 'To do'],
  ['IN_PROGRESS', 'In progress'],
  ['IN_REVIEW', 'In review'],
  ['DONE', 'Done'],
];
const state = {
  ctx: null,
  page: 'dashboard',
  dashboard: null,
  projects: [],
  project: null,
  members: [],
  tasks: [],
  activity: [],
  drawer: null,
  tab: 'details',
};
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s = '') => String(s ?? '').replace(/[&<>'"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[c]));
const fmt = d => d ? new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : 'No date';
const overdue = t => t.dueDate && new Date(`${t.dueDate}T00:00:00`) < new Date() && t.status !== 'DONE';

function setTheme() { document.documentElement.classList.toggle('dark', localStorage.theme === 'dark'); }
setTheme();
function toast(msg) { const el = document.createElement('div'); el.className = 'toast'; el.textContent = msg; document.body.append(el); setTimeout(() => el.remove(), 3000); }
function initials(name = '?') { return name.split(' ').map(x => x[0]).join('').slice(0, 2).toUpperCase(); }
function avatar(u = {}) { return `<span class="avatar" style="background:${u.avatar_color || u.avatarColor || '#6d28d9'}">${initials(u.name)}</span>`; }
function statusBadge(s) { const v = String(s || '').replaceAll('_', ' '); return `<span class="badge ${['AT_RISK', 'URGENT'].includes(s) ? 'red' : ['DONE', 'COMPLETED', 'ACTIVE'].includes(s) ? 'green' : 'orange'}">${esc(v)}</span>`; }
function priorityBadge(p) { return `<span class="badge ${['URGENT','HIGH'].includes(p) ? 'red' : p === 'MEDIUM' ? 'orange' : 'green'}">${esc(p)}</span>`; }
function debounce(fn, ms) { let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); }; }
async function api(path, opt = {}) {
  const headers = { 'Content-Type': 'application/json', ...(opt.headers || {}) };
  const token = localStorage.getItem(TOKEN);
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(API + path, { ...opt, headers });
  let data = {};
  try { data = await res.json(); } catch {}
  if (!res.ok) throw new Error(data.detail || 'Request failed');
  return data;
}

async function boot() {
  const token = localStorage.getItem(TOKEN);
  if (!token) return renderAuth();
  try { state.ctx = await api('/auth/me'); renderShell(); await go('dashboard'); }
  catch { localStorage.removeItem(TOKEN); renderAuth(); }
}

function renderAuth(signup = false) {
  app.innerHTML = `
    <section class="auth">
      <div class="auth-art">
        <div class="brand"><span class="logo"></span><span>Aurelia Command Center</span></div>
        <div>
          <h1 style="font-size:54px;max-width:760px">A premium operations command center for Parinidhi Jain’s company.</h1>
          <p style="color:rgba(255,255,255,.78);max-width:680px">Manage projects, people, issues, timelines, work hours, access control, and delivery risk from one secure workspace.</p>
          <div class="grid" style="grid-template-columns:repeat(3,1fr);margin-top:26px">
            <div class="card pad" style="background:rgba(255,255,255,.12);color:white"><b>20 Members</b><p style="color:rgba(255,255,255,.7)">CEO → managers → PLs → specialists</p></div>
            <div class="card pad" style="background:rgba(255,255,255,.12);color:white"><b>10 Projects</b><p style="color:rgba(255,255,255,.7)">Real client-style delivery work</p></div>
            <div class="card pad" style="background:rgba(255,255,255,.12);color:white"><b>Secure Access</b><p style="color:rgba(255,255,255,.7)">Only company accounts can sign in</p></div>
          </div>
        </div>
        <p style="color:rgba(255,255,255,.62)">Private workspace access for verified company members.</p>
      </div>
      <div class="auth-panel">
        <div class="card auth-card">
          <div class="brand"><span class="logo"></span><span>Sign in</span></div>
          <p>Enter your company email and password.</p>
          <form class="form" id="authForm">
            <input class="input" name="email" type="email" placeholder="Company email" autocomplete="username" required>
            <input class="input" name="password" type="password" placeholder="Password" autocomplete="current-password" minlength="8" required>
            <button class="btn primary">Sign in</button>
          </form>
          <div class="row" style="margin-top:14px">
            <span class="tiny muted">Use your company-provided login.</span>
            <button class="btn secondary" id="themeBtn">Toggle theme</button>
          </div>
          <div class="auth-help">Forgot password? Contact your company admin to reset it.</div>
        </div>
      </div>
    </section>`;
  $('#themeBtn').onclick = () => { localStorage.theme = localStorage.theme === 'dark' ? 'light' : 'dark'; setTheme(); };
  $('#authForm').onsubmit = async e => {
    e.preventDefault();
    const payload = Object.fromEntries(new FormData(e.target));
    try {
      const data = await api('/auth/login', { method: 'POST', body: JSON.stringify(payload) });
      localStorage.setItem(TOKEN, data.token); state.ctx = data; renderShell(); await go('dashboard');
    } catch (err) { toast(err.message); }
  };
}

function renderShell() {
  const ctx = state.ctx;
  app.innerHTML = `
    <div class="shell">
      <aside class="sidebar">
        <div class="brand"><span class="logo"></span><span>Aurelia Command Center</span></div>
        <div class="card pad">
          <div class="row"><div>${avatar(ctx.user)}</div><div style="min-width:0;flex:1"><b>${esc(ctx.user.name)}</b><div class="tiny muted">${esc(ctx.user.title || ctx.orgRole)} · ${esc(ctx.org.name)}</div></div></div>
        </div>
        <nav class="nav">
          <button data-page="dashboard">⌘ Command Dashboard</button>
          <button data-page="projects">▦ Project Portfolio</button>
          <button data-page="hierarchy">⬡ Company Hierarchy</button>
          <button data-page="team">◉ Team Directory</button>
          <button data-page="timeline">↳ Timeline</button>
          <button data-search>⌕ Search</button>
        </nav>
        <div style="margin-top:auto" class="source-note">Clean workspace for people, projects, issue rooms, timelines, access control, and work-hour tracking.</div>
      </aside>
      <section class="main">
        <header class="topbar">
          <div><b>${esc(ctx.org.name)}</b><div class="tiny muted">${esc(ctx.org.plan)} plan · ${esc(ctx.orgRole)}</div></div>
          <div class="cluster"><button class="btn secondary" data-search>Search<span class="kbd">⌘K</span></button><button class="btn secondary" id="themeToggle">${localStorage.theme === 'dark' ? 'Light' : 'Dark'}</button><button class="btn ghost" id="logout">Logout</button></div>
        </header>
        <main class="content" id="view"></main>
      </section>
    </div>`;
  $$('[data-page]').forEach(b => b.onclick = () => go(b.dataset.page));
  $$('[data-search]').forEach(b => b.onclick = openSearch);
  $('#themeToggle').onclick = () => {
    localStorage.theme = localStorage.theme === 'dark' ? 'light' : 'dark';
    setTheme();
    $('#themeToggle').textContent = localStorage.theme === 'dark' ? 'Light' : 'Dark';
  };
  $('#logout').onclick = () => { localStorage.removeItem(TOKEN); state.ctx = null; renderAuth(); };
}

// ---- Global UX glue: keyboard shortcuts + click-outside dismissal ----
function dismissTopOverlay() {
  if ($('#search')) return closeSearch();
  if ($('#modal')) return closeModal();
  if ($('#drawer')) return closeDrawer();
  if ($('#personDrawer')) return closePersonDrawer();
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { dismissTopOverlay(); return; }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    if (!localStorage.getItem(TOKEN)) return;
    e.preventDefault();
    if (!$('#search')) openSearch();
  }
});
// Click on the dim backdrop (but not on inner panel) closes the overlay.
document.addEventListener('mousedown', e => {
  const t = e.target;
  if (!t || !t.classList) return;
  if (t.id === 'modal') closeModal();
  if (t.id === 'drawer') closeDrawer();
  if (t.id === 'personDrawer') closePersonDrawer();
  if (t.id === 'search') closeSearch();
});

async function go(page, id = null) {
  state.page = page;
  $$('[data-page]').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  if (page === 'dashboard') return loadDashboard();
  if (page === 'projects') return loadProjects();
  if (page === 'team') return loadTeam();
  if (page === 'hierarchy') return loadHierarchy();
  if (page === 'timeline') return loadTimeline();
  if (page === 'project') return loadProject(id);
}
function loading(title = 'Loading') { $('#view').innerHTML = `<div class="hero"><div><h1>${title}</h1><p>Fetching live data from the FastAPI backend…</p></div></div><div class="grid stats">${Array.from({ length: 6 }, (_, i) => `<div class="card stat"><div class="label">Loading</div><div class="value">${i % 2 ? '—' : '••'}</div></div>`).join('')}</div>`; }
function stat(label, value, tone = 'brand') { return `<div class="card stat"><div class="label">${esc(label)}</div><div class="value ${tone}">${esc(value)}</div></div>`; }
function projectRow(p) { return `<button class="project-card" onclick="go('project','${p.id}')">${projectMiniGraphic(p)}<div class="row"><div><b>${esc(p.name)}</b><div class="tiny muted">${esc(p.clientName || p.client_name || 'Internal')}</div></div>${statusBadge(p.status)}</div><p>${esc(p.description || '')}</p><div class="bar"><span style="width:${p.progress}%"></span></div><div class="row tiny muted" style="margin-top:8px"><span>${p.progress}% complete</span><span>${p.loggedHours}/${p.budgetHours}h</span></div></button>`; }
function dashTask(t) { return `<button class="timeline-item" style="text-align:left" onclick="go('project','${t.projectId}')"><div class="row"><b>${esc(t.title)}</b>${priorityBadge(t.priority)}</div><div class="tiny muted">${esc(t.projectName)} · due ${fmt(t.dueDate)}</div></button>`; }
function ringChart(label, value, total, tone = 'brand') {
  const pct = total ? Math.min(100, Math.round((value / total) * 100)) : 0;
  const dash = Math.round(220 * pct / 100);
  return `<div class="ring-card"><svg viewBox="0 0 88 88"><circle cx="44" cy="44" r="35" class="ring-bg"></circle><circle cx="44" cy="44" r="35" class="ring-fg ${tone}" stroke-dasharray="${dash} ${220-dash}"></circle></svg><div><b>${pct}%</b><span>${esc(label)}</span></div></div>`;
}
function dashboardGraphic(c) {
  return `<div class="dashboard-graphic card"><div class="graphic-top"><span class="badge brand">LIVE COMPANY OS</span><span class="tiny muted">Aurelia Works</span></div><div class="orbit"><span></span><span></span><span></span><span></span><div class="orbit-core"><b>${c.projects}</b><small>Projects</small></div></div><div class="ring-grid">${ringChart('Done', c.done, c.tasks, 'green')}${ringChart('At risk', c.atRisk, c.projects, 'red')}${ringChart('Review', c.inReview, c.tasks, 'orange')}</div></div>`;
}
function projectMiniGraphic(p) {
  const risk = p.status === 'AT_RISK' || p.overdueCount > 0;
  return `<div class="project-visual ${risk ? 'risk' : ''}"><div class="spark"><i style="height:${20 + (p.progress % 55)}%"></i><i style="height:${35 + (p.taskCount % 45)}%"></i><i style="height:${30 + (p.memberCount % 50)}%"></i><i style="height:${Math.min(95, 25 + p.loggedHours / Math.max(1,p.budgetHours) * 90)}%"></i></div><div class="visual-node"></div></div>`;
}

async function loadDashboard() {
  loading('Command dashboard');
  try {
    state.dashboard = await api('/dashboard');
    const d = state.dashboard, c = d.counts;
    $('#view').innerHTML = `
      <section class="hero hero-showcase"><div class="hero-copy"><span class="eyebrow">CEO COMMAND VIEW</span><h1>Command dashboard</h1><p>Company-level visibility across people, project delivery, risk, workload, issue rooms, hours, and audit activity.</p><div class="cluster hero-actions"><button class="btn secondary" onclick="openSearch()">⌘K Search</button><button class="btn secondary" onclick="companyMemberModal()">+ Company member</button><button class="btn primary" onclick="projectModal()">+ New project</button></div></div>${dashboardGraphic(c)}</section>
      <section class="grid stats">${stat('Projects', c.projects)}${stat('People', c.members)}${stat('Open tasks', c.tasks - c.done)}${stat('Overdue', c.overdue, 'red')}${stat('At risk', c.atRisk, 'orange')}${stat('Budget hrs', c.budgetHours)}</section>
      <section class="grid executive-grid" style="margin-top:18px"><div class="card pad"><div class="row"><h2>Portfolio health</h2><button class="btn ghost" onclick="go('projects')">View all</button></div><div class="grid">${d.projects.slice(0, 6).map(projectRow).join('')}</div></div><div class="card pad"><h2>Status mix</h2><div class="mini-chart">${[c.todo, c.inProgress, c.inReview, c.done].map(x => `<span style="height:${Math.max(14, x * 11)}px"></span>`).join('')}</div><div class="cluster tiny muted"><span>Todo</span><span>Progress</span><span>Review</span><span>Done</span></div></div></section>
      <section class="grid three-col" style="margin-top:18px"><div class="card pad"><h2>My week</h2><div class="timeline">${d.myTasks.map(dashTask).join('') || '<div class="empty">No assigned open tasks.</div>'}</div></div><div class="card pad"><h2>Overdue risk</h2><div class="timeline">${d.overdueTasks.map(dashTask).join('') || '<div class="empty">No overdue tasks.</div>'}</div></div><div class="card pad"><h2>Team workload</h2><div class="timeline">${d.workload.slice().sort((a,b)=>b.openTasks-a.openTasks).slice(0,8).map(w => `<div class="timeline-item row"><div class="cluster">${avatar(w.user)}<div><b>${esc(w.user.name)}</b><div class="tiny muted">${w.openTasks} open · ${w.hours} est hrs</div></div></div>${statusBadge(w.openTasks > 4 ? 'AT_RISK' : 'ACTIVE')}</div>`).join('')}</div></div></section>
      <section class="card pad" style="margin-top:18px"><h2>Latest activity</h2><div class="timeline">${d.activity.map(a => `<div class="timeline-item row"><div><b>${esc(a.actor_name || 'System')}</b> ${esc(a.detail)}<div class="tiny muted">${esc(a.action)} · ${new Date(a.created_at).toLocaleString()}</div></div></div>`).join('')}</div></section>`;
  } catch (e) { $('#view').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

async function loadProjects() {
  loading('Project portfolio');
  try {
    const d = await api('/projects'); state.projects = d.projects;
    $('#view').innerHTML = `<section class="hero"><div><h1>Project portfolio</h1><p>Real-life client projects with progress, risk, members, tasks, hours, and ownership.</p></div><button class="btn primary" onclick="projectModal()">+ New project</button></section><section class="grid projects">${d.projects.map(projectCard).join('') || '<div class="empty">Create your first project.</div>'}</section>`;
  } catch (e) { toast(e.message); }
}
function projectCard(p) { return `<button class="project-card" onclick="go('project','${p.id}')">${projectMiniGraphic(p)}<div class="row"><div><h2>${esc(p.name)}</h2><div class="tiny muted">${esc(p.clientName || 'Internal')}</div></div>${statusBadge(p.status)}</div><p>${esc(p.description || 'No description')}</p><div class="bar"><span style="width:${p.progress}%"></span></div><div class="row tiny muted" style="margin-top:10px"><span>${p.memberCount} people · ${p.taskCount} tasks</span><span>${p.loggedHours}/${p.budgetHours}h</span></div><div class="cluster" style="margin-top:12px"><span class="badge ${p.overdueCount ? 'red' : 'green'}">${p.overdueCount} overdue</span><span class="badge brand">${p.progress}% done</span></div></button>`; }

async function loadProject(id) {
  loading('Project workspace');
  try {
    const [p, m, t, a, msg] = await Promise.all([api(`/projects/${id}`), api(`/projects/${id}/members`), api(`/projects/${id}/tasks`), api(`/projects/${id}/activity`), api(`/projects/${id}/messages`)]);
    state.project = p.project; state.members = m.members; state.tasks = t.tasks; state.activity = a.activity; state.messages = msg.messages; renderProject();
  } catch (e) { $('#view').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}
function kanbanHtml() {
  const grouped = Object.fromEntries(COLUMNS.map(([s]) => [s, state.tasks.filter(t => t.status === s)]));
  return `<div class="grid columns">${COLUMNS.map(([s, label]) => `<div class="column" data-col="${s}"><div class="row"><b>${label}</b><span class="badge">${grouped[s].length}</span></div>${grouped[s].map(taskCard).join('') || '<div class="empty tiny">Drop tasks here.</div>'}</div>`).join('')}</div>`;
}
function renderKanban() {
  const board = $('#kanbanBoard');
  if (!board) return renderProject();
  board.innerHTML = kanbanHtml();
  wireDnD();
}
function renderProject() {
  const p = state.project;
  $('#view').innerHTML = `<section class="hero"><div><button class="btn ghost" onclick="go('projects')">← Portfolio</button><h1>${esc(p.name)}</h1><p>${esc(p.description || '')}</p><div class="cluster">${statusBadge(p.status)}<span class="badge brand">${esc(p.clientName || 'Internal')}</span><span class="badge">${p.progress}% complete</span><span class="badge ${p.overdueCount ? 'red' : 'green'}">${p.overdueCount} overdue</span></div></div><div class="cluster"><button class="btn secondary" onclick="memberModal()">+ Add project member</button><button class="btn primary" onclick="taskModal()">+ Add task</button></div></section><section class="grid project-layout"><div id="kanbanBoard">${kanbanHtml()}</div><aside class="grid"><div class="card pad"><h2>Project pulse</h2><div class="bar"><span style="width:${p.progress}%"></span></div><div class="row tiny muted" style="margin-top:8px"><span>${p.loggedHours}/${p.budgetHours} hours</span><span>Due ${fmt(p.dueDate)}</span></div></div><div class="card pad issue-room"><div class="row"><h2>Issue room</h2><button class="btn ghost" onclick="messageModal()">+ Message</button></div><div class="chat-list">${(state.messages||[]).slice(0,6).map(messageBubble).join('') || '<div class="empty tiny">No project messages yet.</div>'}</div></div><div class="card pad"><h2>Project members</h2><div class="timeline">${state.members.map(mem => `<div class="timeline-item row"><div class="cluster">${avatar(mem.user)}<div><b>${esc(mem.user.name)}</b><div class="tiny muted">${esc(mem.user.title || mem.user.email)}</div></div></div><span class="badge">${mem.role}</span></div>`).join('')}</div></div><div class="card pad"><h2>Project timeline</h2><div class="timeline">${state.activity.slice(0, 10).map(a => `<div class="timeline-item"><b>${esc(a.actor_name || 'System')}</b><div>${esc(a.detail)}</div><div class="tiny muted">${new Date(a.created_at).toLocaleString()}</div></div>`).join('')}</div></div></aside></section>`;
  wireDnD();
}
function messageBubble(m) { return `<div class="message-bubble ${m.isPinned ? 'pinned' : ''}"><div class="cluster">${avatar(m.user)}<div><b>${esc(m.user.name)}</b><div class="tiny muted">${esc(m.category)} · ${new Date(m.created_at).toLocaleString()}</div></div></div><p>${esc(m.body)}</p>${m.isPinned ? '<span class="badge orange">Pinned</span>' : ''}</div>`; }
function taskCard(t) { return `<article class="task" draggable="true" data-task="${t.id}"><div class="row"><h3>${esc(t.title)}</h3>${priorityBadge(t.priority)}</div><p class="tiny">${esc(t.description || '')}</p><div class="cluster">${(t.tags || []).slice(0, 3).map(x => `<span class="tag">${esc(x)}</span>`).join('')}</div><div class="row" style="margin-top:12px"><div class="cluster">${avatar(t.assignee || {})}<div class="tiny muted">${esc(t.assignee?.name || 'Unassigned')}<br>Due ${fmt(t.dueDate)}</div></div><span class="badge ${overdue(t) ? 'red' : 'brand'}">${t.loggedHours}/${t.estimatedHours}h</span></div></article>`; }
function wireDnD() {
  $$('.task').forEach(el => {
    el.ondragstart = e => { e.dataTransfer.setData('text/plain', el.dataset.task); el.classList.add('dragging'); };
    el.ondragend = () => el.classList.remove('dragging');
    el.onclick = () => openTask(el.dataset.task);
  });
  $$('.column').forEach(col => {
    col.ondragover = e => { e.preventDefault(); col.classList.add('drag-over'); };
    col.ondragleave = () => col.classList.remove('drag-over');
    col.ondrop = async e => {
      e.preventDefault();
      col.classList.remove('drag-over');
      const id = e.dataTransfer.getData('text/plain');
      const newStatus = col.dataset.col;
      const task = state.tasks.find(t => t.id === id);
      if (!task || task.status === newStatus) return;
      const prevStatus = task.status;
      // Optimistic: update local state and redraw only the Kanban board.
      task.status = newStatus;
      renderKanban();
      try {
        const d = await api(`/tasks/${id}`, { method: 'PATCH', body: JSON.stringify({ status: newStatus }) });
        // Keep local state aligned with the server without refetching the project.
        const idx = state.tasks.findIndex(x => x.id === id);
        if (idx >= 0 && d.task) state.tasks[idx] = d.task;
        if (state.drawer?.id === id && d.task) state.drawer = d.task;
        toast('Task moved');
      } catch (err) {
        const rollback = state.tasks.find(t => t.id === id);
        if (rollback) rollback.status = prevStatus;
        renderKanban();
        toast(err.message);
      }
    };
  });
}

async function loadHierarchy() {
  loading('Company hierarchy');
  try {
    const d = await api('/hierarchy');
    $('#view').innerHTML = `<section class="hero hero-showcase compact"><div class="hero-copy"><span class="eyebrow">ORG STRUCTURE</span><h1>Company hierarchy</h1><p>Organized like a real company: CEO, executive leadership, managers, project leads, and specialists.</p></div><div class="hierarchy-graphic card"><span>CEO</span><i></i><span>Managers</span><i></i><span>Project Leads</span><i></i><span>Specialists</span></div><button class="btn primary" onclick="companyMemberModal()">+ Company member</button></section><section class="org-chart">${d.levels.map(level => `<div class="org-level"><div class="org-label"><b>${esc(level.label)}</b><span class="badge">${level.members.length}</span></div><div class="org-members">${level.members.map(m => `<div class="org-card">${avatar(m)}<div><b>${esc(m.name)}</b><div class="tiny muted">${esc(m.title)} · ${esc(m.department)}</div><span class="badge brand">${esc(m.role)}</span>${m.isBlocked ? '<span class="badge red">Blocked</span>' : ''}</div></div>`).join('')}</div></div>`).join('')}</section>`;
  } catch (e) { $('#view').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}
async function loadTeam() {
  loading('Team directory');
  try {
    const d = state.dashboard || await api('/dashboard'); state.dashboard = d;
    const departments = [...new Set(d.members.map(m => m.department || 'General'))];
    $('#view').innerHTML = `<section class="hero"><div><h1>Aurelia Works team</h1><p>20-member Indian company team led by Parinidhi Jain.</p></div><button class="btn primary" onclick="companyMemberModal()">+ Company member</button></section><section class="grid stats">${stat('People', d.members.length)}${stat('Departments', departments.length)}${stat('Open tasks', d.counts.tasks - d.counts.done)}${stat('At risk', d.counts.atRisk, 'orange')}${stat('Overdue', d.counts.overdue, 'red')}${stat('Logged hrs', d.counts.loggedHours)}</section><section class="grid projects" style="margin-top:18px">${d.members.map(m => { const w = d.workload.find(x => x.user.id === m.id) || { openTasks: 0, hours: 0 }; return `<div class="project-card"><div class="row"><div class="cluster">${avatar(m)}<div><h2>${esc(m.name)}</h2><div class="tiny muted">${esc(m.title || m.role)} · ${esc(m.department || 'General')}</div></div></div><div class="cluster"><span class="badge brand">${esc(m.role)}</span>${m.isBlocked ? '<span class="badge red">Blocked</span>' : '<span class="badge green">Active</span>'}</div></div><div class="bar" style="margin-top:16px"><span style="width:${Math.min(100, w.openTasks * 14)}%"></span></div><div class="row tiny muted" style="margin-top:9px"><span>${w.openTasks} open tasks</span><span>${w.hours} estimated hrs</span></div><div class="cluster" style="margin-top:12px"><button class="btn secondary" onclick="personDrawer('${m.id}')">Work details</button><button class="btn danger" onclick="toggleBlock('${m.id}', ${m.isBlocked ? 'false' : 'true'})">${m.isBlocked ? 'Unblock' : 'Block'}</button></div></div>`; }).join('')}</section>`;
  } catch (e) { $('#view').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}
async function loadTimeline() {
  loading('Company timeline');
  try {
    const d = await api('/timeline');
    $('#view').innerHTML = `<section class="hero hero-showcase compact"><div class="hero-copy"><span class="eyebrow">DELIVERY ROADMAP</span><h1>Company timeline</h1><p>Project milestones and audit activity for management review.</p></div><div class="roadmap-graphic card"><span></span><span></span><span></span><span></span><b>Live milestones</b></div><button class="btn primary" onclick="projectModal()">+ New project</button></section><section class="grid timeline-layout"><div class="card pad"><h2>Project milestones</h2><div class="timeline">${d.milestones.map(m => `<button class="timeline-item row" onclick="go('project','${m.projectId}')"><div><b>${fmt(m.date)} — ${esc(m.detail)}</b><div class="tiny muted">${esc(m.clientName || 'Internal')}</div></div>${statusBadge(m.status)}</button>`).join('')}</div></div><div class="card pad"><h2>Audit activity</h2><div class="timeline">${d.activity.map(a => `<div class="timeline-item"><b>${esc(a.actor_name || 'System')}</b><div>${esc(a.detail)}</div><div class="tiny muted">${esc(a.project_name || 'Company')} · ${esc(a.action)} · ${new Date(a.created_at).toLocaleString()}</div></div>`).join('')}</div></div></section>`;
  } catch (e) { $('#view').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

async function personDrawer(userId) {
  try {
    const d = await api(`/users/${userId}/workload`);
    $('#personDrawer')?.remove();
    const el = document.createElement('div'); el.className = 'drawer'; el.id = 'personDrawer';
    el.innerHTML = `<div class="drawer-panel"><div class="row"><div class="cluster">${avatar(d.user)}<div><h1>${esc(d.user.name)}</h1><div class="tiny muted">${esc(d.user.title)} · ${esc(d.user.department)} · ${esc(d.user.role)}</div></div></div><button class="btn secondary" onclick="closePersonDrawer()">Close</button></div><section class="grid stats" style="margin-top:18px">${stat('Open tasks', d.summary.openTasks)}${stat('Done tasks', d.summary.doneTasks)}${stat('Overdue', d.summary.overdueTasks,'red')}${stat('Est hrs', d.summary.estimatedHours)}${stat('Logged hrs', d.summary.loggedHours)}${stat('Projects', d.byProject.length)}</section><div class="grid" style="grid-template-columns:1fr 1fr;margin-top:18px"><div class="card pad"><h2>Project breakdown</h2><div class="timeline">${d.byProject.map(p=>`<div class="timeline-item"><div class="row"><b>${esc(p.projectName)}</b><span class="badge brand">${p.openTasks} open</span></div><div class="tiny muted">${esc(p.clientName||'Internal')} · ${Math.round(p.loggedHours*10)/10}/${Math.round(p.estimatedHours*10)/10}h</div><div class="bar" style="margin-top:8px"><span style="width:${Math.min(100,(p.loggedHours/Math.max(1,p.estimatedHours))*100)}%"></span></div></div>`).join('') || '<div class="empty">No assigned projects.</div>'}</div></div><div class="card pad"><h2>Recent time entries</h2><div class="timeline">${d.timeEntries.map(e=>`<div class="timeline-item"><b>${esc(e.taskTitle)}</b><div class="tiny muted">${esc(e.projectName)} · ${Math.round(e.minutes/6)/10}h · ${new Date(e.created_at).toLocaleString()}</div><p>${esc(e.note||'')}</p></div>`).join('') || '<div class="empty">No time logged.</div>'}</div></div></div><div class="card pad" style="margin-top:18px"><h2>Assigned tasks</h2><div class="timeline">${d.tasks.map(t=>`<button class="timeline-item row" onclick="closePersonDrawer();go('project','${t.projectId}')"><div><b>${esc(t.title)}</b><div class="tiny muted">${esc(t.projectName)} · ${esc(t.status)} · due ${fmt(t.dueDate)}</div></div>${priorityBadge(t.priority)}</button>`).join('') || '<div class="empty">No tasks assigned.</div>'}</div></div></div>`;
    document.body.append(el);
  } catch (e) { toast(e.message); }
}
function closePersonDrawer(){ $('#personDrawer')?.remove(); }
async function toggleBlock(userId, shouldBlock){
  let reason = '';
  if (shouldBlock) reason = prompt('Reason for blocking this account?') || 'Blocked by management';
  try { await api(`/users/${userId}/block`, { method:'PATCH', body: JSON.stringify({ isBlocked: shouldBlock, reason }) }); state.dashboard = null; await go(state.page); toast(shouldBlock ? 'Account blocked' : 'Account unblocked'); }
  catch(e){ toast(e.message); }
}
function messageModal(){
  modal(`<h2>Post in issue room</h2><form class="form" id="messageForm"><select class="input" name="category"><option>GENERAL</option><option>ISSUE</option><option>BLOCKER</option><option>RISK</option><option>DECISION</option><option>UPDATE</option></select><textarea class="input" name="body" placeholder="Write project issue, blocker, decision, or update" required></textarea><label class="tiny muted"><input type="checkbox" name="isPinned"> Pin message</label><button class="btn primary">Post message</button></form>`);
  $('#messageForm').onsubmit = async e => { e.preventDefault(); const f = new FormData(e.target); const payload = { category: f.get('category'), body: f.get('body'), isPinned: !!f.get('isPinned') }; try { await api(`/projects/${state.project.id}/messages`, { method:'POST', body: JSON.stringify(payload) }); closeModal(); await loadProject(state.project.id); toast('Message posted'); } catch(err){ toast(err.message); } };
}

async function openTask(id) { const t = state.tasks.find(x => x.id === id) || (await api(`/tasks/${id}`)).task; state.drawer = t; state.tab = 'details'; await renderDrawer(); }
async function renderDrawer() {
  const t = state.drawer; if (!t) return;
  let body = '';
  if (state.tab === 'details') body = `<div class="grid" style="grid-template-columns:1fr 1fr"><div class="card pad"><div class="label">Assignee</div><div class="cluster">${avatar(t.assignee || {})}<b>${esc(t.assignee?.name || 'Unassigned')}</b></div></div><div class="card pad"><div class="label">Delivery</div><b>${fmt(t.dueDate)} · ${t.estimatedHours}h estimate</b></div></div><p>${esc(t.description || 'No task description.')}</p><div class="cluster">${(t.tags || []).map(x => `<span class="tag">${esc(x)}</span>`).join('')}</div><form class="form" id="quickEdit" style="margin-top:16px"><select class="input" name="status">${COLUMNS.map(([s, l]) => `<option value="${s}" ${t.status === s ? 'selected' : ''}>${l}</option>`).join('')}</select><button class="btn primary">Save status</button></form>`;
  if (state.tab === 'comments') { const d = await api(`/tasks/${t.id}/comments`); body = `<div class="timeline">${d.comments.map(c => `<div class="timeline-item"><div class="cluster">${avatar(c.user)}<b>${esc(c.user.name)}</b><span class="tiny muted">${new Date(c.created_at).toLocaleString()}</span></div><p>${esc(c.body)}</p></div>`).join('') || '<div class="empty">No comments yet.</div>'}</div><form class="form" id="commentForm" style="margin-top:14px"><textarea class="input" name="body" placeholder="Add a comment for the team" required></textarea><button class="btn primary">Post comment</button></form>`; }
  if (state.tab === 'activity') { const d = await api(`/tasks/${t.id}/activity`); const te = await api(`/tasks/${t.id}/time`); body = `<h2>Activity timeline</h2><div class="timeline">${d.activity.map(a => `<div class="timeline-item"><b>${esc(a.actor_name || 'System')}</b><div>${esc(a.detail)}</div><div class="tiny muted">${esc(a.action)} · ${new Date(a.created_at).toLocaleString()}</div></div>`).join('') || '<div class="empty">No activity.</div>'}</div><h2 style="margin-top:18px">Time log</h2><div class="timeline">${te.entries.map(e => `<div class="timeline-item row"><div><b>${esc(e.user.name)}</b><div class="tiny muted">${esc(e.note || 'No note')} · ${new Date(e.created_at).toLocaleString()}</div></div><span class="badge brand">${e.hours}h</span></div>`).join('') || '<div class="empty">No time logged.</div>'}</div><form class="form" id="timeForm" style="margin-top:14px"><div class="grid" style="grid-template-columns:140px 1fr"><input class="input" name="minutes" type="number" min="1" max="1440" value="30"><input class="input" name="note" placeholder="What did you work on?"></div><button class="btn primary">Log time</button></form>`; }
  $('#drawer')?.remove();
  const el = document.createElement('div'); el.className = 'drawer'; el.id = 'drawer';
  el.innerHTML = `<div class="drawer-panel"><div class="row"><div><h1>${esc(t.title)}</h1><div class="cluster" style="margin-top:10px">${priorityBadge(t.priority)}${statusBadge(t.status)}${overdue(t) ? '<span class="badge red">Overdue</span>' : ''}</div></div><button class="btn secondary" onclick="closeDrawer()">Close</button></div><div class="tabs">${['details', 'comments', 'activity'].map(x => `<button class="${state.tab === x ? 'active' : ''}" onclick="switchTab('${x}')">${x[0].toUpperCase() + x.slice(1)}</button>`).join('')}</div>${body}</div>`;
  document.body.append(el); wireDrawerForms();
}
function wireDrawerForms() { const t = state.drawer; $('#quickEdit')?.addEventListener('submit', async e => { e.preventDefault(); const payload = Object.fromEntries(new FormData(e.target)); try { const d = await api(`/tasks/${t.id}`, { method: 'PATCH', body: JSON.stringify(payload) }); state.drawer = d.task; await loadProject(state.project.id); await renderDrawer(); } catch (err) { toast(err.message); } }); $('#commentForm')?.addEventListener('submit', async e => { e.preventDefault(); const payload = Object.fromEntries(new FormData(e.target)); try { await api(`/tasks/${t.id}/comments`, { method: 'POST', body: JSON.stringify(payload) }); e.target.reset(); await renderDrawer(); } catch (err) { toast(err.message); } }); $('#timeForm')?.addEventListener('submit', async e => { e.preventDefault(); const payload = Object.fromEntries(new FormData(e.target)); payload.minutes = Number(payload.minutes); try { await api(`/tasks/${t.id}/time`, { method: 'POST', body: JSON.stringify(payload) }); await loadProject(state.project.id); state.drawer = state.tasks.find(x => x.id === t.id) || state.drawer; await renderDrawer(); } catch (err) { toast(err.message); } }); }
function closeDrawer() { $('#drawer')?.remove(); state.drawer = null; } function switchTab(tab) { state.tab = tab; renderDrawer(); }

function modal(html) { $('#modal')?.remove(); const el = document.createElement('div'); el.className = 'modal'; el.id = 'modal'; el.innerHTML = `<div class="card pad"><div class="row" style="align-items:start"><div style="width:100%">${html}</div><button class="btn secondary" onclick="closeModal()">×</button></div></div>`; document.body.append(el); }
function closeModal() { $('#modal')?.remove(); }
function projectModal() { modal(`<h2>New company project</h2><form class="form" id="projectForm"><input class="input" name="name" placeholder="Project name" required><input class="input" name="clientName" placeholder="Client / department" value="Internal"><textarea class="input" name="description" placeholder="Business outcome"></textarea><select class="input" name="status"><option>ACTIVE</option><option>AT_RISK</option><option>PAUSED</option><option>COMPLETED</option></select><div class="grid" style="grid-template-columns:1fr 1fr"><input class="input" name="budgetHours" type="number" value="180"><input class="input" name="dueDate" type="date"></div><button class="btn primary">Create project</button></form>`); $('#projectForm').onsubmit = async e => { e.preventDefault(); const p = Object.fromEntries(new FormData(e.target)); p.budgetHours = Number(p.budgetHours || 180); if (!p.dueDate) p.dueDate = null; try { const d = await api('/projects', { method: 'POST', body: JSON.stringify(p) }); closeModal(); await go('project', d.project.id); } catch (err) { toast(err.message); } }; }
function taskModal() { const memberOptions = state.members.map(m => `<option value="${m.userId}">${esc(m.user.name)} — ${esc(m.user.title || '')}</option>`).join(''); modal(`<h2>New task</h2><form class="form" id="taskForm"><input class="input" name="title" placeholder="Task title" required><textarea class="input" name="description" placeholder="Detailed acceptance criteria"></textarea><div class="grid" style="grid-template-columns:1fr 1fr"><select class="input" name="priority"><option>LOW</option><option selected>MEDIUM</option><option>HIGH</option><option>URGENT</option></select><select class="input" name="impact"><option>LOW</option><option selected>MEDIUM</option><option>HIGH</option></select><input class="input" type="date" name="dueDate"><input class="input" type="number" name="estimatedHours" value="4" min="0" step="0.5"></div><select class="input" name="assigneeId"><option value="">Unassigned</option>${memberOptions}</select><input class="input" name="tags" placeholder="tags: design, api, urgent"><button class="btn primary">Create task</button></form>`); $('#taskForm').onsubmit = async e => { e.preventDefault(); const p = Object.fromEntries(new FormData(e.target)); p.estimatedHours = Number(p.estimatedHours || 0); p.tags = (p.tags || '').split(',').map(x => x.trim()).filter(Boolean); if (!p.assigneeId) p.assigneeId = null; if (!p.dueDate) p.dueDate = null; try { await api(`/projects/${state.project.id}/tasks`, { method: 'POST', body: JSON.stringify(p) }); closeModal(); await loadProject(state.project.id); } catch (err) { toast(err.message); } }; }
function memberModal() { modal(`<h2>Add member to this project</h2><p class="tiny muted">Search an existing company member and add them to the selected project.</p><form class="form" id="memberForm"><input class="input" id="memberSearch" placeholder="Search company user by name or email"><select class="input" name="role"><option>MEMBER</option><option>ADMIN</option></select><div id="memberResults" class="timeline"></div></form>`); $('#memberSearch').oninput = debounce(async e => { const q = e.target.value; if (!q) return $('#memberResults').innerHTML = ''; try { const d = await api(`/users?q=${encodeURIComponent(q)}`); $('#memberResults').innerHTML = d.users.map(u => `<button type="button" class="timeline-item row" onclick="addMember('${u.id}')"><div class="cluster">${avatar(u)}<div><b>${esc(u.name)}</b><div class="tiny muted">${esc(u.title || u.email)}</div></div></div><span class="badge">Add</span></button>`).join('') || '<div class="empty">No users found.</div>'; } catch {} }, 220); }
async function addMember(userId) { try { const role = $('#memberForm [name=role]').value; await api(`/projects/${state.project.id}/members`, { method: 'POST', body: JSON.stringify({ userId, role }) }); closeModal(); await loadProject(state.project.id); toast('Member added to project'); } catch (e) { toast(e.message); } }
function companyMemberModal() { modal(`<h2>Add company member</h2><p class="tiny muted">This creates a real login account. Save the email/password you choose.</p><form class="form" id="companyMemberForm"><input class="input" name="name" placeholder="Full name" required><input class="input" name="email" type="email" placeholder="name@aureliaworks.in" required><input class="input" name="title" placeholder="Role title, e.g. Project Lead"><input class="input" name="department" placeholder="Department"><select class="input" name="role"><option>MEMBER</option><option>MANAGER</option><option>ADMIN</option></select><input class="input" name="password" type="password" placeholder="Temporary password" value="password123" minlength="8" required><button class="btn primary">Create member login</button></form>`); $('#companyMemberForm').onsubmit = async e => { e.preventDefault(); const p = Object.fromEntries(new FormData(e.target)); try { await api('/users', { method: 'POST', body: JSON.stringify(p) }); closeModal(); state.dashboard = null; await go(state.page === 'project' ? 'team' : state.page); toast('Company member created'); } catch (err) { toast(err.message); } }; }
function openSearch() { $('#search')?.remove(); const el = document.createElement('div'); el.className = 'search'; el.id = 'search'; el.innerHTML = `<div class="search-box"><input class="input" id="searchInput" placeholder="Search projects, tasks, people…" autofocus><div id="searchResults" class="timeline" style="margin-top:12px"></div><div class="tiny muted" style="margin-top:10px">Press Esc to close</div></div>`; document.body.append(el); $('#searchInput').focus(); $('#searchInput').oninput = debounce(async e => { const q = e.target.value.trim(); if (!q) return $('#searchResults').innerHTML = ''; try { const d = await api(`/search?q=${encodeURIComponent(q)}`); $('#searchResults').innerHTML = `${d.projects.map(p => `<button class="timeline-item row" onclick="closeSearch();go('project','${p.id}')"><div><b>${esc(p.name)}</b><div class="tiny muted">Project · ${esc(p.client_name || 'Internal')}</div></div>${statusBadge(p.status)}</button>`).join('')}${d.tasks.map(t => `<button class="timeline-item row" onclick="closeSearch();go('project','${t.project_id}')"><div><b>${esc(t.title)}</b><div class="tiny muted">Task · ${esc(t.project_name)}</div></div>${statusBadge(t.status)}</button>`).join('')}${d.people.map(u => `<div class="timeline-item row"><div class="cluster">${avatar(u)}<div><b>${esc(u.name)}</b><div class="tiny muted">${esc(u.title || u.email)}</div></div></div></div>`).join('')}` || '<div class="empty">No matches.</div>'; } catch (err) { toast(err.message); } }, 220); }
function closeSearch() { $('#search')?.remove(); }

window.go = go; window.personDrawer = personDrawer; window.closePersonDrawer = closePersonDrawer; window.toggleBlock = toggleBlock; window.messageModal = messageModal; window.projectModal = projectModal; window.taskModal = taskModal; window.memberModal = memberModal; window.companyMemberModal = companyMemberModal; window.openTask = openTask; window.openSearch = openSearch; window.closeSearch = closeSearch; window.closeModal = closeModal; window.closeDrawer = closeDrawer; window.switchTab = switchTab; window.addMember = addMember;
boot();
