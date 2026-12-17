"use strict";

const apiRoot = "/api/v1";
const jsonBody = (body) => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

async function apiRequest(path, options) {
  const response = await fetch(apiRoot + path, options);
  if (response.status === 204) return null;

  const body = await response.json().catch(() => null);
  if (response.ok) return body;

  const detail = body?.detail;
  let message = `The request failed (HTTP ${response.status}).`;
  if (typeof detail === "string") message = detail;
  if (Array.isArray(detail)) message = detail.map(({ msg }) => msg).join(" ");
  if (detail?.message) message = detail.message;
  const error = new Error(message);
  if (response.status === 409 && /^[\da-f-]{36}$/i.test(detail?.media_id ?? "")) {
    error.mediaId = detail.media_id;
  }
  throw error;
}

function showStatus(form, message, error = null) {
  const status = form.querySelector("[data-form-status]");
  status.textContent = message;
  status.hidden = false;
  status.classList.toggle("error", error !== null);
  if (error?.mediaId) {
    const link = document.createElement("a");
    link.href = `/media/${error.mediaId}`;
    link.textContent = "Open existing item";
    status.append(" ", link);
  }
}

function wireForm(form, submit, pendingLabel) {
  const button = form.querySelector('button[type="submit"]');
  button.disabled = false;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    if (form.dataset.apiForm === "trash" &&
        !window.confirm("Move this item to trash? You can restore it later.")) return;

    button.disabled = true;
    form.setAttribute("aria-busy", "true");
    showStatus(form, pendingLabel);
    try {
      await submit(new FormData(form));
    } catch (error) {
      const message = error instanceof TypeError
        ? "Could not reach the server. Try again."
        : error.message;
      showStatus(form, message, error);
    } finally {
      button.disabled = false;
      form.removeAttribute("aria-busy");
    }
  });
}

function metadata(fields) {
  const tags = fields.getAll("tags").map((tag) => tag.trim()).filter(Boolean);
  if (!tags.length) throw new Error("Enter at least one tag.");
  return {
    tags,
    author_id: fields.get("author_id") || null,
    title: fields.get("title").trim() || null,
    description: fields.get("description").trim() || null,
    source_url: fields.get("source_url").trim() || null,
  };
}

const importForm = document.querySelector('[data-api-form="import"]');
if (importForm) {
  const fileField = importForm.querySelector("[data-import-file]");
  const urlField = importForm.querySelector("[data-import-url]");
  function selectImportSource() {
    const useUrl = importForm.elements.import_source.value === "url";
    fileField.hidden = importForm.elements.file.disabled = useUrl;
    urlField.hidden = importForm.elements.url.disabled = !useUrl;
  }
  importForm.querySelectorAll('[name="import_source"]').forEach((input) => {
    input.addEventListener("change", selectImportSource);
  });
  selectImportSource();

  wireForm(importForm, async (fields) => {
    const values = metadata(fields);
    let item;
    if (fields.get("import_source") === "url") {
      item = await apiRequest("/media/import-url", {
        method: "POST", ...jsonBody({ ...values, url: fields.get("url").trim() }),
      });
    } else {
      const body = new FormData();
      body.set("file", fields.get("file"));
      values.tags.forEach((tag) => body.append("tags", tag));
      for (const [key, value] of Object.entries(values)) {
        if (key !== "tags" && value !== null) body.set(key, value);
      }
      item = await apiRequest("/media", { method: "POST", body });
    }
    window.location.assign(`/media/${item.media_id}`);
  }, "Importing and inspecting the file…");
}

const editForm = document.querySelector('[data-api-form="edit"]');
if (editForm) {
  const initial = new FormData(editForm);
  wireForm(editForm, async (fields) => {
    const values = { ...metadata(fields), filename: fields.get("filename") || null };
    const changes = Object.fromEntries(Object.entries(values).filter(([key]) =>
      fields.getAll(key).some((value, index) => value !== initial.getAll(key)[index])
    ));
    if (!Object.keys(changes).length) {
      showStatus(editForm, "No changes to save.");
      return;
    }
    await apiRequest(`/media/${editForm.dataset.mediaId}`, {
      method: "PATCH",
      ...jsonBody(changes),
    });
    window.location.reload();
  }, "Saving changes…");
}

const trashForm = document.querySelector('[data-api-form="trash"]');
if (trashForm) {
  wireForm(trashForm, async () => {
    await apiRequest(`/media/${trashForm.dataset.mediaId}`, { method: "DELETE" });
    window.location.assign("/trash");
  }, "Moving to trash…");
}

const restoreForm = document.querySelector('[data-api-form="restore"]');
if (restoreForm) {
  wireForm(restoreForm, async () => {
    await apiRequest(`/media/${restoreForm.dataset.mediaId}/restore`, { method: "POST" });
    window.location.reload();
  }, "Restoring…");
}

const downloadForm = document.querySelector(".custom-download");
if (downloadForm) {
  const filename = downloadForm.elements.filename;
  filename.addEventListener("input", () => filename.setCustomValidity(""));
  downloadForm.addEventListener("submit", (event) => {
    const name = filename.value.trim();
    if (name && name !== "." && name !== ".." && !/[\/\\]/.test(name)) return;
    event.preventDefault();
    filename.setCustomValidity("Enter a filename without directory separators.");
    filename.reportValidity();
  });
}

const authorDialog = document.querySelector("#author-dialog");
if (authorDialog) {
  const open = document.querySelector("[data-open-author]");
  const form = authorDialog.querySelector("[data-author-form]");
  open.hidden = false;
  open.addEventListener("click", () => authorDialog.showModal());
  authorDialog.querySelector("[data-close-author]").addEventListener("click", () => authorDialog.close());
  wireForm(form, async (fields) => {
    const author = await apiRequest("/authors", {
      method: "POST", ...jsonBody({ discord_username: fields.get("discord_username").trim() }),
    });
    const select = document.querySelector("#author");
    select.add(new Option(author.discord_username, author.id, false, true));
    form.reset();
    form.querySelector("[data-form-status]").hidden = true;
    authorDialog.close();
  }, "Creating author…");
}

const tagFilter = document.querySelector("[data-tag-filter]");
if (tagFilter) {
  const inputs = tagFilter.querySelector("[data-tag-inputs]");
  const add = tagFilter.querySelector("[data-add-tag]");
  add.hidden = inputs.children.length >= 20;
  add.addEventListener("click", () => {
    const input = inputs.firstElementChild.cloneNode();
    input.value = "";
    input.setAttribute("aria-label", `Tag filter ${inputs.children.length + 1}`);
    inputs.append(input);
    add.hidden = inputs.children.length >= 20;
    input.focus();
  });
}

document.querySelectorAll(".card-preview img").forEach((image) => {
  const hideBrokenPreview = () => { image.hidden = true; };
  image.addEventListener("error", hideBrokenPreview);
  if (image.complete && !image.naturalWidth) hideBrokenPreview();
});
