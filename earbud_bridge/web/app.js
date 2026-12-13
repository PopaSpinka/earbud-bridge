"use strict";
// earbud-bridge web UI. Talks to the server over one WebSocket (/ws): events in, commands out.

const T = {
  ru: {
    settings: "Настройки", memo: "Диктофон", dictation: "Диктовка", assistant: "Ассистент",
    hint_memo: "Записать голос и прослушать. Без расшифровки.",
    hint_dictation: "Голос → текст → буфер обмена, файл или webhook.",
    hint_assistant: "Вопрос голосом → ответ ассистента в наушники.",
    sources: "Источник", src_screen: "Экран", src_screen_hint: "зажми кнопку",
    src_earbuds: "Наушники", src_earbuds_hint: "«Hey Anka» или зажать дужку",
    src_esp32_hint: "кнопка: Wi-Fi или BLE", src_keyboard: "Клавиша", src_keyboard_hint: "зажми пробел",
    pipeline: "Конвейер", step_mic: "Микрофон", step_stt: "Расшифровка", step_tts: "Ответ голосом",
    step_agent: "Ассистент", step_out: "Куда отправить", step_save: "Сохранить запись",
    feed: "Лента", local: "всё хранится и обрабатывается на этом компьютере", clear: "Очистить",
    ask_assistant: "Спросить текстом…", ask_dictation: "Текст для отправки…", ask_memo: "Переключись на ассистента, чтобы писать текстом",
    empty: "Здесь появятся записи, тексты и ответы. Зажми кнопку микрофона, скажи «Hey Anka» или нажми кнопку на ESP32.",
    st_idle: "Зажми и говори · или нажми: пауза закончит фразу", st_listening: "Слушаю", st_transcribing: "Расшифровываю…",
    st_thinking: "Ассистент думает…", st_speaking: "Отвечаю голосом… (нажми, чтобы перебить)", st_saving: "Сохраняю…",
    earbuds: "Наушники", earbuds_off: "наушники не подключены", earbuds_wait: "подключаю…", esp_off: "ESP32 выключена",
    esp_wait: "ESP32: ищу", stt_wait: "загрузка", voice: "Голос", agent: "Ассистент",
    banner_models: "Первый запуск: скачиваю модели распознавания речи и голоса (около 500 МБ). Это происходит один раз, дальше всё работает без интернета.",
    banner_offline: "Нет связи с сервером earbud-bridge — переподключаюсь…",
    recording: "Запись", copy: "Копировать", copied: "Скопировано", replay: "Повторить ответ", journal: "Журнал",
    nothing: "ничего не распознано", typed: "текстом", sinks_clipboard: "в буфере", sinks_file: "в файле", sinks_webhook: "webhook",
    via: "через", mode_toggle: "нажать-нажать", mode_hold: "удержание", system_mic: "микрофон компьютера",
  },
  en: {
    settings: "Settings", memo: "Memo", dictation: "Dictation", assistant: "Assistant",
    hint_memo: "Record your voice and play it back. No transcription.",
    hint_dictation: "Voice → text → clipboard, file or webhook.",
    hint_assistant: "Ask by voice → the assistant answers in your earbuds.",
    sources: "Trigger", src_screen: "Screen", src_screen_hint: "hold the button",
    src_earbuds: "Earbuds", src_earbuds_hint: "“Hey Anka” or hold the stem",
    src_esp32_hint: "button: Wi-Fi or BLE", src_keyboard: "Keyboard", src_keyboard_hint: "hold Space",
    pipeline: "Pipeline", step_mic: "Microphone", step_stt: "Transcription", step_tts: "Spoken reply",
    step_agent: "Assistant", step_out: "Deliver", step_save: "Save recording",
    feed: "Feed", local: "everything is stored and processed on this computer", clear: "Clear",
    ask_assistant: "Ask by typing…", ask_dictation: "Text to deliver…", ask_memo: "Switch to Assistant to type",
    empty: "Recordings, texts and replies appear here. Hold the mic button, say “Hey Anka” or press the ESP32 button.",
    st_idle: "Hold and talk · or click: a pause ends the phrase", st_listening: "Listening", st_transcribing: "Transcribing…",
    st_thinking: "Assistant is thinking…", st_speaking: "Speaking… (click to interrupt)", st_saving: "Saving…",
    earbuds: "Earbuds", earbuds_off: "earbuds not connected", earbuds_wait: "connecting…", esp_off: "ESP32 off",
    esp_wait: "ESP32: searching", stt_wait: "loading", voice: "Voice", agent: "Assistant",
    banner_models: "First launch: downloading the speech recognition and voice models (about 500 MB). This happens once; after that everything works offline.",
    banner_offline: "Lost connection to the earbud-bridge server — reconnecting…",
    recording: "Recording", copy: "Copy", copied: "Copied", replay: "Replay answer", journal: "Log",
    nothing: "nothing recognised", typed: "typed", sinks_clipboard: "clipboard", sinks_file: "file", sinks_webhook: "webhook",
    via: "via", mode_toggle: "tap on/off", mode_hold: "hold", system_mic: "computer mic",
  },
};

const FIELDS = [
  { group: { ru: "Ассистент", en: "Assistant" } },
  { key: "agent", type: "select", options: ["auto", "demo", "ollama", "openai", "webhook"],
    label: { ru: "Кто отвечает", en: "Who answers" },
    hint: { ru: "auto: Ollama, если запущена, иначе встроенный демо-ассистент", en: "auto: Ollama if running, otherwise the built-in demo" } },
  { key: "ollama_url", label: { ru: "Адрес Ollama", en: "Ollama URL" } },
  { key: "ollama_model", label: { ru: "Модель Ollama", en: "Ollama model" },
    hint: { ru: "скачается сама; qwen3:0.6b — самая маленькая с русским", en: "downloaded automatically; qwen3:0.6b is the smallest that speaks Russian" } },
  { key: "memory_turns", type: "number", step: 1, label: { ru: "Помнить реплик", en: "Remember exchanges" },
    hint: { ru: "0 — каждый вопрос с чистого листа (лучше для маленьких моделей)", en: "0 = every question stands alone (best for tiny models)" } },
  { key: "reply_max_tokens", type: "number", step: 10, label: { ru: "Предел длины ответа, токенов", en: "Reply length cap, tokens" } },
  { key: "openai_url", label: { ru: "OpenAI-совместимый адрес", en: "OpenAI-compatible URL" } },
  { key: "openai_model", label: { ru: "Модель", en: "Model" } },
  { key: "openai_key", type: "password", label: { ru: "Ключ API", en: "API key" } },
  { key: "webhook_agent_url", label: { ru: "Свой ассистент: webhook", en: "Your assistant: webhook" },
    hint: { ru: "POST {text, history} → {reply}", en: "POST {text, history} → {reply}" } },
  { key: "system_prompt", type: "textarea", label: { ru: "Инструкция ассистенту", en: "System prompt" } },
  { key: "speak_replies", type: "check", label: { ru: "Отвечать голосом", en: "Speak replies" } },
  { key: "follow_up_seconds", type: "number", step: 0.5, label: { ru: "Продолжение разговора, с (0 — выкл.)", en: "Follow-up window, s (0 = off)" },
    hint: { ru: "после ответа микрофон наушников слушает ещё немного", en: "after a reply the earbud mic keeps listening a bit" } },
  { group: { ru: "Распознавание и голос", en: "Speech" } },
  { key: "stt_model", type: "select", options: ["tiny", "base", "small", "medium", "large-v3-turbo"],
    label: { ru: "Модель Whisper", en: "Whisper model" }, hint: { ru: "small — баланс скорости и качества", en: "small balances speed and quality" } },
  { key: "language", type: "select", options: ["auto", "ru", "en", "de", "es", "fr", "it", "pt", "uk", "zh", "ja"], label: { ru: "Язык речи", en: "Language" } },
  { key: "voice_ru", label: { ru: "Голос Piper (русский)", en: "Piper voice (Russian)" } },
  { key: "voice_en", label: { ru: "Голос Piper (английский)", en: "Piper voice (English)" } },
  { key: "quiet_seconds", type: "number", step: 0.1, label: { ru: "Пауза, закрывающая фразу, с", en: "Pause that ends a phrase, s" } },
  { key: "speech_level", type: "number", step: 0.01, label: { ru: "Порог речи (0…1)", en: "Speech level (0…1)" } },
  { key: "cues", type: "check", label: { ru: "Звуковые сигналы", en: "Sound cues" } },
  { group: { ru: "Диктовка", en: "Dictation" } },
  { key: "copy_to_clipboard", type: "check", label: { ru: "Копировать в буфер обмена", en: "Copy to clipboard" } },
  { key: "append_to_file", type: "check", label: { ru: "Дописывать в dictation.md", en: "Append to dictation.md" } },
  { key: "webhook_url", label: { ru: "Webhook для каждого текста", en: "Webhook for each text" },
    hint: { ru: "POST {text, source, ts} — Telegram-бот, n8n, Zapier…", en: "POST {text, source, ts} — a bot, n8n, Zapier…" } },
  { group: { ru: "Устройства", en: "Devices" } },
  { key: "earbuds_enabled", type: "check", label: { ru: "Наушники soundcore", en: "Soundcore earbuds" } },
  { key: "earbuds_address", label: { ru: "Адрес наушников (Linux/Windows)", en: "Earbuds address (Linux/Windows)" },
    hint: { ru: "если не нашлись сами, например AA:BB:CC:DD:EE:FF", en: "if not found automatically" } },
  { key: "use_system_mic", type: "check", label: { ru: "Без наушников — микрофон компьютера", en: "No earbuds: use the computer mic" } },
  { key: "esp32_enabled", type: "check", label: { ru: "Кнопка ESP32 по BLE", en: "ESP32 BLE button" } },
  { key: "wifi_button_enabled", type: "check", label: { ru: "Кнопка ESP32 по Wi-Fi", en: "ESP32 Wi-Fi button" },
    hint: { ru: "UDP, порт 8766: плата находит компьютер сама", en: "UDP port 8766: the board finds the computer itself" } },
];

const SRC_ICON = { screen: "i-pointer", earbuds: "i-headphones", esp32: "i-cpu", keyboard: "i-keyboard", text: "i-msg" };
let lang = localStorage.getItem("lang") || (navigator.language.startsWith("ru") ? "ru" : "en");
let S = { stage: "idle", settings: {}, devices: {}, setup: {}, history: [], logs: [], turn: null };
let ws, connected = false, holding = null, holdStart = 0, levelSeconds = 0;
const $ = (id) => document.getElementById(id);
const t = (k) => (T[lang] && T[lang][k]) || T.en[k] || k;

function send(cmd) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(cmd)); }

function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { connected = true; renderBanner(); };
  ws.onclose = () => { connected = false; renderBanner(); setTimeout(connect, 1500); };
  ws.onmessage = (e) => onEvent(JSON.parse(e.data));
}

function onEvent(m) {
  switch (m.type) {
    case "snapshot":
      S = { ...S, ...m };
      renderAll(); break;
    case "stage":
      S.stage = m.stage; S.turn = m.turn;
      if (m.stage === "listening" && m.turn) resetSteps(m.turn);
      renderStage(); renderSources(); break;
    case "step": renderStep(m); break;
    case "level":
      levelSeconds = m.seconds;
      $("meter-fill").style.width = `${Math.round(m.value * 100)}%`;
      renderStatus(); break;
    case "feed":
      S.history = [...S.history.filter((h) => h.id !== m.item.id), m.item];
      renderFeed(); break;
    case "snapshot_reset": S.history = m.history; renderFeed(); break;
    case "devices": S.devices = { ...m }; delete S.devices.type; renderPills(); renderSources(); break;
    case "setup": S.setup = { ...m }; delete S.setup.type; renderPills(); renderBanner(); break;
    case "settings": S.settings = m.settings; renderModes(); renderSettings(); break;
    case "log":
      S.logs = [...S.logs.slice(-299), m.line];
      $("log").textContent = S.logs.join("\n"); break;
  }
}

// ── render ──

function renderAll() {
  document.documentElement.lang = lang;
  $("lang").textContent = lang === "ru" ? "EN" : "RU";
  document.querySelectorAll("[data-t]").forEach((el) => { el.textContent = t(el.dataset.t); });
  renderModes(); renderPills(); renderBanner(); renderStage(); renderSources(); renderFeed(); renderSettings();
  $("log").textContent = S.logs.join("\n");
}

function renderModes() {
  const mode = S.settings.mode || "assistant";
  document.querySelectorAll("#modes button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  $("mode-hint").textContent = t(`hint_${mode}`);
  $("step-mid-name").textContent = t(mode === "assistant" ? "step_agent" : mode === "dictation" ? "step_out" : "step_save");
  document.querySelector('[data-step="tts"]').style.display = mode === "assistant" ? "" : "none";
  document.querySelector('[data-step="stt"]').style.display = mode === "memo" ? "none" : "";
  $("ask-text").placeholder = t(`ask_${mode}`);
  $("ask-text").disabled = mode === "memo";
}

function pill(cls, text) {
  const el = document.createElement("span");
  el.className = `pill ${cls}`; el.textContent = text; return el;
}

function renderPills() {
  const box = $("pills"); box.replaceChildren();
  const e = S.devices.earbuds || {}, b = S.devices.esp32 || {}, st = S.setup.stt || {}, tt = S.setup.tts || {}, ag = S.setup.agent || {};
  if (e.state === "ready") box.append(pill("ok", `${e.model || e.name || t("earbuds")} · ${e.transport === "IOBluetooth RFCOMM" ? "RFCOMM" : e.transport || ""}`));
  else if (e.state === "connecting") box.append(pill("wait", `${t("earbuds")}: ${t("earbuds_wait")}`));
  else if (e.state !== "disabled") box.append(pill("bad", t("earbuds_off")));
  const w = S.devices.wifi_button || {};
  if (w.state === "connected") box.append(pill("ok", `ESP32 · Wi-Fi · ${w.mode === "toggle" ? t("mode_toggle") : t("mode_hold")}`));
  if (b.state === "connected") box.append(pill("ok", b.name || "ESP32 · BLE"));
  else if (w.state !== "connected") {
    if (b.state === "disabled" && w.state !== "waiting") box.append(pill("", t("esp_off")));
    else box.append(pill("wait", t("esp_wait")));
  }
  box.append(pill(st.state === "ready" ? "ok" : st.state === "error" ? "bad" : "wait",
    `Whisper ${st.model || ""}${st.state === "ready" ? "" : st.state === "error" ? " ✕" : " · " + t("stt_wait")}`));
  box.append(pill(tt.state === "ready" ? "ok" : tt.state === "error" ? "bad" : "wait", `${t("voice")}: Piper`));
  if (ag.label) box.append(pill("ok", ag.label));
}

function renderBanner() {
  const b = $("banner");
  const st = (S.setup.stt || {}).state, tt = (S.setup.tts || {}).state;
  let text = "";
  if (!connected) text = t("banner_offline");
  else if (["missing", "loading"].includes(st) || ["missing", "loading"].includes(tt)) text = t("banner_models");
  b.textContent = text; b.hidden = !text;
}

function renderStage() {
  document.body.dataset.stage = S.stage;
  if (S.stage !== "listening") $("meter-fill").style.width = "0";
  renderStatus();
}

function renderStatus() {
  let text = t(`st_${S.stage}`);
  if (S.stage === "listening" && S.turn) {
    const via = S.turn.audio === "system" ? ` · ${t("system_mic")}` : "";
    text = `${t("st_listening")} · ${levelSeconds.toFixed(1)} s${via}`;
  }
  $("status").textContent = text;
}

function renderSources() {
  const e = (S.devices.earbuds || {}).state, b = S.devices.esp32 || {};
  const active = S.stage !== "idle" && S.turn ? S.turn.source : null;
  document.querySelectorAll(".src").forEach((el) => {
    const src = el.dataset.src;
    const w = S.devices.wifi_button || {};
    const on = src === "earbuds" ? e === "ready" : src === "esp32" ? b.state === "connected" || w.state === "connected" : true;
    el.classList.toggle("off", !on);
    el.classList.toggle("hot", active === src || (src === "esp32" && (b.pressed || w.pressed)));
  });
}

function resetSteps(turn) {
  document.querySelectorAll("#steps li").forEach((li) => { li.className = ""; li.querySelector(".detail").textContent = ""; });
  $("steps").dataset.turn = turn.id;
}

function renderStep(m) {
  const id = m.step === "agent" || m.step === "out" ? "mid" : m.step;
  const li = document.querySelector(`#steps [data-step="${id}"]`);
  if (!li) return;
  if ($("steps").dataset.turn !== m.turn && m.step === "mic") resetSteps({ id: m.turn });
  $("steps").dataset.turn = m.turn;
  li.className = m.status;
  li.querySelector(".detail").textContent = m.detail || "";
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function icon(id) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("class", "i");
  const u = document.createElementNS("http://www.w3.org/2000/svg", "use");
  u.setAttribute("href", `#${id}`); s.append(u); return s;
}

function renderFeed() {
  const feed = $("feed"); feed.replaceChildren();
  const items = [...S.history].reverse();
  if (!items.length) { feed.append(el("div", "empty", t("empty"))); return; }
  for (const h of items) {
    const item = el("div", "item");
    const head = el("div", "item-head");
    const srcName = h.source === "text" ? t("typed") : h.source === "esp32" ? "ESP32" : t(`src_${h.source}`);
    const time = (h.ts || "").slice(11, 16);
    head.append(icon(SRC_ICON[h.source] || "i-msg"), el("span", "", `${srcName} · ${time}${h.seconds ? ` · ${String(h.seconds).replace(".", lang === "ru" ? "," : ".")} s` : ""}`),
      el("span", `tag mode-${h.mode}`, t(h.mode)));
    item.append(head);
    if (h.text) item.append(el("div", "q", h.text));
    if (h.reply) item.append(el("div", "a", h.reply));
    if (h.error) item.append(el("div", "err", h.error === "nothing recognised" ? t("nothing") : h.error));
    if (h.audio && (h.mode === "memo" || h.error)) item.append(player(h.audio, h.seconds));
    const actions = el("div", "item-actions");
    for (const s of h.sinks || []) actions.append(el("span", "tag ok", t(`sinks_${s}`) || s));
    if (h.text) {
      const c = el("button", "ghost", t("copy"));
      c.onclick = () => { navigator.clipboard.writeText(h.reply || h.text); c.textContent = t("copied"); };
      actions.append(c);
    }
    if (h.reply) { const r = el("button", "ghost", t("replay")); r.prepend(icon("i-play")); r.onclick = () => send({ cmd: "replay", id: h.id }); actions.append(r); }
    if (h.audio && h.mode !== "memo" && !h.error) {
      const p = el("button", "ghost", t("recording")); p.prepend(icon("i-play"));
      p.onclick = () => { const pl = player(h.audio, h.seconds); p.replaceWith(pl); pl.querySelector("button").click(); };
      actions.append(p);
    }
    const tm = h.timings || {};
    const parts = [];
    if (tm.stt) parts.push(`stt ${tm.stt}s`);
    if (tm.agent) parts.push(`${t("agent").toLowerCase()} ${tm.agent}s`);
    if (tm.tts) parts.push(`tts ${tm.tts}s`);
    if (parts.length) actions.append(el("span", "timings", parts.join(" · ")));
    item.append(actions);
    feed.append(item);
  }
  // The feed was rebuilt: hand the playing recording to its new player.
  if (current && !document.contains(current)) {
    const again = [...feed.querySelectorAll(".player")].find((x) => x.dataset.src === current.dataset.src);
    if (again) { current = again; again._sync(!audio.paused); }
  }
}

// One compact player in the page's colours; a single <audio> plays one recording at a time.
const audio = new Audio();
let current = null;  // the .player element that owns `audio`
const fmt = (sec) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;

function player(src, seconds) {
  const box = el("div", "player");
  box.dataset.src = src;
  const btn = document.createElement("button");
  btn.setAttribute("aria-label", "Play"); btn.append(icon("i-play"));
  const track = el("div", "track"), fill = el("div", "fill"), time = el("span", "time", fmt(seconds || 0));
  track.append(fill); box.append(btn, track, time);
  box._sync = (playing) => {
    btn.replaceChildren(icon(playing ? "i-pause" : "i-play"));
    const d = audio.duration || seconds || 1;
    fill.style.width = `${current === box ? (audio.currentTime / d) * 100 : 0}%`;
    time.textContent = fmt(current === box && audio.currentTime ? audio.currentTime : seconds || 0);
  };
  btn.onclick = () => {
    if (current === box && !audio.paused) { audio.pause(); return; }
    if (current !== box) { if (current) { const old = current; current = box; old._sync(false); } current = box; audio.src = src; }
    audio.play();
  };
  track.onclick = (e) => {
    if (current !== box) { btn.click(); return; }
    const r = track.getBoundingClientRect();
    if (audio.duration) audio.currentTime = ((e.clientX - r.left) / r.width) * audio.duration;
  };
  return box;
}
for (const ev of ["play", "pause", "timeupdate", "ended"]) {
  audio.addEventListener(ev, () => current && current._sync(!audio.paused && !audio.ended));
}

function renderSettings() {
  const form = $("settings-form");
  if (form.contains(document.activeElement)) return;  // don't clobber typing
  form.replaceChildren();
  for (const f of FIELDS) {
    if (f.group) { form.append(el("div", "group-title", f.group[lang])); continue; }
    const wrap = el("div", `field${f.type === "check" ? " check" : ""}`);
    let input;
    const value = S.settings[f.key];
    if (f.type === "select") {
      input = document.createElement("select");
      for (const o of f.options) { const op = el("option", "", o); op.value = o; input.append(op); }
      if (value && !f.options.includes(value)) { const op = el("option", "", value); op.value = value; input.append(op); }
      input.value = value ?? "";
    } else if (f.type === "textarea") {
      input = document.createElement("textarea"); input.rows = 3; input.value = value ?? "";
    } else {
      input = document.createElement("input");
      input.type = f.type === "check" ? "checkbox" : f.type === "number" ? "number" : f.type === "password" ? "password" : "text";
      if (f.step) input.step = f.step;
      if (f.type === "check") input.checked = !!value; else input.value = value ?? "";
    }
    input.id = `f-${f.key}`;
    input.onchange = () => {
      const v = f.type === "check" ? input.checked : f.type === "number" ? parseFloat(input.value) || 0 : input.value;
      send({ cmd: "settings", values: { [f.key]: v } });
    };
    const label = el("label", "", f.label[lang]); label.htmlFor = input.id;
    if (f.type === "check") wrap.append(input, label); else wrap.append(label, input);
    if (f.hint) wrap.append(el("small", "", f.hint[lang]));
    form.append(wrap);
  }
}

// ── controls ──

function pressStart(source) {
  if (S.stage === "listening" && S.turn && !S.turn.ptt) { send({ cmd: "finish" }); return; }
  if (S.stage !== "idle" && S.stage !== "speaking") return;
  holding = source; holdStart = performance.now();
  send({ cmd: "start", source, ptt: true });
}

function pressEnd(source) {
  if (holding !== source) return;
  holding = null;
  // A quick click switches to "a pause ends the phrase"; a hold ends on release.
  send({ cmd: performance.now() - holdStart < 300 ? "unlatch" : "stop", source });
}

const mic = $("mic");
mic.addEventListener("pointerdown", (e) => { e.preventDefault(); mic.setPointerCapture(e.pointerId); pressStart("screen"); });
mic.addEventListener("pointerup", () => pressEnd("screen"));
mic.addEventListener("pointercancel", () => pressEnd("screen"));
document.addEventListener("keydown", (e) => {
  if (e.code !== "Space" || e.repeat || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  e.preventDefault(); pressStart("keyboard");
});
document.addEventListener("keyup", (e) => { if (e.code === "Space") pressEnd("keyboard"); });

document.querySelectorAll("#modes button").forEach((b) => {
  b.onclick = () => { S.settings.mode = b.dataset.mode; renderModes(); send({ cmd: "settings", values: { mode: b.dataset.mode } }); };
});
$("ask").onsubmit = (e) => {
  e.preventDefault();
  const text = $("ask-text").value.trim();
  if (!text) return;
  send({ cmd: "ask", text, mode: S.settings.mode === "dictation" ? "dictation" : "assistant" });
  $("ask-text").value = "";
};
$("clear").onclick = () => send({ cmd: "clear" });
$("open-settings").onclick = () => { $("settings").hidden = !$("settings").hidden; };
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("settings").hidden = true; });
$("close-settings").onclick = () => { $("settings").hidden = true; };
$("lang").onclick = () => { lang = lang === "ru" ? "en" : "ru"; localStorage.setItem("lang", lang); renderAll(); };

renderAll();
connect();
