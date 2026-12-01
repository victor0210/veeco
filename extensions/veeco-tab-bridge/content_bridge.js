'use strict';

(() => {
  const txt = (document.body && document.body.innerText ? document.body.innerText : '').replace(/\s+/g, ' ').trim();
  let framework = '';
  if (document.querySelector('[data-reactroot], #__next')) framework = 'React / Next.js';
  else if (document.querySelector('[data-v-app], #app')) framework = 'Vue';
  return {
    text_excerpt: txt.slice(0, 3600),
    dom_nodes: document.querySelectorAll('*').length,
    framework_hint: framework,
    console_errors: []
  };
})();
