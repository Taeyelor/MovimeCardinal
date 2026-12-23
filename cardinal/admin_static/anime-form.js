(function () {
  function addChip(field) {
    const input = field.querySelector('[data-chip-input]');
    const chips = field.querySelector('[data-chips]');
    const name = field.dataset.chipField;
    const value = (input.value || '').trim();
    if (!value) return;
    const existing = [...chips.querySelectorAll('input[type=hidden]')]
      .map((el) => (el.value || '').trim().toLowerCase());
    if (existing.includes(value.toLowerCase())) {
      input.value = '';
      return;
    }
    const chip = document.createElement('span');
    chip.className = 'chip';
    const label = document.createElement('span');
    label.textContent = value;
    const hidden = document.createElement('input');
    hidden.type = 'hidden';
    hidden.name = name;
    hidden.value = value;
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'chip-remove';
    remove.setAttribute('data-chip-remove', '');
    remove.setAttribute('aria-label', 'حذف ' + value);
    remove.textContent = '×';
    chip.append(label, hidden, remove);
    chips.append(chip);
    input.value = '';
    input.focus();
  }

  async function translateField(button) {
    const form = button.closest('form');
    if (!form) return;
    const status = button.closest('.field-row')?.querySelector('[data-translate-status]');
    const sourceField = form.elements[button.dataset.translateSource];
    const fallbackField = button.dataset.translateFallback
      ? form.elements[button.dataset.translateFallback] : null;
    const targetField = form.elements[button.dataset.translateTarget];
    let text = (sourceField?.value || '').trim();
    if (!text && fallbackField) text = (fallbackField.value || '').trim();
    if (!text) {
      if (status) status.textContent = 'ابتدا متن مبدأ را وارد کنید.';
      return;
    }
    const token = form.querySelector('input[name=csrf_token]')?.value || '';
    button.disabled = true;
    if (status) status.textContent = 'در حال ترجمه…';
    try {
      const response = await fetch('/content/translate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token },
        body: JSON.stringify({ text, target: button.dataset.translateLang }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.text) {
        throw new Error(data.error || 'ترجمه انجام نشد.');
      }
      targetField.value = data.text;
      if (status) status.textContent = '';
    } catch (error) {
      if (status) status.textContent = error.message || 'ترجمه انجام نشد.';
    } finally {
      button.disabled = false;
    }
  }

  document.addEventListener('click', (event) => {
    const remove = event.target.closest('[data-chip-remove]');
    if (remove) {
      remove.closest('.chip')?.remove();
      return;
    }
    const add = event.target.closest('[data-chip-add]');
    if (add) {
      addChip(add.closest('[data-chip-field]'));
      return;
    }
    const translate = event.target.closest('[data-translate]');
    if (translate) translateField(translate);
  });

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return;
    const input = event.target.closest('[data-chip-input]');
    if (!input) return;
    event.preventDefault();
    addChip(input.closest('[data-chip-field]'));
  });
})();
