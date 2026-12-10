// app.js - the web page's behaviour. It only talks to server.py's /api endpoints.
//
// Four parts: 1. small helpers   2. the chat   3. the calendar panel   4. wiring it up

"use strict";

const WRITE_TOOLS = ["create_meeting", "update_meeting", "cancel_meeting"];
const $ = (id) => document.getElementById(id);

const state = {
  info: null,        // /api/info: today, user, model, users
  chatId: null,
  messages: [],
  totalTokens: 0,
  busy: false,
  chats: [],
  meetings: [],
};

// =====================================================================
// 1. Small helpers
// =====================================================================

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let body = null;
  try { body = await response.json(); } catch { /* no body */ }
  if (!response.ok) {
    const detail = body && body.detail;
    const text = Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : detail;
    throw new Error(text || `The server said ${response.status}.`);
  }
  return body;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function el(tag, className, html) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (html !== undefined) node.innerHTML = html;
  return node;
}

let toastTimer;
function toast(text) {
  const box = $("toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, 2600);
}

// Times arrive as text like "2026-12-08 15:00"; read them as local times.
function parseTime(text) {
  const [d, t = "00:00"] = text.split(" ");
  const [y, m, day] = d.split("-").map(Number);
  const [h, min, s = 0] = t.split(":").map(Number);
  return new Date(y, m - 1, day, h, min, s);
}
const WEEKDAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n) => String(n).padStart(2, "0");
const hhmm = (date) => `${pad(date.getHours())}:${pad(date.getMinutes())}`;
const dayName = (date) => `${WEEKDAY[date.getDay()]} ${pad(date.getDate())} ${MONTH[date.getMonth()]}`;
const sameDay = (a, b) => a.toDateString() === b.toDateString();

function duration(minutes) {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

function initials(name) {
  return name.split(/[\s.@]+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
}

function avatar(person, small = false) {
  let hash = 0;
  for (const ch of person.email) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  const span = el("span", small ? "avatar sm" : "avatar", escapeHtml(initials(person.full_name)));
  span.style.background = `hsl(${hash % 360} 52% 48%)`;
  span.title = person.full_name;
  return span;
}

// A small, safe Markdown renderer: everything is escaped first, then a few patterns are
// turned into tags. Enough for what the model writes: paragraphs, lists, tables, bold, code.
function inlineMarkdown(text) {
  const codes = [];
  text = text.replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
  text = text
    .replace(/&lt;br\s*\/?&gt;/gi, "<br>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/__([^_]+)__/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  return text.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

function splitRow(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function markdown(source) {
  const lines = escapeHtml(source.replace(/\r/g, "")).split("\n");
  const out = [];
  let paragraph = [];
  const flush = () => {
    if (paragraph.length) out.push(`<p>${paragraph.map(inlineMarkdown).join("<br>")}</p>`);
    paragraph = [];
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    if (/^\s*```/.test(line)) {               // a fenced code block
      flush();
      const code = [];
      while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i]);
      out.push(`<pre><code>${code.join("\n")}</code></pre>`);
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || "")) {  // a table
      flush();
      const head = splitRow(line);
      i++;
      const rows = [];
      while (i + 1 < lines.length && /^\s*\|.*\|\s*$/.test(lines[i + 1])) rows.push(splitRow(lines[++i]));
      out.push(
        `<div class="table-wrap"><table><thead><tr>${head.map((c) => `<th>${inlineMarkdown(c)}</th>`).join("")}</tr></thead>` +
        `<tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inlineMarkdown(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
      );
      continue;
    }
    const bullet = /^\s*(?:[-*•])\s+(.*)$/;
    const number = /^\s*\d+[.)]\s+(.*)$/;
    if (bullet.test(line) || number.test(line)) {  // a list
      flush();
      const ordered = number.test(line);
      const pattern = ordered ? number : bullet;
      const items = [];
      while (i < lines.length && pattern.test(lines[i])) items.push(lines[i++].match(pattern)[1]);
      i--;
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items.map((it) => `<li>${inlineMarkdown(it)}</li>`).join("")}</${tag}>`);
      continue;
    }
    const heading = line.match(/^\s*#{1,6}\s+(.*)$/);
    if (heading) { flush(); out.push(`<h4>${inlineMarkdown(heading[1])}</h4>`); continue; }
    if (!line.trim()) { flush(); continue; }
    paragraph.push(line);
  }
  flush();
  return out.join("");
}

// =====================================================================
// 2. The chat
// =====================================================================

const BOT_MARK = `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3 10h18M8 3v4M16 3v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`;

function isFailed(call) {
  return /^ERROR/.test(call.result || "");
}

function prettyArguments(call) {
  let args;
  try { args = JSON.parse(call.arguments || "{}"); } catch { return call.arguments; }
  if (call.tool === "run_sql_query" && args.sql) return args.sql.trim();
  return JSON.stringify(args, null, 2);
}

function traceView(message) {
  const calls = message.tool_calls || [];
  const tokens = (message.input_tokens || 0) + (message.output_tokens || 0);
  const details = el("details", "trace");
  const summary = el("summary");

  summary.append(el("span", "chev", "›"));
  if (!calls.length) {
    summary.append(el("span", "", "No tools used"));
  } else {
    const writes = calls.filter((c) => WRITE_TOOLS.includes(c.tool));
    const reads = calls.length - writes.length;
    if (reads) summary.append(el("span", "chip", `${reads} ${reads === 1 ? "lookup" : "lookups"}`));
    for (const w of writes) {
      const label = { create_meeting: "booked", update_meeting: "updated", cancel_meeting: "cancelled" }[w.tool];
      summary.append(el("span", isFailed(w) ? "chip error" : "chip write", isFailed(w) ? `${w.tool} failed` : `✓ ${label}`));
    }
  }
  summary.append(el("span", "", `· ${tokens.toLocaleString()} tokens`));
  details.append(summary);

  if (calls.length) {
    const steps = el("div", "trace-steps");
    calls.forEach((call, n) => {
      const step = el("div", "step");
      step.append(el("div", "step-head", `<span class="n">${n + 1}.</span> ${escapeHtml(call.tool)}`));
      const input = el("pre", "", `<span class="lbl">${call.tool === "run_sql_query" ? "SQL" : "Arguments"}</span>`);
      input.append(document.createTextNode(prettyArguments(call)));
      const output = el("pre", "", `<span class="lbl">Result</span>`);
      output.append(document.createTextNode(call.result || ""));
      step.append(input, output);
      steps.append(step);
    });
    details.append(steps);
  }
  return details;
}

function messageView(message) {
  const time = message.time ? message.time.slice(11, 16) : "";
  if (message.role === "user") {
    const row = el("div", "msg msg-user");
    const body = el("div", "msg-body");
    const bubble = el("div", "bubble");
    bubble.textContent = message.content;
    body.append(bubble);
    if (time) body.append(el("div", "msg-time", time));
    row.append(body);
    return row;
  }
  const row = el("div", "msg msg-bot");
  row.append(el("div", "bot-mark", BOT_MARK));
  const body = el("div", "msg-body");
  body.append(el("div", "bubble", markdown(message.content)));
  const meta = el("div", "msg-time", time);
  body.append(meta, traceView(message));
  row.append(body);
  return row;
}

function renderMessages() {
  const box = $("messages");
  box.querySelectorAll(".msg").forEach((n) => n.remove());
  $("welcome").hidden = state.messages.length > 0;
  for (const message of state.messages) box.append(messageView(message));
  $("token-total").textContent = state.totalTokens.toLocaleString();
  scrollDown();
}

function scrollDown() {
  const box = $("messages");
  requestAnimationFrame(() => { box.scrollTop = box.scrollHeight; });
}

function showTyping() {
  const row = el("div", "msg msg-bot");
  row.id = "typing";
  row.append(el("div", "bot-mark", BOT_MARK));
  const body = el("div", "msg-body");
  const bubble = el("div", "bubble");
  bubble.innerHTML = `<span class="typing"><span class="dots"><i></i><i></i><i></i></span><span class="typing-text">Thinking…</span></span>`;
  body.append(bubble);
  row.append(body);
  $("messages").append(row);
  scrollDown();

  const text = bubble.querySelector(".typing-text");
  const timers = [
    setTimeout(() => { text.textContent = "Checking the calendar…"; }, 2500),
    setTimeout(() => { text.textContent = "Still working on it…"; }, 9000),
  ];
  return () => { timers.forEach(clearTimeout); row.remove(); };
}

function showError(errorText, retryWith) {
  const row = el("div", "msg msg-bot msg-error");
  row.append(el("div", "bot-mark", BOT_MARK));
  const body = el("div", "msg-body");
  const bubble = el("div", "bubble");
  bubble.textContent = errorText;
  const retry = el("button", "retry", "Try again");
  retry.type = "button";
  retry.onclick = () => { row.remove(); send(retryWith, { alreadyShown: true }); };
  bubble.append(el("br"), retry);
  body.append(bubble);
  row.append(body);
  $("messages").append(row);
  scrollDown();
}

function setBusy(busy) {
  state.busy = busy;
  $("input").disabled = busy;
  updateComposer();
  document.querySelectorAll(".suggestion, .person, .mini").forEach((b) => { b.disabled = busy; });
}

async function send(text, { alreadyShown = false } = {}) {
  text = text.trim();
  if (!text || state.busy) return;
  closeDrawers();

  if (!alreadyShown) {
    state.messages.push({ role: "user", content: text, time: nowStamp() });
    renderMessages();
  }
  $("input").value = "";
  updateComposer();
  setBusy(true);
  const hideTyping = showTyping();

  try {
    const reply = await api(`/api/chats/${state.chatId}/messages`, {
      method: "POST",
      body: JSON.stringify({ message: text }),
    });
    hideTyping();
    state.messages.push(reply.message);
    state.totalTokens = reply.total_tokens;
    renderMessages();
    afterAnswer(reply.message);
  } catch (error) {
    hideTyping();
    showError(error.message, text);
  } finally {
    setBusy(false);
    $("input").focus();
    loadChats();
  }
}

function nowStamp() {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hhmm(d)}:${pad(d.getSeconds())}`;
}

// After an answer: refresh the calendar and point at what changed.
function afterAnswer(message) {
  const writes = (message.tool_calls || []).filter((c) => WRITE_TOOLS.includes(c.tool) && !isFailed(c));
  const changed = writes
    .filter((c) => c.tool !== "cancel_meeting")
    .map((c) => Number(((c.result || "").match(/#(\d+)/) || [])[1]))
    .filter(Boolean);
  loadMeetings(changed);
  if (writes.length) {
    const last = writes[writes.length - 1].tool;
    toast({ create_meeting: "Meeting booked", update_meeting: "Meeting updated", cancel_meeting: "Meeting cancelled" }[last]);
  }
}

async function newChat() {
  if (state.busy) return;
  const chat = await api("/api/chats", { method: "POST" });
  openLoaded(chat);
  $("input").focus();
}

async function openChat(chatId) {
  if (state.busy) return;
  try {
    openLoaded(await api(`/api/chats/${chatId}`));
  } catch (error) {
    toast(error.message);
    await newChat();
  }
  closeDrawers();
}

function openLoaded(chat) {
  state.chatId = chat.chat_id;
  state.messages = chat.messages || [];
  state.totalTokens = chat.total_tokens || 0;
  localStorage.setItem("calendar-agent-chat", state.chatId);
  renderMessages();
  renderChatList();
}

async function deleteChat(chatId) {
  if (!confirm("Delete this chat's history? Meetings it booked stay in the calendar.")) return;
  try {
    await api(`/api/chats/${chatId}`, { method: "DELETE" });
  } catch (error) { toast(error.message); return; }
  toast("Chat deleted");
  if (chatId === state.chatId) await newChat();
  loadChats();
}

async function loadChats() {
  try { state.chats = await api("/api/chats"); } catch { return; }
  renderChatList();
}

function renderChatList() {
  const list = $("chat-list");
  list.innerHTML = "";
  if (!state.chats.length) {
    list.append(el("div", "chat-empty", "No saved chats yet."));
    return;
  }
  for (const chat of state.chats) {
    const item = el("div", "chat-item" + (chat.chat_id === state.chatId ? " active" : ""));
    const open = el("button", "chat-item-open");
    open.type = "button";
    const started = parseTime(chat.chat_id.replace(/^(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2}).*$/, "$1 $2:$3:$4"));
    open.innerHTML =
      `<span class="chat-item-title">${escapeHtml(chat.title)}</span>` +
      `<span class="chat-item-meta">${MONTH[started.getMonth()]} ${started.getDate()}, ${hhmm(started)} · ${chat.messages} msgs</span>`;
    open.onclick = () => openChat(chat.chat_id);
    const del = el("button", "chat-item-del",
      `<svg viewBox="0 0 24 24" width="15" height="15"><path d="M5 7h14M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`);
    del.type = "button";
    del.title = "Delete chat";
    del.setAttribute("aria-label", "Delete chat");
    del.onclick = () => deleteChat(chat.chat_id);
    item.append(open, del);
    list.append(item);
  }
}

// =====================================================================
// 3. The calendar panel
// =====================================================================

async function loadMeetings(highlight = []) {
  const button = $("refresh");
  button.classList.add("spinning");
  try {
    state.meetings = await api("/api/meetings");
    renderMeetings(highlight);
  } catch (error) {
    $("meeting-list").innerHTML = "";
    $("meeting-list").append(el("div", "empty-cal", escapeHtml(error.message)));
  } finally {
    setTimeout(() => button.classList.remove("spinning"), 300);
  }
}

function renderMeetings(highlight = []) {
  const list = $("meeting-list");
  list.innerHTML = "";
  const count = state.meetings.length;
  $("meeting-count").textContent = count ? `${count} meeting${count === 1 ? "" : "s"} booked` : "Nothing booked";
  const badge = $("meeting-badge");
  badge.textContent = count;
  badge.hidden = !count;

  if (!count) {
    list.append(el("div", "empty-cal", `<span class="big">🗓️</span>Your calendar is clear.<br>Try “Book a 30-min call with Sam tomorrow at 3pm”.`));
    return;
  }

  const now = state.info ? parseTime(state.info.now) : new Date();
  const tomorrow = new Date(now); tomorrow.setDate(now.getDate() + 1);
  let currentDay = null, group = null;

  for (const m of state.meetings) {
    const start = parseTime(m.start_at), end = parseTime(m.end_at);
    if (!currentDay || !sameDay(currentDay, start)) {
      currentDay = start;
      group = el("div", "day");
      const label = sameDay(start, now) ? "Today" : sameDay(start, tomorrow) ? "Tomorrow" : WEEKDAY[start.getDay()];
      group.append(el("div", "day-label", `${label} <span class="date">${pad(start.getDate())} ${MONTH[start.getMonth()]}</span>`));
      list.append(group);
    }

    const live = start <= now && now < end;
    const card = el("div", "meeting" + (live ? " live" : "") + (highlight.includes(m.id) ? " flash" : ""));
    card.dataset.id = m.id;
    const minutes = Math.round((end - start) / 60000);
    card.append(el("div", "meeting-time",
      `${hhmm(start)} – ${hhmm(end)} <span class="dur">· ${duration(minutes)}</span>${live ? ' <span class="pill-now">Now</span>' : ""}`));
    const title = el("div", "meeting-title");
    title.textContent = m.title;
    card.append(title);

    const everyone = [{ email: m.organizer_email, full_name: m.organizer_name }, ...m.participants];
    const people = el("div", "meeting-people");
    const stack = el("div", "stack");
    everyone.slice(0, 4).forEach((p) => stack.append(avatar(p, true)));
    const names = el("div", "meeting-names");
    names.textContent = everyone.map((p) => (p.email === state.info?.user_email ? "You" : p.full_name.split(" ")[0])).join(", ");
    people.append(stack, names);
    card.append(people);

    // Only meetings you organize can be moved or cancelled (rule 4 in agent.py).
    if (m.organizer_email === state.info?.user_email) {
      const when = `${dayName(start)} at ${hhmm(start)}`;
      const actions = el("div", "meeting-actions");
      const move = el("button", "mini", "Move");
      move.type = "button";
      move.onclick = () => prefill(`Move my meeting "${m.title}" on ${when} to `);
      const cancel = el("button", "mini danger", "Cancel");
      cancel.type = "button";
      cancel.onclick = () => prefill(`Cancel my meeting "${m.title}" on ${when}`);
      actions.append(move, cancel);
      card.append(actions);
    }
    group.append(card);
  }

  const first = list.querySelector(".flash");
  if (first) first.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// =====================================================================
// 4. Wiring it up
// =====================================================================

function prefill(text) {
  const input = $("input");
  input.value = text;
  closeDrawers();
  updateComposer();
  input.focus();
  input.setSelectionRange(text.length, text.length);
}

function insertAtCursor(text) {
  const input = $("input");
  const { selectionStart: s, selectionEnd: e, value } = input;
  const before = value.slice(0, s), after = value.slice(e);
  const spaceBefore = before && !/\s$/.test(before) ? " " : "";
  const spaceAfter = !after || !/^\s/.test(after) ? " " : "";
  input.value = before + spaceBefore + text + spaceAfter + after;
  const pos = (before + spaceBefore + text + spaceAfter).length;
  input.focus();
  input.setSelectionRange(pos, pos);
  updateComposer();
}

function updateComposer() {
  const input = $("input");
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 180) + "px";
  const length = input.value.length;
  const counter = $("char-count");
  counter.textContent = `${length} / 500`;
  counter.classList.toggle("over", length > 450);
  $("send").disabled = state.busy || !input.value.trim();
}

function renderInfo() {
  const info = state.info;
  const now = parseTime(info.now);
  $("today").textContent = `${["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][now.getDay()]}, ${now.getDate()} ${MONTH[now.getMonth()]} ${now.getFullYear()}`;
  const me = info.users.find((u) => u.email === info.user_email);
  $("whoami").textContent = `Signed in as ${me ? me.full_name : info.user_email} · ${info.user_email}`;
  $("model-line").textContent = `Model: ${info.model} on Groq`;
  $("key-banner").hidden = info.api_key_set;

  const people = $("people");
  people.innerHTML = "";
  for (const user of info.users) {
    const chip = el("button", "person");
    chip.type = "button";
    chip.append(avatar(user));
    const isMe = user.email === info.user_email;
    chip.append(el("span", "", escapeHtml(user.full_name) + (isMe ? ' <span class="you">(you)</span>' : "")));
    chip.title = user.email;
    chip.onclick = () => insertAtCursor(user.full_name.split(" ")[0]);
    people.append(chip);
  }
}

function openDrawer(id) {
  $(id).classList.add("open");
  $("scrim").hidden = false;
}
function closeDrawers() {
  document.querySelectorAll(".sidebar.open, .calendar.open").forEach((n) => n.classList.remove("open"));
  $("scrim").hidden = true;
}

function wire() {
  const input = $("input");
  if (matchMedia("(max-width: 780px)").matches) input.placeholder = "Book, move or cancel a meeting…";
  $("composer").addEventListener("submit", (event) => { event.preventDefault(); send(input.value); });
  input.addEventListener("input", updateComposer);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send(input.value);
    }
  });
  $("new-chat").addEventListener("click", () => { newChat(); closeDrawers(); });
  $("refresh").addEventListener("click", () => loadMeetings());
  document.querySelectorAll(".suggestion").forEach((b) => b.addEventListener("click", () => send(b.dataset.prompt)));
  document.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => openDrawer(b.dataset.open)));
  $("scrim").addEventListener("click", closeDrawers);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeDrawers(); });
  // Someone may book from another tab or from the Streamlit app: refresh when we come back.
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !state.busy) loadMeetings(); });
}

async function start() {
  wire();
  $("meeting-list").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
  try {
    state.info = await api("/api/info");
    renderInfo();
  } catch (error) {
    $("today").textContent = "Cannot reach the server";
    $("whoami").textContent = error.message;
    return;
  }
  await Promise.all([loadMeetings(), loadChats()]);

  const last = localStorage.getItem("calendar-agent-chat");
  if (last && state.chats.some((c) => c.chat_id === last)) await openChat(last);
  else await newChat();
}

start();
