"use strict";

const readingForm = document.getElementById("reading-form");
if (readingForm) {
  const fields = readingForm.querySelector("fieldset");
  const feedback = document.getElementById("reading-feedback");
  const status = readingForm.elements.namedItem("status");
  const page = readingForm.elements.namedItem("progress_page");
  const percent = readingForm.elements.namedItem("progress_percent");
  const rating = readingForm.elements.namedItem("rating");
  let savedStatus = status.value;

  function message(text, error = false) {
    feedback.textContent = text;
    feedback.classList.toggle("error", error);
  }

  readingForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!readingForm.reportValidity()) return;

    const patch = {};
    if (status.value !== savedStatus) patch.status = status.value;
    if (page.valueAsNumber !== Number(page.defaultValue)) patch.progress_page = page.valueAsNumber;
    if (percent.value !== "") patch.progress_percent = percent.value;
    if (rating.value !== rating.defaultValue) patch.rating = rating.value === "" ? null : rating.value;
    if (Object.keys(patch).length === 0) {
      message("Nenhuma alteração para salvar.");
      return;
    }

    fields.disabled = true;
    message("Salvando…");
    try {
      const response = await fetch(readingForm.action, {
        method: "PATCH",
        mode: "same-origin",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(patch),
      });
      const item = await response.json();
      if (!response.ok) {
        message(typeof item.detail === "string" ? item.detail : "Não foi possível salvar. Revise os campos.", true);
        return;
      }

      savedStatus = status.value = item.status;
      page.value = page.defaultValue = item.progress_page;
      rating.value = rating.defaultValue = item.rating ?? "";
      percent.value = "";
      document.querySelector("[data-reading-status]").textContent = status.selectedOptions[0].textContent;
      document.querySelector("[data-reading-page]").textContent = item.progress_page;
      document.querySelector("[data-reading-percent]").textContent = `${item.progress_percent}%`;
      document.querySelector("[data-reading-rating]").textContent = item.rating ?? "Sem nota";
      document.querySelector(".reading-progress progress").value = item.progress_percent;
      message(item.git_warning || "Leitura atualizada.");
    } catch {
      message("Não foi possível salvar a leitura. Confira se a API local está ativa.", true);
    } finally {
      fields.disabled = false;
    }
  });
  fields.disabled = false;
}
