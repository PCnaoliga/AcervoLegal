"use strict";

(() => {
  const counts = {
    checked: "Verificados",
    added: "Adicionados",
    updated: "Atualizados",
    skipped: "Ignorados",
    skipped_duplicate: "Duplicatas ignoradas",
  };

  function renderSummary(target, result) {
    const summary = document.createElement("dl");
    summary.className = "metadata";
    const errors = Array.isArray(result.errors) ? result.errors : [];
    for (const [key, label] of Object.entries({...counts, errors: "Erros"})) {
      const value = key === "errors" ? errors.length : result[key];
      if (!Number.isInteger(value)) continue;
      const group = document.createElement("div");
      const term = document.createElement("dt");
      const definition = document.createElement("dd");
      term.textContent = label;
      definition.textContent = value;
      group.append(term, definition);
      summary.append(group);
    }
    target.replaceChildren(summary);
    if (errors.length) {
      const issues = document.createElement("ul");
      for (const error of errors) {
        const issue = document.createElement("li");
        issue.textContent = [error.path, error.message].filter(Boolean).join(" — ");
        issues.append(issue);
      }
      target.append(issues);
    }
    return errors.length;
  }

  for (const form of document.querySelectorAll("[data-sync-form]")) {
    const button = form.querySelector("button");
    const feedback = form.querySelector(".form-feedback");
    const summary = form.parentElement.querySelector("[data-sync-summary]");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (button.disabled) return;
      button.disabled = true;
      feedback.classList.remove("error");
      feedback.textContent = "Sincronizando...";
      summary.replaceChildren();
      try {
        const response = await fetch(form.action, {method: "POST", mode: "same-origin"});
        if (!response.ok) throw new Error("Falha na sincronização.");
        const errors = renderSummary(summary, await response.json());
        feedback.textContent = errors ? "Sincronização concluída com erros." : "Sincronização concluída.";
      } catch {
        feedback.textContent = "Não foi possível sincronizar. Confira a API local e a origem selecionada.";
        feedback.classList.add("error");
      } finally {
        button.disabled = false;
      }
    });
    button.disabled = false;
  }
})();
