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
