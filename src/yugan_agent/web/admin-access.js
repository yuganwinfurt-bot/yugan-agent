/* Framework adapters share closing/focus behavior; authentication stays in each app. */
(() => {
  if (!window.SharedPasswordInput && !document.querySelector('script[data-shared-password]')) {
    const script = document.createElement('script'); script.dataset.sharedPassword = '';
    script.src = new URL('password-input.js?v=20261127-2', document.currentScript.src).href;
    document.head.append(script);
  }
  const selector = '.login-backdrop,.identity-login-backdrop,#auth-dialog[open]';
  let previousFocus;
  const replay = new WeakSet();
  function closeDialog(root) {
    const close = root.querySelector('.login-close,.identity-login-close,#auth-close');
    const submit = root.querySelector('button[type="submit"]');
    if (!close || close.disabled || submit?.disabled || root.classList.contains('admin-closing')) return;
    root.classList.add('admin-closing');
    setTimeout(() => { replay.add(close); close.click(); root.classList.remove('admin-closing'); previousFocus?.focus(); }, matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 150);
  }
  document.addEventListener('click', event => {
    const button = event.target.closest('.login-close,.identity-login-close,#auth-close');
    if (button && replay.has(button)) { replay.delete(button); return; }
    const root = event.target.closest(selector);
    if (!root) return;
    if (button || event.target === root && !root.matches('dialog')) {
      event.preventDefault(); event.stopImmediatePropagation(); closeDialog(root);
    } else if (root.matches('dialog') && event.target === root) {
      const box = root.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) closeDialog(root);
    }
  }, true);
  document.addEventListener('keydown', event => {
    const root = document.querySelector(selector);
    if (!root) return;
    if (event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); closeDialog(root); }
    if (event.key === 'Tab') {
      const controls = [...root.querySelectorAll('button:not(:disabled),input:not(:disabled)')].filter(node => node.getClientRects().length);
      if (!controls.length) return;
      const target = event.shiftKey ? controls.at(-1) : controls[0];
      if (!root.contains(document.activeElement) || document.activeElement === (event.shiftKey ? controls[0] : controls.at(-1))) { event.preventDefault(); target.focus(); }
    }
  }, true);
  document.addEventListener('click', event => { if (event.target.closest('.identity-control-button')) previousFocus = event.target.closest('button'); }, true);

  // Presentation-only adapter: never reads field values or handles authentication.
  const panelSelector = '.login-dialog,.identity-login-modal,.auth-dialog-panel';
  const panels = new Map();
  // A hidden login form may already be filled by the browser. Keep that native
  // fill only during the entry click; visible/manual resets retain their behavior.
  let openingIdentity = false;
  document.addEventListener('click',event => {
    if (!event.target.closest('.identity-control-button')) return;
    openingIdentity = true;
    setTimeout(()=>{openingIdentity=false;},0);
  },true);
  document.addEventListener('reset',event => {
    const form=event.target;
    if (!openingIdentity || !(form instanceof HTMLFormElement)) return;
    const panel=form.closest(panelSelector);
    if (!panel || panel.getClientRects().length) return;
    try {
      if (form.querySelector('input[autocomplete="username"]:autofill') &&
          form.querySelector('input[autocomplete="current-password"]:autofill')) event.preventDefault();
    } catch { /* Unsupported autofill selectors leave native reset untouched. */ }
  },true);
  let presentationFrame = 0;
  function schedulePresentation() {
    if (!presentationFrame) presentationFrame = requestAnimationFrame(refreshPresentation);
  }
  function positionIcons(panel, state) {
    if (!panel.getClientRects().length) return;
    const box = panel.getBoundingClientRect(), style = getComputedStyle(panel);
    for (const {input, icon} of state.icons) {
      const field = input.getBoundingClientRect();
      icon.style.left = `${field.left-box.left-(parseFloat(style.borderLeftWidth)||0)+panel.scrollLeft+14}px`;
      icon.style.top = `${field.top-box.top-(parseFloat(style.borderTopWidth)||0)+panel.scrollTop+(field.height-18)/2}px`;
    }
  }
  function refreshPresentation() {
    presentationFrame = 0;
    for (const [panel,state] of panels) {
      if (!panel.isConnected) {
        state.observer.disconnect(); panel.removeEventListener('scroll',schedulePresentation);
        panels.delete(panel);
      }
    }
    document.querySelectorAll(panelSelector).forEach(panel => {
      if (!panels.has(panel)) {
        panel.classList.add('admin-access-panel');
        const heading = [...panel.children].find(node => node.matches('.kicker,.eyebrow') && node.textContent.trim()==='ADMINISTRATOR ACCESS');
        if (heading) {
          heading.replaceChildren(); heading.classList.add('admin-access-symbol');
          heading.setAttribute('aria-hidden','true');
        }
        const icons = [];
        for (const [selector,kind] of [['input[autocomplete="username"]','user'],['input[autocomplete="current-password"]','lock']]) {
          const input = panel.querySelector(selector);
          if (!input) continue;
          const icon = document.createElement('span');
          icon.className = `admin-access-field-icon admin-access-${kind}`;
          icon.setAttribute('aria-hidden','true'); panel.append(icon); icons.push({input,icon});
        }
        const observer = new ResizeObserver(schedulePresentation);
        observer.observe(panel); icons.forEach(({input})=>observer.observe(input));
        panel.addEventListener('scroll',schedulePresentation,{passive:true});
        panels.set(panel,{icons,observer});
      }
      positionIcons(panel,panels.get(panel));
    });
  }
  const containsPanel = node => node.nodeType===1 && (node.matches(panelSelector) || node.querySelector(panelSelector));
  new MutationObserver(records => {
    if (records.some(record => record.type==='attributes' || record.target.nodeType===1 && record.target.closest(panelSelector) || [...record.addedNodes,...record.removedNodes].some(containsPanel))) schedulePresentation();
  }).observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['open']});
  window.addEventListener('resize',schedulePresentation);
  document.fonts?.ready.then(schedulePresentation);
  schedulePresentation();
})();
