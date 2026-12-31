"use strict";

const fieldErrors = {
  title: "Informe um título válido.",
  category: "Selecione uma categoria válida.",
  author: "Revise o nome do autor.",
  format: "Selecione um formato válido.",
  total_pages: "Informe um total de páginas válido.",
  tags: "Revise as tags informadas.",
  file: "Selecione um arquivo válido.",
};

function validationError(detail) {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail) || !detail.length) return "Revise os campos do formulário.";
  const messages = detail.map((issue) => fieldErrors[issue.loc?.[1]] ?? "Revise os campos do formulário.");
  return [...new Set(messages)].join(" ");
}

function makeRequest(form, upload) {
  const data = new FormData(form);
  const tags = data.get("tags").split(",").map((tag) => tag.trim()).filter(Boolean);
  const author = data.get("author").trim();
  data.set("title", data.get("title").trim());
  const request = {method: "POST", mode: "same-origin"};
  if (upload) {
    data.delete("tags");
    for (const tag of tags) data.append("tags", tag);
    if (author) data.set("author", author);
    else data.delete("author");
    return {...request, body: data};
  }

  const item = {title: data.get("title"), category: data.get("category")};
  if (author) item.author = author;
  if (tags.length) item.tags = tags;
  if (data.get("format")) item.format = data.get("format");
  if (data.get("total_pages")) item.total_pages = Number(data.get("total_pages"));
  return {...request, headers: {"Content-Type": "application/json"}, body: JSON.stringify(item)};
}

for (const form of document.querySelectorAll("[data-entry-kind]")) {
  const upload = form.dataset.entryKind === "upload";
  const detailUrl = form.closest("[data-detail-url]").dataset.detailUrl;
  const button = form.querySelector("button[type=submit]");
  const feedback = form.querySelector(".form-feedback");

  function message(text, error = false) {
    feedback.textContent = text;
    feedback.classList.toggle("error", error);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled || !form.reportValidity()) return;
    button.disabled = true;
    message(upload ? "Enviando para o Google Drive…" : "Cadastrando item…");
    let redirecting = false;
    try {
      const response = await fetch(form.action, makeRequest(form, upload));
      if (response.status === 201) {
        const item = await response.json();
        if (typeof item.id !== "string" || !item.id) throw new Error("Item sem identificador.");
        window.location.href = detailUrl.replace("ITEM_ID", encodeURIComponent(item.id));
        redirecting = true;
      } else if (upload && response.status === 409) {
        message("Este arquivo já existe no catálogo.", true);
      } else if (response.status === 422) {
        const problem = await response.json();
        message(validationError(problem.detail), true);
      } else if (upload && response.status === 415) {
        message("Formato não suportado. Selecione um dos formatos indicados.", true);
      } else {
        message(upload ? "Não foi possível enviar o arquivo. Tente novamente." : "Não foi possível cadastrar o item. Tente novamente.", true);
      }
    } catch {
      message("Não foi possível concluir o envio. Confira se a API local está ativa e tente novamente.", true);
    } finally {
      if (!redirecting) button.disabled = false;
    }
  });

  form.querySelector("fieldset").disabled = false;
}
