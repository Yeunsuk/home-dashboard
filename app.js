// 서비스 패널과 공지 패널은 따로 있고, 화면에서 각각 고른다. 전체는 /api/dashboard 하나로 주고받는다
const KINDS = {
  services: { label: "서비스", key: "servicePanels", field: "service", placeholder: "192.168.0.10:8096" },
  notices: { label: "공지", key: "noticePanels", field: "notice", placeholder: "https://example.com/notice.do" },
};

const state = {
  dashboard: null,
  // 보고 있는 패널은 브라우저마다 기억한다
  panelIds: Object.fromEntries(Object.keys(KINDS).map((kind) => [kind, localStorage.getItem(`${kind}Panel`)])),
};
// 불러온 공지는 다시 그릴 때 재사용하고, ↻를 누를 때만 새로 가져온다
const noticeCache = new Map();

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, children = []) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function panelsOf(kind, dashboard = state.dashboard) {
  return dashboard[KINDS[kind].key];
}

function currentPanel(kind) {
  const panels = panelsOf(kind);
  return panels.find((panel) => panel.id === state.panelIds[kind]) || panels[0];
}

function setPanel(kind, id) {
  state.panelIds[kind] = id;
  localStorage.setItem(`${kind}Panel`, id);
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

// 지금 보고 있는 kind 패널만 바꾼 대시보드
function withPanel(kind, change, dashboard = state.dashboard) {
  const id = currentPanel(kind).id;
  const panels = panelsOf(kind, dashboard).map((panel) => (panel.id === id ? { ...panel, ...change } : panel));
  return { ...dashboard, [KINDS[kind].key]: panels };
}

function withItems(kind, change) {
  return withPanel(kind, { items: change(currentPanel(kind).items) });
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

function showNotice(listEl, result, panelId, url) {
  if (result.error) {
    listEl.textContent = result.error;
    return;
  }
  listEl.replaceChildren(
    ...result.items.map((item) => {
      const check = el("input", { type: "checkbox", checked: item.read, title: "읽음 표시" });
      const link = el("a", {
        href: item.link,
        target: "_blank",
        rel: "noopener",
        draggable: false,
        textContent: `${item.date ? `[${item.date}] ` : ""}${item.title}`,
      });
      check.setAttribute("aria-label", `읽음: ${item.title}`);
      const row = el("div", { className: "notice-row" }, [check, link]);
      row.classList.toggle("read", item.read);
      const mark = async (read) => {
        // 불러온 공지는 다시 그릴 때 재사용하므로 item에도 적어 둔다
        const show = (value) => {
          item.read = check.checked = value;
          row.classList.toggle("read", value);
        };
        show(read);
        try {
          await api("PUT", "/api/read", { panel: panelId, url, id: item.id, read });
        } catch {
          show(!read);
        }
      };
      check.addEventListener("change", () => mark(check.checked));
      // 열어 보면 읽은 것으로 한다. auxclick은 가운데 버튼으로 새 탭에 여는 것
      const opened = (e) => {
        if (e.button !== 2 && !item.read) mark(true);
      };
      link.addEventListener("click", opened);
      link.addEventListener("auxclick", opened);
      return row;
    })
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
  if (listEl.isConnected) showNotice(listEl, result, panelId, item.url);
  btn.classList.remove("spinning");
  btn.disabled = false;
}

function noticeCard(item, index) {
  const panelId = currentPanel("notices").id;
  const list = el("div", { className: "notice", textContent: "불러오는 중..." });
  const refresh = actionButton("↻", "새로고침", () => loadNotice(panelId, item, list, refresh));
  const title = el("a", { className: "notice-title", href: item.url, target: "_blank", rel: "noopener", textContent: item.name });
  const card = el("div", { className: "card notice-card" }, [
    el("div", { className: "notice-head" }, [title, el("div", { className: "card-actions" }, [refresh, ...editActions("notices", item, index)])]),
    list,
  ]);
  const cached = noticeCache.get(noticeKey(panelId, item));
  if (cached) showNotice(list, cached, panelId, item.url);
  else loadNotice(panelId, item, list, refresh);
  return card;
}

// 줄마다 개수 맞추기: 한 줄에 들어가는 최대 개수로 필요한 줄 수를 구하고, 그 줄 수에 고르게 나눈다
// 예) 14개, 한 줄 최대 11개 -> 2줄 -> 7개씩
function fitColumns(kind) {
  const grid = $(kind);
  if (grid.dataset.balance !== "true") return;
  const count = Math.max(1, currentPanel(kind).items.length);
  const style = getComputedStyle(grid);
  const cardWidth = parseFloat(style.getPropertyValue("--card-w"));
  const gap = parseFloat(style.columnGap) || 0;
  const perRow = Math.max(1, Math.floor((grid.clientWidth + gap) / (cardWidth + gap)));
  const rows = Math.ceil(count / perRow);
  grid.style.setProperty("--cols", Math.ceil(count / rows));
}

// 글자 크기, 카드 크기, 줄 맞추기. 옵션 창에서 미리 볼 때도 쓴다
function applyLayout(layout) {
  document.documentElement.style.fontSize = `${layout.fontSize}px`;
  for (const [kind, { field }] of Object.entries(KINDS)) {
    const grid = $(kind);
    grid.style.setProperty("--card-w", `${layout[`${field}Width`]}px`);
    grid.style.setProperty("--card-h", `${layout[`${field}Height`]}px`);
    grid.dataset.balance = layout[`${field}Balance`];
    fitColumns(kind);
  }
}

// 화면 폭이 바뀌면 다시 계산한다
const resizeObserver = new ResizeObserver((entries) => entries.forEach((entry) => fitColumns(entry.target.id)));
Object.keys(KINDS).forEach((kind) => resizeObserver.observe($(kind)));

function savedLayout() {
  const layout = { fontSize: state.dashboard.fontSize };
  for (const [kind, { field }] of Object.entries(KINDS)) {
    const panel = currentPanel(kind);
    Object.assign(layout, {
      [`${field}Width`]: panel.width,
      [`${field}Height`]: panel.height,
      [`${field}Balance`]: panel.balance,
    });
  }
  return layout;
}

function render() {
  for (const [kind, { label }] of Object.entries(KINDS)) {
    const panel = currentPanel(kind);
    document.querySelector(`.panel-picker[data-kind="${kind}"] .panel-btn`).textContent = `${panel.name} ▾`;

    const cards = panel.items.map((item, index) => {
      const card = kind === "services" ? serviceCard(item, index) : noticeCard(item, index);
      // 드래그로 순서를 바꿀 때 원래 위치를 알 수 있게 적어 둔다
      card.dataset.index = index;
      card.querySelectorAll("a, img").forEach((node) => (node.draggable = false));
      return card;
    });
    const add = el("button", { type: "button", className: "card add-card", textContent: `+ ${label} 추가` });
    add.addEventListener("click", () => openItemDialog(kind));
    const hint = el("p", { className: "empty-hint view-only", textContent: "빈 패널. 편집을 눌러 추가한다." });
    $(kind).replaceChildren(...cards, ...(cards.length ? [] : [hint]), add);
    // 패널이 하나뿐이고 비어 있으면 편집할 때만 구역을 보여 준다
    $(`${kind}-section`).classList.toggle("empty", cards.length === 0 && panelsOf(kind).length === 1);
  }
  // 카드를 그린 뒤에 열 수를 계산한다
  applyLayout(savedLayout());
}

// 닫기 버튼 공통 처리
document.querySelectorAll("[data-close]").forEach((btn) =>
  btn.addEventListener("click", () => btn.closest("dialog").close())
);

// ---- 편집 ----

const editBtn = $("edit-btn");

function setEditing(on) {
  document.body.classList.toggle("editing", on);
  editBtn.setAttribute("aria-pressed", on);
}

editBtn.addEventListener("click", () => setEditing(!document.body.classList.contains("editing")));

// ---- 드래그로 순서 바꾸기: 편집 중에만. 마우스와 터치 모두 포인터 이벤트로 처리한다 ----

const DRAG_START_DISTANCE = 6; // 이만큼 움직여야 드래그로 본다. 그 전에 떼면 보통 클릭
let drag = null; // { kind, grid, card, startX, startY, offsetX, offsetY, ghost, moved }

function cardAt(grid, x, y) {
  const card = document.elementFromPoint(x, y)?.closest(".card[data-index]");
  return card && card.parentElement === grid ? card : null;
}

function startDrag(e) {
  const rect = drag.card.getBoundingClientRect();
  const ghost = drag.card.cloneNode(true);
  ghost.classList.add("drag-ghost");
  Object.assign(ghost.style, { width: `${rect.width}px`, height: `${rect.height}px` });
  // 복사본은 그리드 밖에 있으므로 크기 변수를 직접 넘긴다
  for (const name of ["--card-w", "--card-h"]) ghost.style.setProperty(name, drag.grid.style.getPropertyValue(name));
  document.body.append(ghost);
  drag.ghost = ghost;
  drag.offsetX = drag.startX - rect.left;
  drag.offsetY = drag.startY - rect.top;
  drag.moved = true;
  drag.card.classList.add("drag-placeholder");
  document.body.classList.add("dragging");
  moveGhost(e);
}

function moveGhost(e) {
  drag.ghost.style.transform = `translate(${e.clientX - drag.offsetX}px, ${e.clientY - drag.offsetY}px)`;
}

document.addEventListener("pointerdown", (e) => {
  if (!document.body.classList.contains("editing") || e.button !== 0 || drag) return;
  const card = e.target.closest(".card[data-index]");
  // 버튼은 그대로 누를 수 있게 둔다
  if (!card || e.target.closest("button")) return;
  drag = { kind: card.parentElement.id, grid: card.parentElement, card, startX: e.clientX, startY: e.clientY, moved: false };
});

document.addEventListener("pointermove", (e) => {
  if (!drag) return;
  if (!drag.moved) {
    if (Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) < DRAG_START_DISTANCE) return;
    startDrag(e);
  }
  e.preventDefault();
  moveGhost(e);
  const target = cardAt(drag.grid, e.clientX, e.clientY);
  if (!target || target === drag.card) return;
  // 앞에서 끌어오면 뒤에, 뒤에서 끌어오면 앞에 넣는다
  const cards = [...drag.grid.querySelectorAll(".card[data-index]")];
  const before = cards.indexOf(drag.card) > cards.indexOf(target);
  target.insertAdjacentElement(before ? "beforebegin" : "afterend", drag.card);
});

function endDrag(cancel) {
  if (!drag) return;
  const { kind, grid, card, ghost, moved } = drag;
  drag = null;
  if (!moved) return;
  ghost.remove();
  card.classList.remove("drag-placeholder");
  document.body.classList.remove("dragging");
  // 드래그 직후 링크가 열리지 않게 바로 따라오는 클릭을 막는다. 클릭이 안 오면 곧 풀어 준다
  const blockClick = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
  };
  document.addEventListener("click", blockClick, { capture: true, once: true });
  setTimeout(() => document.removeEventListener("click", blockClick, { capture: true }), 0);
  const order = [...grid.querySelectorAll(".card[data-index]")].map((node) => Number(node.dataset.index));
  if (cancel || order.every((index, i) => index === i)) {
    render();
    return;
  }
  save(withItems(kind, (items) => order.map((index) => items[index]))).catch(() => {
    alert("순서 저장 실패");
    render();
  });
}

document.addEventListener("pointerup", () => endDrag(false));
document.addEventListener("pointercancel", () => endDrag(true));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && drag?.moved) endDrag(true);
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
  const item = index === undefined ? null : currentPanel(kind).items[index];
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
    const old = index === undefined ? null : currentPanel(kind).items[index];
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

// ---- 옵션: 글자 크기, 패널 이름과 카드 크기, 패널 추가와 삭제 ----

const optionsDialog = $("options-dialog");
const optionsForm = $("options-form");
const SIZE_FIELDS = ["serviceWidth", "serviceHeight", "noticeWidth", "noticeHeight"];
const FLAG_FIELDS = ["serviceBalance", "noticeBalance"];

function optionValues() {
  const { elements } = optionsForm;
  return {
    ...Object.fromEntries(["fontSize", ...SIZE_FIELDS].map((name) => [name, Number(elements[name].value)])),
    ...Object.fromEntries(FLAG_FIELDS.map((name) => [name, elements[name].checked])),
  };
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
  for (const name of FLAG_FIELDS) elements[name].checked = saved[name];
  for (const [kind, { field }] of Object.entries(KINDS)) {
    elements[`${field}Name`].value = currentPanel(kind).name;
    optionsForm.querySelector(`[data-delete="${kind}"]`).disabled = panelsOf(kind).length === 1;
  }
  previewOptions();
  optionsDialog.showModal();
});

optionsForm.addEventListener("input", previewOptions);
// 저장하지 않고 닫으면 원래대로 돌린다
optionsDialog.addEventListener("close", () => applyLayout(savedLayout()));

optionsForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const values = optionValues();
  let next = { ...state.dashboard, fontSize: values.fontSize };
  for (const [kind, { field }] of Object.entries(KINDS)) {
    next = withPanel(
      kind,
      {
        name: optionsForm.elements[`${field}Name`].value.trim(),
        width: values[`${field}Width`],
        height: values[`${field}Height`],
        balance: values[`${field}Balance`],
      },
      next
    );
  }
  save(next)
    .then(() => optionsDialog.close())
    .catch(() => alert("옵션 저장 실패"));
});

optionsForm.querySelectorAll("[data-add]").forEach((btn) =>
  btn.addEventListener("click", () => {
    const kind = btn.dataset.add;
    const panels = panelsOf(kind);
    const { width, height, balance } = currentPanel(kind);
    // 새 패널은 지금 패널의 카드 크기와 줄 맞추기를 이어받는다
    const panel = { id: `p-${Date.now().toString(36)}`, name: `${KINDS[kind].label} ${panels.length + 1}`, width, height, balance, items: [] };
    save({ ...state.dashboard, [KINDS[kind].key]: [...panels, panel] })
      .then(() => {
        optionsDialog.close();
        setPanel(kind, panel.id);
        // 빈 패널이므로 바로 추가할 수 있게 편집을 켠다
        setEditing(true);
      })
      .catch(() => alert("패널 추가 실패. 패널은 종류마다 20개까지 만들 수 있음."));
  })
);

optionsForm.querySelectorAll("[data-delete]").forEach((btn) =>
  btn.addEventListener("click", () => {
    const kind = btn.dataset.delete;
    const panel = currentPanel(kind);
    if (!confirm(`${KINDS[kind].label} 패널 "${panel.name}"을 삭제할까? 안의 ${KINDS[kind].label}도 함께 지워짐.`)) return;
    const panels = panelsOf(kind).filter((p) => p.id !== panel.id);
    save({ ...state.dashboard, [KINDS[kind].key]: panels })
      .then(() => {
        optionsDialog.close();
        setPanel(kind, panels[0].id);
      })
      .catch(() => alert("패널 삭제 실패"));
  })
);

// ---- 패널 선택: 구역마다 목록에서 고르면 바로 바뀐다 ----

function closePanelMenus() {
  document.querySelectorAll(".panel-picker").forEach((picker) => {
    picker.querySelector(".panel-menu").hidden = true;
    picker.querySelector(".panel-btn").setAttribute("aria-expanded", "false");
  });
}

document.querySelectorAll(".panel-picker").forEach((picker) => {
  const kind = picker.dataset.kind;
  const btn = picker.querySelector(".panel-btn");
  const menu = picker.querySelector(".panel-menu");
  btn.addEventListener("click", () => {
    const wasOpen = !menu.hidden;
    closePanelMenus();
    if (wasOpen) return;
    const current = currentPanel(kind).id;
    menu.replaceChildren(
      ...panelsOf(kind).map((panel) => {
        const item = el("button", { type: "button", role: "menuitemradio", textContent: panel.name });
        item.setAttribute("aria-checked", panel.id === current);
        item.addEventListener("click", () => {
          closePanelMenus();
          if (panel.id !== current) setPanel(kind, panel.id);
        });
        return item;
      })
    );
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    menu.querySelector('[aria-checked="true"]')?.focus();
  });
});

// 바깥을 누르거나 Esc를 누르면 닫는다
document.addEventListener("click", (e) => {
  if (!e.target.closest(".panel-picker")) closePanelMenus();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closePanelMenus();
});

// ---- 메모: 휴대폰과 컴퓨터 사이에 텍스트와 파일 옮기기 ----

const MEMO_POLL_MS = 5000;
const memoDialog = $("memo-dialog");
const memoForm = $("memo-form");
const memoFiles = $("memo-files");
let memos = null; // 서버가 준 { items, slots, maxBytes }
let memoUploading = false;

function showMemos(next) {
  // 바뀐 것이 없으면 다시 그리지 않는다. 글자를 선택하거나 스크롤하던 것이 풀리기 때문이다
  if (JSON.stringify(next) === JSON.stringify(memos)) return;
  memos = next;
  renderMemos();
}

function loadMemos() {
  return api("GET", "/api/memos").then(showMemos);
}

function fileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

function memoTime(seconds) {
  return new Date(seconds * 1000).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

async function copyText(text) {
  // navigator.clipboard는 https나 localhost에서만 있다. http 내부망 주소에서는 예전 방식으로 복사한다
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  const area = el("textarea", { value: text, readOnly: true });
  area.style.cssText = "position:fixed;top:0;opacity:0";
  document.body.append(area);
  area.select();
  area.setSelectionRange(0, text.length);
  const copied = document.execCommand("copy");
  area.remove();
  if (!copied) throw new Error("copy failed");
}

function memoButton(text, onClick) {
  const btn = el("button", { type: "button", className: "tool-btn", textContent: text });
  btn.addEventListener("click", () => onClick(btn));
  return btn;
}

function memoTextBody(text) {
  // 짝수 번째는 보통 글자, 홀수 번째는 주소
  const parts = text.split(/(https?:\/\/[^\s<>"']+)/i);
  return el("div", { className: "memo-text" }, parts.map((part, i) =>
    i % 2 ? el("a", { href: part, target: "_blank", rel: "noopener", textContent: part }) : part
  ));
}

function memoCard(memo) {
  const remove = memoButton("삭제", () => {
    if (!confirm(memo.type === "file" ? `"${memo.name}" 삭제할까?` : "이 메모를 삭제할까?")) return;
    api("DELETE", `/api/memos/${memo.id}`).then(showMemos).catch(() => alert("삭제 실패"));
  });
  if (memo.type === "text") {
    const copy = memoButton("복사", (btn) =>
      copyText(memo.text)
        .then(() => {
          btn.textContent = "복사됨";
          setTimeout(() => (btn.textContent = "복사"), 1500);
        })
        .catch(() => alert("복사 실패. 글자를 길게 눌러 직접 복사해 줘."))
    );
    return el("div", { className: "card memo-card" }, [
      memoTextBody(memo.text),
      el("div", { className: "memo-info", textContent: memoTime(memo.created) }),
      el("div", { className: "memo-buttons" }, [copy, remove]),
    ]);
  }
  const url = `/api/memos/${memo.id}`;
  const download = el("a", { className: "tool-btn", href: url, download: memo.name, textContent: "다운로드" });
  return el("div", { className: "card memo-card" }, [
    ...(memo.image ? [el("img", { className: "memo-preview", src: url, alt: "" })] : []),
    el("div", { className: "memo-name", textContent: memo.name, title: memo.name }),
    el("div", { className: "memo-info", textContent: `${fileSize(memo.size)} · ${memoTime(memo.created)}` }),
    el("div", { className: "memo-buttons" }, [download, remove]),
  ]);
}

function emptyMemo() {
  const text = memoButton("텍스트", () => {
    memoForm.reset();
    memoDialog.showModal();
  });
  const file = memoButton("파일", () => memoFiles.click());
  return el("div", { className: "card memo-card memo-empty" }, [el("div", { className: "memo-buttons" }, [text, file])]);
}

function renderMemos() {
  const cards = memos.items.map(memoCard);
  if (memoUploading && cards.length < memos.slots) {
    cards.push(el("div", { className: "card memo-card memo-empty", textContent: "올리는 중..." }));
  }
  while (cards.length < memos.slots) cards.push(emptyMemo());
  $("memos").replaceChildren(...cards);
}

memoForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const submit = memoForm.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    showMemos(await api("POST", "/api/memos", { text: memoForm.elements.text.value }));
    memoDialog.close();
  } catch (err) {
    alert(`메모 저장 실패: ${err.message}`);
  } finally {
    submit.disabled = false;
  }
});

async function uploadMemo(file) {
  const res = await fetch("/api/memos/file", {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) },
    body: file,
  });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error);
  return body;
}

memoFiles.addEventListener("change", async () => {
  const files = [...memoFiles.files];
  memoFiles.value = ""; // 같은 파일을 다시 골라도 change가 오게 한다
  if (!files.length || memoUploading) return;
  const free = memos.slots - memos.items.length;
  if (files.length > free) return alert(`빈 칸이 ${free}개뿐임. 파일을 줄이거나 메모를 지워 줘.`);
  const big = files.find((file) => file.size > memos.maxBytes);
  if (big) return alert(`"${big.name}"이 너무 큼. 파일 하나에 ${fileSize(memos.maxBytes)}까지.`);
  memoUploading = true;
  renderMemos();
  try {
    for (const file of files) showMemos(await uploadMemo(file));
  } catch (err) {
    alert(`파일 올리기 실패: ${err.message}`);
  } finally {
    memoUploading = false;
    renderMemos();
  }
});

// 다른 기기에서 올린 것이 보이게, 화면을 보고 있을 때만 주기적으로 확인한다
function refreshMemos() {
  if (!document.hidden) loadMemos().catch(() => {});
}
setInterval(refreshMemos, MEMO_POLL_MS);
document.addEventListener("visibilitychange", refreshMemos);

// ---- 시작 ----

loadMemos().catch(() => ($("memos").textContent = "메모를 불러오지 못함"));

api("GET", "/api/dashboard")
  .then((dashboard) => {
    state.dashboard = dashboard;
    render();
  })
  .catch(() => document.body.prepend("목록을 불러오지 못함"));
