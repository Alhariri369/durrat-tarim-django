/**
 * Durrat Tarim – Editorial UI Interactions & Accessibility Helpers
 */
(() => {
  'use strict';

  const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  /* ============================================================
     Scroll Reveal (Intersection Observer)
     ============================================================ */
  function initScrollReveal() {
    const items = Array.from(document.querySelectorAll('.reveal'));
    if (!items.length) return;

    if (prefersReducedMotion.matches || !('IntersectionObserver' in window)) {
      items.forEach(el => el.classList.add('revealed'));
      return;
    }

    const viewportLimit = window.innerHeight * 0.95;
    const belowFold = [];
    items.forEach(el => {
      if (el.getBoundingClientRect().top <= viewportLimit) {
        el.classList.add('revealed');
      } else {
        belowFold.push(el);
      }
    });

    if (!belowFold.length) return;

    document.documentElement.classList.add('js-reveal');

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach(entry => {
          if (entry.isIntersecting) {
            entry.target.classList.add('revealed');
            observer.unobserve(entry.target);
          }
        });
      },
      {
        threshold: 0.08,
        rootMargin: '0px 0px -24px 0px',
      }
    );

    belowFold.forEach(el => observer.observe(el));
  }

  /* ============================================================
     Active Nav Link Highlight (Longest-Prefix Match per <nav>)
     ============================================================ */
  function normalizePath(path) {
    if (!path) return '/';
    const cleaned = path.startsWith('/') ? path : `/${path}`;
    return cleaned.endsWith('/') ? cleaned : `${cleaned}/`;
  }

  function highlightActiveNav() {
    const currentPath = normalizePath(window.location.pathname);
    const groups = new Map();

    document.querySelectorAll('[data-nav-link]').forEach(link => {
      const container = link.closest('nav') || document;
      if (!groups.has(container)) {
        groups.set(container, []);
      }
      groups.get(container).push(link);
    });

    groups.forEach(links => {
      let bestLink = null;
      let bestHref = '';

      links.forEach(link => {
        const rawHref = link.getAttribute('href');
        if (!rawHref || rawHref.startsWith('#')) return;

        let linkUrl;
        try {
          linkUrl = new URL(rawHref, window.location.origin);
        } catch {
          return;
        }
        if (linkUrl.origin !== window.location.origin) return;

        const normalizedHref = normalizePath(linkUrl.pathname);
        const isExact = normalizedHref === currentPath;
        const isPrefix = normalizedHref !== '/' && currentPath.startsWith(normalizedHref);

        if ((isExact || isPrefix) && normalizedHref.length > bestHref.length) {
          bestLink = link;
          bestHref = normalizedHref;
        }
      });

      if (!bestLink) return;

      bestLink.classList.add('text-primary', 'bg-primary/8');
      bestLink.classList.remove('text-secondary/80');
      bestLink.setAttribute('aria-current', 'page');

      if (bestHref === currentPath) {
        bestLink.classList.add('pointer-events-none', 'cursor-default');
        bestLink.setAttribute('aria-disabled', 'true');
        bestLink.setAttribute('tabindex', '-1');
        bestLink.addEventListener('click', (e) => {
          e.preventDefault();
        });
      }
    });
  }

  /* ============================================================
     Auto-Fit Header Search Input Font Size
     ============================================================ */
  function initAutoFitSearch() {
    const inputs = Array.from(document.querySelectorAll('[data-autofit-search]'));
    if (!inputs.length) return;

    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const MIN_FONT_SIZE = 10.5;
    const MAX_FONT_SIZE = 14;

    const fitInput = (input) => {
      if (!input.clientWidth) return;

      const style = window.getComputedStyle(input);
      const paddingLeft = parseFloat(style.paddingLeft) || 0;
      const paddingRight = parseFloat(style.paddingRight) || 0;
      const usableWidth = input.clientWidth - paddingLeft - paddingRight - 4;
      if (usableWidth <= 0) return;

      const text = input.value || input.placeholder || '';
      if (!text) {
        input.style.fontSize = `${MAX_FONT_SIZE}px`;
        return;
      }

      const measureAt = (size) => {
        ctx.font = `${style.fontStyle} ${style.fontWeight} ${size}px ${style.fontFamily}`;
        return ctx.measureText(text).width;
      };

      let nextSize = MAX_FONT_SIZE;
      if (measureAt(MAX_FONT_SIZE) > usableWidth) {
        let low = MIN_FONT_SIZE;
        let high = MAX_FONT_SIZE;
        while (high - low > 0.1) {
          const mid = (low + high) / 2;
          if (measureAt(mid) <= usableWidth) {
            low = mid;
          } else {
            high = mid;
          }
        }
        nextSize = Math.max(MIN_FONT_SIZE, Math.floor(low * 4) / 4);
      }

      input.style.fontSize = `${nextSize}px`;
    };

    const fitAll = () => {
      inputs.forEach(fitInput);
    };

    fitAll();
    inputs.forEach(input => {
      input.addEventListener('input', () => fitInput(input));
    });
    window.addEventListener('resize', fitAll, { passive: true });

    if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === 'function') {
      document.fonts.ready.then(fitAll);
    }

    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(entries => {
        entries.forEach(entry => fitInput(entry.target));
      });
      inputs.forEach(input => observer.observe(input));
    }
  }

  /* ============================================================
     WhatsApp Floating Concierge Button
     ============================================================ */
  function initWhatsAppFloat() {
    const btn = document.querySelector('[data-whatsapp-float]');
    if (!btn) return;

    const syncVisibility = () => {
      if (window.scrollY > 280) {
        btn.classList.remove('translate-y-20', 'opacity-0', 'pointer-events-none');
        btn.classList.add('translate-y-0', 'opacity-100');
      } else {
        btn.classList.add('translate-y-20', 'opacity-0', 'pointer-events-none');
        btn.classList.remove('translate-y-0', 'opacity-100');
      }
    };

    syncVisibility();
    window.addEventListener('scroll', syncVisibility, { passive: true });
  }

  /* ============================================================
     Mobile Menu Drawer (with Escape & Icon State)
     ============================================================ */
  function initMobileMenu() {
    const toggle = document.querySelector('[data-mobile-toggle]');
    const menu = document.querySelector('[data-mobile-menu]');
    if (!toggle || !menu) return;

    const openIcon = toggle.querySelector('[data-icon-open]');
    const closeIcon = toggle.querySelector('[data-icon-close]');

    const setMenuOpen = (open, restoreFocus = false) => {
      menu.classList.toggle('hidden', !open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'إغلاق القائمة' : 'فتح القائمة');
      document.body.classList.toggle('overflow-hidden', open);
      if (openIcon && closeIcon) {
        openIcon.classList.toggle('hidden', open);
        closeIcon.classList.toggle('hidden', !open);
      }
      if (!open && restoreFocus) {
        toggle.focus();
      }
    };

    toggle.addEventListener('click', () => {
      const isOpen = !menu.classList.contains('hidden');
      setMenuOpen(!isOpen);
    });

    menu.querySelectorAll('a').forEach(link => {
      link.addEventListener('click', () => setMenuOpen(false));
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !menu.classList.contains('hidden')) {
        setMenuOpen(false, true);
      }
    });
  }

  /* ============================================================
     FAQ Accordion
     ============================================================ */
  function initFAQ() {
    const toggles = document.querySelectorAll('[data-faq-toggle]');
    if (!toggles.length) return;

    toggles.forEach(button => {
      button.addEventListener('click', () => {
        const panelId = button.getAttribute('aria-controls');
        const content = panelId ? document.getElementById(panelId) : button.nextElementSibling;
        if (!content) return;

        const isOpen = button.getAttribute('aria-expanded') === 'true';

        toggles.forEach(other => {
          if (other !== button) {
            const otherId = other.getAttribute('aria-controls');
            const otherPanel = otherId ? document.getElementById(otherId) : other.nextElementSibling;
            const otherIcon = other.querySelector('[data-faq-icon]');
            other.setAttribute('aria-expanded', 'false');
            if (otherIcon) otherIcon.classList.remove('rotate-180');
            if (otherPanel) otherPanel.hidden = true;
          }
        });

        button.setAttribute('aria-expanded', String(!isOpen));
        const icon = button.querySelector('[data-faq-icon]');
        if (icon) icon.classList.toggle('rotate-180', !isOpen);
        content.hidden = isOpen;
      });
    });
  }

  /* ============================================================
     Header Elevation on Scroll
     ============================================================ */
  function initHeaderElevation() {
    const header = document.querySelector('[data-header]');
    if (!header) return;

    const update = () => {
      if (window.scrollY > 24) {
        header.classList.add('shadow-sm');
      } else {
        header.classList.remove('shadow-sm');
      }
    };

    update();
    window.addEventListener('scroll', update, { passive: true });
  }

  /* ============================================================
     Form Ergonomics: Error Focus & In-Flight Submit Spinner
     ============================================================ */
  function initFormEnhancements() {
    // 1. Wire aria-invalid / aria-describedby for server-rendered field errors & focus first invalid field
    let firstInvalid = document.querySelector('[aria-invalid="true"]');

    document.querySelectorAll('[data-field-group]').forEach(group => {
      const errorEl = group.querySelector('[data-field-error]');
      const input = group.querySelector('input, textarea, select');
      if (errorEl && input) {
        input.setAttribute('aria-invalid', 'true');
        if (errorEl.id) {
          input.setAttribute('aria-describedby', errorEl.id);
        }
        input.classList.add('border-red-500');
        if (!firstInvalid) {
          firstInvalid = input;
        }
      }
    });

    if (firstInvalid && typeof firstInvalid.focus === 'function') {
      firstInvalid.focus({ preventScroll: false });
    }

    // 2. Prevent double-submit on POST forms while preserving button width & label
    document.querySelectorAll('form[method="post"], form[method="POST"]').forEach(form => {
      if (form.hasAttribute('data-favorite-form')) return;
      form.addEventListener('submit', (event) => {
        if (form.dataset.submitting === 'true') {
          event.preventDefault();
          return;
        }
        if (typeof form.checkValidity === 'function' && !form.checkValidity()) {
          return;
        }

        const submitBtn = form.querySelector('button[type="submit"]');
        if (!submitBtn) return;

        form.dataset.submitting = 'true';
        const rect = submitBtn.getBoundingClientRect();
        if (rect.width > 0) {
          submitBtn.style.minWidth = `${Math.ceil(rect.width)}px`;
        }
        submitBtn.disabled = true;
        submitBtn.setAttribute('aria-busy', 'true');
        submitBtn.classList.add('opacity-80', 'cursor-wait');

        if (!submitBtn.hasAttribute('data-icon-only') && !submitBtn.querySelector('[data-submit-spinner]')) {
          const spinner = document.createElement('span');
          spinner.setAttribute('data-submit-spinner', '');
          spinner.setAttribute('aria-hidden', 'true');
          spinner.className = 'ms-2 inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent align-middle';
          submitBtn.appendChild(spinner);
        }
      });
    });
  }

  /* ============================================================
     Async Favorite Toggle (Optimistic UI + Heart Animation)
     ============================================================ */
  function initFavoriteForms() {
    const forms = document.querySelectorAll('form[data-favorite-form]');
    if (!forms.length) return;

    const inFlight = new Set();

    const ICON_ACTIVE = ['border-rose-300', 'bg-rose-50/95', 'text-rose-600', 'hover:bg-rose-100'];
    const ICON_IDLE = [
      'border-secondary/12',
      'bg-surface/92',
      'text-secondary/70',
      'hover:border-rose-300',
      'hover:bg-rose-50',
      'hover:text-rose-600',
    ];
    const FULL_ACTIVE = ['border-rose-300', 'bg-rose-50', 'text-rose-700', 'hover:bg-rose-100'];
    const FULL_IDLE = [
      'border-secondary/15',
      'bg-surface',
      'text-secondary/80',
      'hover:border-rose-300',
      'hover:bg-rose-50',
      'hover:text-rose-700',
    ];

    function showTransientToast(message, isError = false) {
      let container = document.querySelector('[data-dynamic-toast-stack]');
      if (!container) {
        container = document.createElement('div');
        container.setAttribute('data-dynamic-toast-stack', '');
        container.setAttribute('aria-live', 'polite');
        container.className =
          'pointer-events-none fixed top-22 left-1/2 z-60 w-[92%] max-w-lg -translate-x-1/2 space-y-2';
        document.body.appendChild(container);
      }
      const toast = document.createElement('div');
      toast.setAttribute('role', 'alert');
      toast.className = isError
        ? 'toast-animate pointer-events-auto rounded-xl border border-secondary/10 border-s-4 border-s-red-600 bg-surface p-4 text-sm font-bold text-red-700 shadow-lg'
        : 'toast-animate pointer-events-auto rounded-xl border border-secondary/10 border-s-4 border-s-emerald-600 bg-surface p-4 text-sm font-bold text-emerald-800 shadow-lg';
      toast.textContent = message;
      container.appendChild(toast);
      window.setTimeout(() => toast.remove(), 4500);
    }

    function triggerAnimation(btn, icon, isFav) {
      if (prefersReducedMotion.matches) return;
      if (icon) {
        icon.classList.remove('fav-pop');
        void icon.offsetWidth;
        icon.classList.add('fav-pop');
        icon.addEventListener('animationend', () => icon.classList.remove('fav-pop'), { once: true });
      }
      if (btn && isFav) {
        btn.classList.remove('fav-burst');
        void btn.offsetWidth;
        btn.classList.add('fav-burst');
        window.setTimeout(() => btn.classList.remove('fav-burst'), 450);
      }
    }

    function applyFavoriteState(form, isFav, animate = false) {
      const btn = form.querySelector('button[type="submit"]');
      const icon = form.querySelector('[data-fav-icon]');
      const label = form.querySelector('[data-fav-label]');
      const variant = form.dataset.variant === 'icon' ? 'icon' : 'full';
      const productName = form.dataset.productName || '';

      form.dataset.isFavorite = String(isFav);
      form.action = isFav ? form.dataset.removeUrl : form.dataset.addUrl;

      if (btn) {
        btn.setAttribute('aria-pressed', String(isFav));
        if (variant === 'icon') {
          btn.setAttribute(
            'aria-label',
            isFav ? `إزالة ${productName} من المفضلة` : `إضافة ${productName} إلى المفضلة`
          );
          btn.classList.remove(...(isFav ? ICON_IDLE : ICON_ACTIVE));
          btn.classList.add(...(isFav ? ICON_ACTIVE : ICON_IDLE));
        } else {
          btn.classList.remove(...(isFav ? FULL_IDLE : FULL_ACTIVE));
          btn.classList.add(...(isFav ? FULL_ACTIVE : FULL_IDLE));
        }
      }

      if (icon) {
        icon.setAttribute('fill', isFav ? 'currentColor' : 'none');
        icon.setAttribute('stroke', isFav ? 'none' : 'currentColor');
        if (variant === 'full') {
          icon.classList.toggle('text-rose-600', isFav);
        }
      }

      if (label) {
        label.textContent = isFav ? 'إزالة من المفضلة' : 'إضافة إلى المفضلة';
      }

      if (animate) {
        triggerAnimation(btn, icon, isFav);
      }
    }

    function syncProductForms(productId, isFav, animate = false) {
      document
        .querySelectorAll(`form[data-favorite-form][data-product-id="${productId}"]`)
        .forEach(matchingForm => applyFavoriteState(matchingForm, isFav, animate));
    }

    document.addEventListener('submit', async (event) => {
      const form = event.target;
      if (!(form instanceof HTMLFormElement) || !form.hasAttribute('data-favorite-form')) {
        return;
      }

      event.preventDefault();
      const productId = form.dataset.productId;
      if (!productId || inFlight.has(productId)) return;

      const prevFav = form.dataset.isFavorite === 'true';
      const nextFav = !prevFav;
      const targetUrl = form.action;
      const formData = new FormData(form);

      inFlight.add(productId);
      syncProductForms(productId, nextFav, true);

      try {
        const response = await fetch(targetUrl, {
          method: 'POST',
          body: formData,
          headers: {
            'X-Requested-With': 'XMLHttpRequest',
            Accept: 'application/json',
          },
          credentials: 'same-origin',
        });

        let payload = null;
        try {
          payload = await response.json();
        } catch {
          payload = null;
        }

        if (response.status === 401 || response.status === 403) {
          syncProductForms(productId, prevFav, false);
          if (payload && payload.redirect_url) {
            window.location.assign(payload.redirect_url);
            return;
          }
          showTransientToast(
            (payload && payload.message) || 'يرجى تسجيل الدخول لاستخدام المفضلة.',
            true
          );
          return;
        }

        if (!response.ok || !payload || payload.ok !== true) {
          syncProductForms(productId, prevFav, false);
          showTransientToast('تعذر تحديث المفضلة، يرجى المحاولة مرة أخرى.', true);
          return;
        }

        syncProductForms(productId, Boolean(payload.is_favorite), false);
      } catch {
        syncProductForms(productId, prevFav, false);
        showTransientToast('تعذر الاتصال بالخادم، يرجى المحاولة مرة أخرى.', true);
      } finally {
        inFlight.delete(productId);
      }
    });
  }

  function init() {
    initScrollReveal();
    highlightActiveNav();
    initAutoFitSearch();
    initWhatsAppFloat();
    initMobileMenu();
    initFAQ();
    initHeaderElevation();
    initFormEnhancements();
    initFavoriteForms();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
