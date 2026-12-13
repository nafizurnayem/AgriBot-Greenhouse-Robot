// Touch feedback shared by the app and the farm report: a short ripple where a button is pressed.
// Drive-pad buttons and STOP are left out so nothing is added to safety-critical controls.
(function () {
  'use strict';
  const TARGETS = '.btn, .icon-btn, .filters button, .tabbar a, .nav a, .top-link, .lang-btn, .f-stat, .gear';
  const still = window.matchMedia('(prefers-reduced-motion: reduce)');
  document.addEventListener('pointerdown', event => {
    if (still.matches || event.button > 0) return;
    const el = event.target.closest(TARGETS);
    if (!el || el.disabled || el.closest('.pad, .estop')) return;
    const box = el.getBoundingClientRect();
    const size = Math.max(box.width, box.height) * 2.2;
    const dot = document.createElement('span');
    dot.className = 'ripple';
    dot.setAttribute('aria-hidden', 'true');
    dot.style.width = dot.style.height = size + 'px';
    dot.style.left = (event.clientX - box.left - size / 2) + 'px';
    dot.style.top = (event.clientY - box.top - size / 2) + 'px';
    el.appendChild(dot);
    const done = () => dot.remove();
    dot.addEventListener('animationend', done);
    setTimeout(done, 900);
  }, {passive: true});
})();
