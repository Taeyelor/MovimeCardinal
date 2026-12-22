setInterval(async () => {
  if (document.hidden || !document.querySelector('[data-live-block][data-live-active]')) return;
  try {
    const response = await fetch(window.location.href, {credentials: 'same-origin'});
    if (!response.ok) return;
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    for (const current of document.querySelectorAll('[data-live-block]')) {
      const next = page.querySelector(`[data-live-block="${current.dataset.liveBlock}"]`);
      if (!next) continue;
      current.replaceChildren(...next.childNodes);
      if (next.hasAttribute('data-live-active')) current.setAttribute('data-live-active', '');
      else current.removeAttribute('data-live-active');
    }
  } catch (_) {}
}, 10000);
