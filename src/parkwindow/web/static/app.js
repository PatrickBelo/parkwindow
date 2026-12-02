// ParkWindow commuter web app (C1). Talks only to the /v1 API.

const TOKEN_KEY = "parkwindow-device-token";
let memoryToken = null;

// Anonymous device ID (NFR-05). Browser storage can be unavailable, so fall
// back to an ID that lasts for this page visit only.
function deviceToken() {
  try {
    let token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      token = crypto.randomUUID();
      localStorage.setItem(TOKEN_KEY, token);
    }
    return token;
  } catch {
    memoryToken = memoryToken || crypto.randomUUID();
    return memoryToken;
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-Device-Token": deviceToken(),
      ...(options.headers || {}),
    },
  });
  if (response.status === 204) return null;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(body.detail)
      ? body.detail.map((d) => d.msg).join("; ")
      : body.detail || `Request failed (${response.status})`;
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return body;
}

const $ = (selector) => document.querySelector(selector);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

function renderRecommendation(container, rec) {
  container.replaceChildren();
  container.append(el("p", "leave", `Leave by ${rec.depart_by}`));

  const park = el("p", "park");
  park.append(`Park at ${rec.facility} by ${rec.arrive_by} `);
  park.append(el("span", `chip ${rec.confidence}`,
    `${Math.round(rec.probability * 100)}% chance · ${rec.confidence}`));
  container.append(park);

  container.append(el("p", "explanation", rec.explanation));
  if (rec.backup_facility) {
    container.append(el("p", "muted", `Backup: ${rec.backup_facility}`));
  }
  if (rec.warnings.length) {
    const list = el("ul", "warnings");
    rec.warnings.forEach((w) => list.append(el("li", null, w)));
    container.append(list);
  }
  container.append(el("p", "fine",
    `${rec.advisory} Forecast ${rec.model_version}, explanation: ${rec.explanation_source}.`));
}

function renderProblem(container, error) {
  container.replaceChildren();
  const message = error.status === 503
    ? "No approved forecast yet. A reviewer has to approve one before departure times appear."
    : error.message;
  container.append(el("p", "error", message));
}

async function loadEntries() {
  const entries = await api("/v1/schedule-entries");
  const list = $("#entries");
  list.replaceChildren();
  $("#empty").hidden = entries.length > 0;

  for (const entry of entries) {
    const item = $("#entry-template").content.firstElementChild.cloneNode(true);
    item.querySelector(".entry-label").textContent = entry.label;
    item.querySelector(".remove").addEventListener("click", async () => {
      await api(`/v1/schedule-entries/${entry.id}`, { method: "DELETE" });
      loadEntries();
    });
    list.append(item);

    const container = item.querySelector(".rec");
    api(`/v1/recommendations/${entry.id}`)
      .then((rec) => renderRecommendation(container, rec))
      .catch((error) => renderProblem(container, error));
  }
}

$("#add-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const errorBox = $("#form-error");
  errorBox.hidden = true;

  const data = Object.fromEntries(new FormData(form));
  if (!data.building.trim()) {
    errorBox.textContent = "Enter the building your class is in.";
    errorBox.hidden = false;
    return;
  }
  try {
    await api("/v1/schedule-entries", {
      method: "POST",
      body: JSON.stringify({
        weekday: Number(data.weekday),
        start_time: data.start_time,
        building: data.building.trim(),
        preferred_facility: data.preferred_facility,
        drive_minutes: Number(data.drive_minutes),
        walk_minutes: Number(data.walk_minutes),
      }),
    });
    form.building.value = "";
    loadEntries();
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
});

$("#delete-me").addEventListener("click", async () => {
  await api("/v1/me", { method: "DELETE" });
  $("#status").textContent = "All your data was deleted from ParkWindow.";
  loadEntries();
});

loadEntries().catch((error) => {
  $("#status").textContent = `Could not reach ParkWindow: ${error.message}`;
});
