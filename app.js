function faviconUrl(siteUrl) {
  try {
    const { hostname, origin } = new URL(siteUrl);
    // 내부망과 Tailscale 주소는 구글에 보내지 않고 서비스에서 직접 가져옴
    const isLocal =
      /^(localhost$|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|\[)|\.local$|\.ts\.net\.?$|^[^.]+$/.test(hostname);
    return isLocal ? `${origin}/favicon.ico` : `https://www.google.com/s2/favicons?domain=${hostname}&sz=64`;
  } catch {
    return "";
  }
}

async function syncNotice(noticeUrl, listEl, btnEl) {
  btnEl.textContent = "동기화 중...";
  btnEl.disabled = true;
  try {
    const res = await fetch(`/api/notice?url=${encodeURIComponent(noticeUrl)}`);
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "요청 실패");
    listEl.replaceChildren(
      ...data.items.map((item) => {
        const a = document.createElement("a");
        a.href = item.link;
        a.target = "_blank";
        a.rel = "noopener";
        a.textContent = `${item.date ? `[${item.date}] ` : ""}${item.title}`;
        return a;
      })
    );
  } catch (e) {
    listEl.textContent = e.message;
  } finally {
    btnEl.textContent = "새로고침";
    btnEl.disabled = false;
  }
}

function createIcon(site) {
  const img = document.createElement("img");
  img.alt = "";
  img.onerror = () => {
    const letter = document.createElement("div");
    letter.className = "letter-icon";
    letter.textContent = site.name.charAt(0);
    img.replaceWith(letter);
  };
  img.src = site.icon || faviconUrl(site.url);
  return img;
}

function createCard(site, isNotice) {
  const card = document.createElement("div");
  card.className = "card";

  const link = document.createElement("a");
  link.className = "card-link";
  link.href = site.url;
  link.target = "_blank";
  link.rel = "noopener";

  const label = document.createElement("span");
  label.textContent = site.name;

  link.append(createIcon(site), label);
  card.appendChild(link);

  if (isNotice) {
    const noticeBox = document.createElement("div");
    noticeBox.className = "notice-box";

    const btn = document.createElement("button");
    btn.className = "sync-btn";
    btn.textContent = "공지 동기화";

    const list = document.createElement("div");
    list.className = "notice";

    btn.addEventListener("click", () => syncNotice(site.url, list, btn));

    noticeBox.append(btn, list);
    card.appendChild(noticeBox);
  }

  return card;
}

const dialog = document.getElementById("add-dialog");
const form = document.getElementById("add-form");
let addItem; // 추가 창을 연 목록의 저장 함수

// 서비스와 공지사항이 같은 방식으로 목록을 보여 주고 저장함
function setupList({ elementId, api, label, placeholder, isNotice }) {
  const listEl = document.getElementById(elementId);
  let items = [];

  async function save(next) {
    const res = await fetch(api, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(next),
    });
    if (!res.ok) throw new Error((await res.json()).error);
    items = await res.json();
    render();
  }

  function render() {
    const cards = items.map((item, index) => {
      const card = createCard(item, isNotice);
      const remove = document.createElement("button");
      remove.className = "remove-btn";
      remove.textContent = "×";
      remove.title = "삭제";
      remove.addEventListener("click", () => {
        if (!confirm(`"${item.name}" 삭제할까?`)) return;
        save(items.filter((_, i) => i !== index)).catch(() => alert("삭제 실패"));
      });
      card.appendChild(remove);
      return card;
    });

    const add = document.createElement("button");
    add.className = "card add-card";
    add.textContent = `+ ${label} 추가`;
    add.addEventListener("click", () => {
      form.reset();
      form.elements.url.placeholder = placeholder;
      addItem = (item) => save([...items, item]);
      dialog.showModal();
    });

    listEl.replaceChildren(...cards, add);
  }

  fetch(api)
    .then((res) => res.json())
    .then((data) => {
      items = data;
      render();
    })
    .catch(() => (listEl.textContent = `${label} 목록을 불러오지 못함`));
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const { name, url, icon } = Object.fromEntries(new FormData(form));
  const address = url.trim();
  const fullUrl = /^https?:\/\//i.test(address) ? address : `http://${address}`;
  addItem({ name, url: fullUrl, icon })
    .then(() => dialog.close())
    .catch(() => alert("저장 실패. 이름과 주소를 확인해 줘."));
});

document.getElementById("cancel-btn").addEventListener("click", () => dialog.close());

setupList({ elementId: "services", api: "/api/services", label: "서비스", placeholder: "192.168.0.10:8096" });
setupList({
  elementId: "notices",
  api: "/api/notices",
  label: "공지",
  placeholder: "https://example.com/notice.do",
  isNotice: true,
});
