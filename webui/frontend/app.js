// Investigation Agent UI controller.
// Streams /run and /approve over SSE; updates messages, phase badge,
// metadata card, TODO list, and query log on the right panel.

const API = '/api';
let sessionId = null;
let awaitingApproval = false;
let currentPhase = 'ready';
let lastToolCallKey = '';
let pendingToolCount = 1;  // frontend echoes this back on /approve so HITL middleware sees the right number of decisions

window.onload = () => {
    loadHistory();
    addMessage('system', 'Enter a query to start an investigation.');
    document.getElementById('mainInput').addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleMainAction();
        }
    });
};

// -------------------------------------------------------------------- helpers

function $(id) { return document.getElementById(id); }

function setPhase(phase) {
    currentPhase = phase;
    const el = $('phase');
    el.textContent = phase || 'Ready';
    el.className = 'phase';
    if (phase === 'ingestion' || phase === 'root_cause' || phase === 'executor') {
        el.classList.add(phase);
    }
}

function addMessage(role, text, agent) {
    const wrapper = document.createElement('div');
    wrapper.className = `msg ${role}`;
    const meta = document.createElement('div');
    meta.className = 'msg-meta';
    meta.textContent = agent ? `${role} · ${agent}` : role;
    const body = document.createElement('div');
    body.className = 'msg-body';
    body.textContent = text;
    wrapper.append(meta, body);
    $('messages').append(wrapper);
    $('messages').scrollTop = $('messages').scrollHeight;
    return wrapper;
}

function addApprovalCard(title, payload, hint) {
    const card = document.createElement('div');
    card.className = 'approval';
    card.innerHTML = `
        <h4>${title}</h4>
        <pre>${escapeHtml(typeof payload === 'string' ? payload : JSON.stringify(payload, null, 2))}</pre>
        <div class="hint">${hint || 'Type rejection feedback below or click Approve.'}</div>
        <div class="approval-actions">
            <input id="approvalFeedback" placeholder="(empty = approve)" />
            <button class="btn btn-good" onclick="sendApproval('')">Approve</button>
            <button class="btn btn-bad" onclick="rejectFromCard()">Reject</button>
        </div>`;
    $('messages').append(card);
    $('messages').scrollTop = $('messages').scrollHeight;
}

function rejectFromCard() {
    const fb = $('approvalFeedback')?.value || 'reject';
    sendApproval(fb);
}

function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

function setMetadata(meta) {
    if (!meta) return;
    const card = $('metaCard');
    card.innerHTML = '';
    Object.entries(meta).forEach(([k, v]) => {
        const row = document.createElement('div');
        row.innerHTML = `<span class="meta-key">${k}:</span> ${escapeHtml(typeof v === 'string' ? v : JSON.stringify(v))}`;
        card.append(row);
    });
}

function setTodos(todos) {
    const list = $('todoList');
    if (!todos || !todos.length) {
        list.innerHTML = '<span style="color:var(--muted);font-size:12px;">No plan yet</span>';
        return;
    }
    list.innerHTML = '';
    todos.forEach((t) => {
        const status = t.status || 'pending';
        const text = t.task || t.content || t.description || JSON.stringify(t);
        const div = document.createElement('div');
        div.className = `todo ${status}`;
        div.innerHTML = `<span>${status === 'completed' ? '✓' : status === 'in_progress' ? '▶' : '○'}</span><span>${escapeHtml(text)}</span>`;
        list.append(div);
    });
}

function appendQueryCard(tool, args) {
    const list = $('queriesList');
    const placeholder = list.querySelector('span');
    if (placeholder) list.innerHTML = '';
    const card = document.createElement('div');
    card.className = 'query-card';
    card.textContent = `${tool}(${JSON.stringify(args)})`;
    list.append(card);
}

// ---------------------------------------------------------------------- core

async function handleMainAction() {
    if (awaitingApproval) return;
    const value = $('mainInput').value.trim();
    if (!value) return;
    addMessage('user', value);
    $('mainInput').value = '';
    await startSession(value);
}

async function startSession(query) {
    setPhase('starting');
    const res = await fetch(`${API}/session/start`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({query}),
    });
    const data = await res.json();
    sessionId = data.session_id;
    saveSession({query, created: new Date().toISOString()});
    streamRun();
}

async function streamRun() {
    awaitingApproval = false;
    const res = await fetch(`${API}/session/${sessionId}/run/stream`, {method: 'POST'});
    await consumeStream(res);
}

async function sendApproval(feedback) {
    if (!sessionId) return;
    awaitingApproval = false;
    const res = await fetch(`${API}/session/${sessionId}/approve/stream`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: feedback, tool_count: pendingToolCount}),
    });
    pendingToolCount = 1;  // reset after consume
    await consumeStream(res);
}

async function consumeStream(response) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, {stream: true});
        let idx;
        while ((idx = buffer.indexOf('\n\n')) !== -1) {
            const chunk = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 2);
            chunk.split('\n').forEach((line) => {
                if (line.startsWith('data: ')) {
                    try {
                        const event = JSON.parse(line.slice(6));
                        handleEvent(event);
                    } catch (e) {
                        console.warn('Bad SSE chunk', line);
                    }
                }
            });
        }
    }
}

function handleEvent(ev) {
    switch (ev.type) {
        case 'status':
            addMessage('system', ev.message);
            break;
        case 'phase':
            setPhase(ev.phase);
            // After ingestion the planner stalls on a real LLM call; show a
            // placeholder so the UI doesn't look stuck.
            if (ev.phase === 'root_cause' || ev.phase === 'executor') {
                addMessage('system', `[${ev.phase}] thinking...`);
            }
            break;
        case 'ingestion_complete':
            setMetadata(ev.incident_metadata);
            break;
        case 'todos':
            setTodos(ev.todos);
            break;
        case 'todo_approval':
            awaitingApproval = true;
            addApprovalCard('Approve plan?', ev.todos, 'Approve to start running, or type feedback to revise the plan.');
            break;
        case 'proposed_action':
            awaitingApproval = true;
            addApprovalCard('Approve next action?', ev, 'Approve to execute, or type feedback to redirect the planner.');
            break;
        case 'executor_result':
            awaitingApproval = true;
            addApprovalCard('Approve result?', ev.findings, 'Approve to keep findings, or feedback to re-run.');
            break;
        case 'pending_tool':
            awaitingApproval = true;
            pendingToolCount = ev.count || (ev.all_tools ? ev.all_tools.length : 1);
            addApprovalCard(`Approve tool call (${pendingToolCount})?`, ev.all_tools || ev, 'Approve or type rejection feedback. All N parallel tool calls share this decision.');
            break;
        case 'tool_call': {
            const key = `${ev.tool}|${JSON.stringify(ev.args || {})}`;
            if (key === lastToolCallKey) break;
            lastToolCallKey = key;
            appendQueryCard(ev.tool, ev.args || {});
            addMessage('tool', `${ev.tool}(${JSON.stringify(ev.args || {})})`);
            break;
        }
        case 'tool_result':
            addMessage('tool', `${ev.tool} → ${ev.output || ''}`);
            break;
        case 'ai_message':
            addMessage('agent', ev.content || '', ev.agent);
            break;
        case 'conclusion':
            addMessage('agent', `## Conclusion\n${ev.conclusion}`, 'final');
            break;
        case 'done':
            if (ev.status === 'complete') {
                setPhase('Ready');
                addMessage('system', 'Investigation complete.');
            }
            break;
        case 'error':
            addMessage('system', `ERROR: ${ev.message}`);
            break;
        default:
            console.debug('event', ev);
    }
}

// ------------------------------------------------------------- session store

function newSession() {
    sessionId = null;
    awaitingApproval = false;
    currentPhase = 'ready';
    lastToolCallKey = '';
    $('messages').innerHTML = '';
    $('todoList').innerHTML = '<span style="color:var(--muted);font-size:12px;">No plan yet</span>';
    $('queriesList').innerHTML = '<span style="color:var(--muted);font-size:12px;">No queries yet</span>';
    $('metaCard').innerHTML = '_(no run yet)_';
    setPhase('Ready');
    addMessage('system', 'New session ready. Enter a query.');
}

function loadHistory() {
    const saved = JSON.parse(localStorage.getItem('investigation_sessions') || '{}');
    renderHistory(saved);
}

function saveSession(data) {
    const saved = JSON.parse(localStorage.getItem('investigation_sessions') || '{}');
    saved[sessionId] = {...saved[sessionId], ...data, id: sessionId, updated: new Date().toISOString()};
    localStorage.setItem('investigation_sessions', JSON.stringify(saved));
    renderHistory(saved);
}

function renderHistory(sessions) {
    const list = Object.values(sessions).sort((a, b) => new Date(b.updated || b.created) - new Date(a.updated || a.created));
    const container = $('historyList');
    container.innerHTML = list.slice(0, 20).map((s) => `
        <div class="history-item ${s.id === sessionId ? 'active' : ''}">
            ${escapeHtml((s.query || s.id || '').toString().slice(0, 40))}
        </div>`).join('');
}
