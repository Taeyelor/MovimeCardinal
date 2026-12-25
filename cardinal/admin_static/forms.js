document.addEventListener('submit', (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== 'post') return;
  if (form.dataset.submitting === '1') {
    event.preventDefault();
    return;
  }
  form.dataset.submitting = '1';
  form.setAttribute('aria-busy', 'true');
  const submitter = event.submitter;
  if (submitter) {
    setTimeout(() => { submitter.disabled = true; }, 0);
  }
}, true);

function bulkFormElements(form) {
  return {
    boxes: [...form.querySelectorAll('[data-bulk-checkbox]')],
    selectAll: form.querySelector('[data-bulk-select-all]'),
    count: form.querySelector('[data-bulk-count]'),
    action: form.querySelector('[data-bulk-action]'),
  };
}

function updateBulkForm(form) {
  const { boxes, selectAll, count, action } = bulkFormElements(form);
  const selected = boxes.filter((box) => box.checked).length;
  if (count) count.textContent = selected + ' مورد انتخاب شده';
  if (action) action.disabled = selected === 0;
  if (selectAll) {
    selectAll.checked = boxes.length > 0 && selected === boxes.length;
    selectAll.indeterminate = selected > 0 && selected < boxes.length;
  }
}

function initBulkForms() {
  document.querySelectorAll('form[data-bulk-form]').forEach(updateBulkForm);
}

document.addEventListener('change', (event) => {
  if (!(event.target instanceof Element)) return;
  const form = event.target.closest('form[data-bulk-form]');
  if (form) updateBulkForm(form);
});

document.addEventListener('click', (event) => {
  if (!(event.target instanceof Element)) return;
  const selectAll = event.target.closest('[data-bulk-select-all]');
  if (!selectAll) return;
  const form = selectAll.closest('form[data-bulk-form]');
  if (!form) return;
  const { boxes } = bulkFormElements(form);
  for (const box of boxes) box.checked = selectAll.checked;
  updateBulkForm(form);
});

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initBulkForms);
} else {
  initBulkForms();
}
