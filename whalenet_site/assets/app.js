/* WhaleNet website interactions */
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

function applyTheme(mode) {
  document.documentElement.dataset.mode = mode;
  localStorage.setItem('whalenet-theme', mode);
  const btn = $('#theme-toggle');
  if (btn) btn.textContent = mode === 'dark' ? '☀' : '☾';
}

applyTheme(localStorage.getItem('whalenet-theme') || 'dark');

$('#theme-toggle')?.addEventListener('click', () => {
  applyTheme(document.documentElement.dataset.mode === 'dark' ? 'light' : 'dark');
});

// active nav based on scroll
const sections = $$('section[id]');
const navLinks = $$('.nav-links a');
function updateNav() {
  let current = '';
  sections.forEach(s => {
    if (window.scrollY >= s.offsetTop - 120) current = s.id;
  });
  navLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + current));
}
window.addEventListener('scroll', updateNav, { passive: true });
updateNav();

// FAQ accordion
$$('.faq-q').forEach(q => q.addEventListener('click', () => {
  const item = q.parentElement;
  const answer = item.querySelector('.faq-a');
  const open = item.classList.contains('open');
  $$('.faq-item').forEach(i => { i.classList.remove('open'); i.querySelector('.faq-a')?.classList.add('hidden'); });
  if (!open) { item.classList.add('open'); answer.classList.remove('hidden'); }
}));

// copy buttons
$$('[data-copy]').forEach(btn => btn.addEventListener('click', async () => {
  const text = btn.dataset.copy;
  try { await navigator.clipboard.writeText(text); btn.textContent = '已复制'; }
  catch (_) { btn.textContent = '复制失败'; }
  setTimeout(() => { btn.textContent = '复制'; }, 1600);
}));

// mobile nav toggle
$('#nav-toggle')?.addEventListener('click', () => {
  $('.nav-links')?.classList.toggle('show');
});

/* ---------------- motion layer ---------------- */
const progress = document.createElement('div');
progress.className = 'scroll-progress';
document.body.prepend(progress);

// reveal on scroll
const revealTargets = document.querySelectorAll(
  '.section .container > *, .card, .step, .faq-item, .table-wrap, .gallery img'
);
revealTargets.forEach((el, i) => {
  if (el.closest('.hero')) return;
  el.classList.add('reveal');
  if (i % 3 === 1) el.classList.add('d1');
  if (i % 3 === 2) el.classList.add('d2');
});
const observer = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      entry.target.classList.add('in');
      observer.unobserve(entry.target);
    }
  });
}, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
revealTargets.forEach(el => { if (!el.closest('.hero')) observer.observe(el); });

// scroll progress + nav shrink + parallax
const galleryImg = $('.gallery img');
let ticking = false;
function onScrollFrame() {
  const y = window.scrollY || 0;
  const max = document.documentElement.scrollHeight - window.innerHeight;
  progress.style.width = (max > 0 ? (y / max) * 100 : 0) + '%';
  $('.nav')?.classList.toggle('scrolled', y > 24);
  if (galleryImg) {
    const rect = galleryImg.parentElement.getBoundingClientRect();
    const offset = Math.max(-18, Math.min(18, (rect.top - window.innerHeight / 2) * -0.035));
    galleryImg.style.transform = `translateY(${offset}px)`;
  }
  ticking = false;
}
window.addEventListener('scroll', () => {
  if (!ticking) { requestAnimationFrame(onScrollFrame); ticking = true; }
}, { passive: true });
onScrollFrame();

// product mockup tilt
const mock = $('.mockup');
mock?.addEventListener('mousemove', e => {
  const r = mock.getBoundingClientRect();
  const nx = (e.clientX - r.left) / r.width - 0.5;
  const ny = (e.clientY - r.top) / r.height - 0.5;
  mock.style.setProperty('--ry', (nx * 7).toFixed(2) + 'deg');
  mock.style.setProperty('--rx', (-ny * 7).toFixed(2) + 'deg');
});
mock?.addEventListener('mouseleave', () => {
  mock.style.setProperty('--ry', '0deg');
  mock.style.setProperty('--rx', '0deg');
});
