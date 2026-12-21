// 서비스와 공지는 패널마다 따로 있다. 전체 구조는 서버의 /api/dashboard 하나로 주고받는다
const KINDS = {
  services: { label: "서비스", sizeKey: "service", placeholder: "192.168.0.10:8096" },
  notices: { label: "공지", sizeKey: "notice", placeholder: "https://example.com/notice.do" },
};
const SIZE_FIELDS = ["serviceWidth", "serviceHeight", "noticeWidth", "noticeHeight"];

const state = { dashboard: null, panelId: localStorage.getItem("panel") };
// 불러온 공지는 다시 그릴 때 재사용하고, ↻를 누를 때만 새로 가져온다
const noticeCache = new Map();

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, children = []) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function currentPanel() {
  const { panels } = state.dashboard;
  return panels.find((panel) => panel.id === state.panelId) || panels[0];
}

function setPanel(id) {
  state.panelId = id;
  localStorage.setItem("panel", id);
  render();
}

async function api(method, path, data) {
  const res = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error);
  return body;
}

async function save(next) {
  state.dashboard = await api("PUT", "/api/dashboard", next);
  render();
}

// 지금 패널만 바꾼 대시보드
function withPanel(change) {
  const id = currentPanel().id;
  const panels = state.dashboard.panels.map((panel) => (panel.id === id ? { ...panel, ...change } : panel));
  return { ...state.dashboard, panels };
}

function withItems(kind, change) {
  return withPanel({ [kind]: change(currentPanel()[kind]) });
}

// ---- 카드 ----

function letterIcon(name) {
  return el("div", { className: "letter-icon", textContent: name.charAt(0) });
}

function createIcon(service) {
  if (!service.icon) return letterIcon(service.name);
  const img = el("img", { alt: "", src: service.icon });
  img.onerror = () => img.replaceWith(letterIcon(service.name));
  return img;
}

function actionButton(text, title, onClick, editOnly) {
  const btn = el("button", { type: "button", className: `icon-btn${editOnly ? " edit-only" : ""}`, textContent: text, title });
  btn.addEventListener("click", onClick);
  return btn;
}

function editActions(kind, item, index) {
  return [
    actionButton("✎", "수정", () => openItemDialog(kind, index), true),
    actionButton("×", "삭제", () => {
      if (!confirm(`"${item.name}" 삭제할까?`)) return;
      save(withItems(kind, (items) => items.filter((_, i) => i !== index))).catch(() => alert("삭제 실패"));
    }, true),
  ];
}

function serviceCard(item, index) {
  const link = el("a", { className: "card-link", href: item.url, target: "_blank", rel: "noopener" }, [
    createIcon(item),
    el("span", { textContent: item.name }),
  ]);
  return el("div", { className: "card" }, [link, el("div", { className: "card-actions" }, editActions("services", item, index))]);
}

function noticeKey(panelId, item) {
  return JSON.stringify([panelId, item.url, item.limit, item.skip]);
}

function showNotice(listEl, result) {
  if (result.error) {
    listEl.textContent = result.error;
    return;
  }
  listEl.replaceChildren(
    ...result.items.map((item) =>
      el("a", {
        href: item.link,
        target: "_blank",
        rel: "noopener",
        textContent: `${item.date ? `[${item.date}] ` : ""}${item.title}`,
      })
    )
  );
}

async function loadNotice(panelId, item, listEl, btn) {
  btn.classList.add("spinning");
  btn.disabled = true;
  let result;
  try {
    const query = new URLSearchParams({ panel: panelId, url: item.url });
    result = await api("GET", `/api/notice?${query}`);
  } catch (e) {
    result = { error: e.message || "불러오기 실패" };
  }
  noticeCache.set(noticeKey(panelId, item), result);
  if (listEl.isConnected) showNotice(listEl, result);
  btn.classList.remove("spinning");
  btn.disabled = false;
}

function noticeCard(item, index, panelId) {
  const list = el("div", { className: "notice", textContent: "불러오는 중..." });
  const refresh = actionButton("↻", "새로고침", () => loadNotice(panelId, item, list, refresh));
  const title = el("a", { className: "notice-title", href: item.url, target: "_blank", rel: "noopener", textContent: item.name });
  const card = el("div", { className: "card notice-card" }, [
    el("div", { className: "notice-head" }, [title, el("div", { className: "card-actions" }, [refresh, ...editActions("notices", item, index)])]),
    list,
  ]);
  const cached = noticeCache.get(noticeKey(panelId, item));
  if (cached) showNotice(list, cached);
  else loadNotice(panelId, item, list, refresh);
  return card;
}

// 글자 크기와 카드 크기. 옵션 창에서 미리 볼 때도 쓴다
function applyLayout({ fontSize, ...sizes }) {
  document.documentElement.style.fontSize = `${fontSize}px`;
  for (const [kind, { sizeKey }] of Object.entries(KINDS)) {
    $(kind).style.setProperty("--card-w", `${sizes[`${sizeKey}Width`]}px`);
    $(kind).style.setProperty("--card-h", `${sizes[`${sizeKey}Height`]}px`);
  }
}

function savedLayout() {
  return { ...currentPanel(), fontSize: state.dashboard.fontSize };
}

function render() {
  const panel = currentPanel();
  applyLayout(savedLayout());
  $("panel-name").textContent = panel.name;

  for (const [kind, { label }] of Object.entries(KINDS)) {
    const grid = $(kind);
    const cards = panel[kind].map((item, index) =>
      kind === "services" ? serviceCard(item, index) : noticeCard(item, index, panel.id)
    );
    const add = el("button", { type: "button", className: "card add-card", textContent: `+ ${label} 추가` });
    add.addEventListener("click", () => openItemDialog(kind));
    grid.replaceChildren(...cards, add);
    // 비어 있는 구역은 편집할 때만 보인다
    $(`${kind}-section`).classList.toggle("empty", cards.length === 0);
  }
}

// 닫기 버튼 공통 처리
document.querySelectorAll("[data-close]").forEach((btn) =>
  btn.addEventListener("click", () => btn.closest("dialog").close())
);

// ---- 편집 ----

$("edit-btn").addEventListener("click", (e) => {
  const editing = document.body.classList.toggle("editing");
  e.currentTarget.setAttribute("aria-pressed", editing);
});

// 서비스, 공지 추가와 수정
const itemDialog = $("item-dialog");
const itemForm = $("item-form");
let editing; // { kind, index } index가 없으면 추가

function setSection(selector, on) {
  const box = itemForm.querySelector(selector);
  box.hidden = !on;
  // 숨긴 칸은 검사하지 않게 끈다
  box.querySelectorAll("input").forEach((input) => (input.disabled = !on));
}

function openItemDialog(kind, index) {
  editing = { kind, index };
  const item = index === undefined ? null : currentPanel()[kind][index];
  const { elements } = itemForm;
  itemForm.reset();
  $("item-title").textContent = `${KINDS[kind].label} ${item ? "수정" : "추가"}`;
  setSection(".services-only", kind === "services");
  setSection(".notices-only", kind === "notices");
  elements.url.placeholder = KINDS[kind].placeholder;
  elements.name.value = item?.name ?? "";
  elements.url.value = item?.url ?? "";
  elements.limit.value = item?.limit ?? 5;
  elements.skip.value = item?.skip ?? 0;
  itemDialog.showModal();
}

function fullUrl(address) {
  const value = address.trim();
  return /^https?:\/\//i.test(value) ? value : `http://${value}`;
}

async function buildItem(kind, old) {
  const { elements } = itemForm;
  const name = elements.name.value.trim();
  const url = fullUrl(elements.url.value);
  if (kind === "notices") {
    return { name, url, limit: Number(elements.limit.value), skip: Number(elements.skip.value) };
  }
  const iconUrl = elements.icon.value.trim();
  // 주소나 아이콘 주소가 바뀔 때만 아이콘을 다시 받는다
  if (old && old.url === url && !iconUrl) return { name, url, icon: old.icon };
  const { icon } = await api("POST", "/api/icon", { url, icon: iconUrl ? fullUrl(iconUrl) : "" });
  return { name, url, icon };
}

itemForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const { kind, index } = editing;
  const submit = itemForm.querySelector('button[type="submit"]');
  submit.disabled = true;
  submit.textContent = kind === "services" ? "아이콘 받는 중..." : "저장 중...";
  try {
    const old = index === undefined ? null : currentPanel()[kind][index];
    const item = await buildItem(kind, old);
    await save(withItems(kind, (items) => (old ? items.map((it, i) => (i === index ? item : it)) : [...items, item])));
    itemDialog.close();
  } catch {
    alert("저장 실패. 이름과 주소를 확인해 줘.");
  } finally {
    submit.disabled = false;
    submit.textContent = "저장";
  }
});

// ---- 옵션: 글자 크기, 카드 크기, 패널 추가 ----

const optionsDialog = $("options-dialog");
const optionsForm = $("options-form");

function optionValues() {
  const { elements } = optionsForm;
  return Object.fromEntries(["fontSize", ...SIZE_FIELDS].map((name) => [name, Number(elements[name].value)]));
}

// 범위 안의 값만 미리 보여 준다
function previewOptions() {
  const values = optionValues();
  $("font-size-value").textContent = `${values.fontSize}px`;
  const saved = savedLayout();
  for (const name of SIZE_FIELDS) {
    if (!optionsForm.elements[name].checkValidity()) values[name] = saved[name];
  }
  applyLayout(values);
}

$("options-btn").addEventListener("click", () => {
  const { elements } = optionsForm;
  const saved = savedLayout();
  for (const name of ["fontSize", ...SIZE_FIELDS]) elements[name].value = saved[name];
  elements.panelName.value = currentPanel().name;
  $("delete-panel-btn").disabled = state.dashboard.panels.length === 1;
  previewOptions();
  optionsDialog.showModal();
});

optionsForm.addEventListener("input", previewOptions);
// 저장하지 않고 닫으면 원래대로 돌린다
optionsDialog.addEventListener("close", () => applyLayout(savedLayout()));

optionsForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const { fontSize, ...sizes } = optionValues();
  const name = optionsForm.elements.panelName.value.trim();
  save({ ...withPanel({ ...sizes, name }), fontSize })
    .then(() => optionsDialog.close())
    .catch(() => alert("옵션 저장 실패"));
});

$("add-panel-btn").addEventListener("click", () => {
  const { panels } = state.dashboard;
  const panel = {
    id: `p-${Date.now().toString(36)}`,
    name: `패널 ${panels.length + 1}`,
    // 새 패널은 지금 패널의 카드 크기를 이어받는다
    ...Object.fromEntries(SIZE_FIELDS.map((name) => [name, currentPanel()[name]])),
    services: [],
    notices: [],
  };
  save({ ...state.dashboard, panels: [...panels, panel] })
    .then(() => {
      optionsDialog.close();
      setPanel(panel.id);
      // 빈 패널이므로 바로 추가할 수 있게 편집을 켠다
      if (!document.body.classList.contains("editing")) $("edit-btn").click();
    })
    .catch(() => alert("패널 추가 실패. 패널은 20개까지 만들 수 있음."));
});

$("delete-panel-btn").addEventListener("click", () => {
  const panel = currentPanel();
  if (!confirm(`"${panel.name}" 패널을 삭제할까? 패널 안의 서비스와 공지도 함께 지워짐.`)) return;
  const panels = state.dashboard.panels.filter((p) => p.id !== panel.id);
  save({ ...state.dashboard, panels })
    .then(() => {
      optionsDialog.close();
      setPanel(panels[0].id);
    })
    .catch(() => alert("패널 삭제 실패"));
});

// ---- 패널 선택: 목록에서 고르면 바로 바뀐다 ----

const panelBtn = $("panel-btn");
const panelMenu = $("panel-menu");

function closePanelMenu() {
  panelMenu.hidden = true;
  panelBtn.setAttribute("aria-expanded", "false");
}

panelBtn.addEventListener("click", () => {
  if (!panelMenu.hidden) return closePanelMenu();
  const current = currentPanel().id;
  panelMenu.replaceChildren(
    ...state.dashboard.panels.map((panel) => {
      const item = el("button", { type: "button", role: "menuitemradio", textContent: panel.name });
      item.setAttribute("aria-checked", panel.id === current);
      item.addEventListener("click", () => {
        closePanelMenu();
        if (panel.id !== current) setPanel(panel.id);
      });
      return item;
    })
  );
  panelMenu.hidden = false;
  panelBtn.setAttribute("aria-expanded", "true");
  panelMenu.querySelector('[aria-checked="true"]')?.focus();
});

// 바깥을 누르거나 Esc를 누르면 닫는다
document.addEventListener("click", (e) => {
  if (!panelMenu.hidden && !e.target.closest(".panel-picker")) closePanelMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !panelMenu.hidden) {
    closePanelMenu();
    panelBtn.focus();
  }
});

// ---- 시작 ----

api("GET", "/api/dashboard")
  .then((dashboard) => {
    state.dashboard = dashboard;
    render();
  })
  .catch(() => document.body.prepend("목록을 불러오지 못함"));
