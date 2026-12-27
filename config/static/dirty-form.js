(() => {
  const forms = [...document.querySelectorAll('form[data-dirty]')];
  if (!forms.length) return;

  const snapshot = form => JSON.stringify([...new FormData(form)]);
  const initial = new Map(forms.map(form => [form, snapshot(form)]));

  function warn(event) {
    event.preventDefault();
    event.returnValue = true;
  }

  function updateProtection() {
    const dirty = forms.some(form => snapshot(form) !== initial.get(form));
    if (dirty) window.addEventListener('beforeunload', warn);
    else window.removeEventListener('beforeunload', warn);
  }

  for (const form of forms) {
    form.addEventListener('input', updateProtection);
    form.addEventListener('change', updateProtection);
    form.addEventListener('reset', () => setTimeout(updateProtection, 0));
  }

  window.addEventListener('pageshow', updateProtection);
  window.addEventListener('submit', event => {
    if (!event.defaultPrevented && initial.has(event.target)) {
      window.removeEventListener('beforeunload', warn);
    }
  });
  window.addEventListener('click', event => {
    if (event.defaultPrevented || event.button !== 0 || event.altKey ||
        event.ctrlKey || event.metaKey || event.shiftKey) return;

    const cancel = event.target.closest('a[href][data-cancel]');
    if (cancel && (!cancel.target || cancel.target === '_self') && !cancel.hasAttribute('download')) {
      window.removeEventListener('beforeunload', warn);
    }
  });
})();
