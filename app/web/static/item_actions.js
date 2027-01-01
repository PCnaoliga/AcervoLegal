"use strict";

(() => {
  function showMessage(target, text, error = false) {
    target.textContent = text;
    target.classList.toggle("error", error);
  }

  const reviewForm = document.getElementById("init-review-form");
  if (reviewForm) {
    const button = reviewForm.querySelector("button");
    const feedback = document.getElementById("review-feedback");
    reviewForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (button.disabled) return;
      button.disabled = true;
      showMessage(feedback, "Criando arquivo Markdown…");
      let created = false;
      try {
        const response = await fetch(reviewForm.action, {method: "POST", mode: "same-origin"});
        if (!response.ok) {
          showMessage(feedback, "Não foi possível iniciar a resenha. Confira a pasta de resenhas e tente novamente.", true);
          return;
        }
        created = true;
        const result = await response.json();
        // A prévia usa a mesma sanitização da página de detalhe.
        const page = await fetch(window.location.href, {mode: "same-origin"});
        if (!page.ok) throw new Error("Prévia indisponível.");
        const doc = new DOMParser().parseFromString(await page.text(), "text/html");
        const preview = doc.getElementById("review-preview");
        if (!preview) throw new Error("Prévia indisponível.");
        document.getElementById("review-preview").replaceChildren(...preview.childNodes);
        showMessage(feedback, result.git_warning || "Resenha iniciada. Edite o arquivo Markdown no Obsidian ou no Neovim.");
      } catch {
        showMessage(feedback, created
          ? "Resenha iniciada, mas a prévia não atualizou. Recarregue a página para vê-la."
          : "Não foi possível confirmar a criação da resenha. Confira a API local.", true);
      } finally {
        if (created) reviewForm.remove();
        else button.disabled = false;
      }
    });
    button.disabled = false;
  }

  const quoteForm = document.getElementById("quote-form");
  if (!quoteForm) return;
  const fields = quoteForm.querySelector("fieldset");
  const feedback = quoteForm.querySelector(".form-feedback");

  quoteForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (fields.disabled || !quoteForm.reportValidity()) return;
    const values = new FormData(quoteForm);
    const quote = {content: values.get("content").trim()};
    if (values.get("page") !== "") quote.page = Number(values.get("page"));
    if (values.get("note").trim()) quote.note = values.get("note").trim();
    fields.disabled = true;
    showMessage(feedback, "Salvando citação…");
    try {
      const response = await fetch(quoteForm.action, {
        method: "POST",
        mode: "same-origin",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(quote),
      });
      if (!response.ok) {
        const message = response.status === 422
          ? "Informe um trecho válido e, se preencher a página, use um número inteiro positivo."
          : "Não foi possível salvar a citação. Tente novamente.";
        showMessage(feedback, message, true);
        return;
      }
      const result = await response.json();
      const figure = document.createElement("figure");
      figure.className = "quote";
      const excerpt = document.createElement("blockquote");
      excerpt.textContent = result.content;
      figure.append(excerpt);
      if (result.page || result.note) {
        const caption = document.createElement("figcaption");
        caption.textContent = [result.page ? `Página ${result.page}` : "", result.note].filter(Boolean).join(" · ");
        figure.append(caption);
      }
      document.getElementById("quotes-empty")?.remove();
      document.getElementById("quote-list").append(figure);
      quoteForm.reset();
      showMessage(feedback, "Citação adicionada.");
    } catch {
      showMessage(feedback, "Não foi possível confirmar o envio. Confira a API local.", true);
    } finally {
      fields.disabled = false;
    }
  });
  fields.disabled = false;
})();
