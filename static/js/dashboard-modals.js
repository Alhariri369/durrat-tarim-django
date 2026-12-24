/**
 * Durrat Tarim — Custom Admin Dashboard Pop-Up Modal Controller
 * Uses native <dialog> + Modern Web Guidance patterns (top-layer transitions,
 * closedby fallback, overscroll containment, and server-rendered AJAX fragments).
 */
(() => {
  'use strict';

  const dialog = document.getElementById('dashboard-modal');
  const modalBody = document.getElementById('dashboard-modal-body');
  if (!(dialog instanceof HTMLDialogElement) || !modalBody) return;

  let activeAbortController = null;
  let supportsDisplayTransition;
  let needsParentReload = false;

  function canTransitionDisplay() {
    if (supportsDisplayTransition !== undefined) return supportsDisplayTransition;
    if (!window.CSS?.supports?.('transition-behavior', 'allow-discrete') || !document.body) {
      return false;
    }
    const probe = document.createElement('div');
    probe.style.cssText = 'transition: display 1s allow-discrete !important; display: block;';
    document.body.appendChild(probe);
    window.getComputedStyle(probe).display;
    probe.style.display = 'none';
    supportsDisplayTransition = window.getComputedStyle(probe).display === 'block';
    probe.remove();
    return supportsDisplayTransition;
  }

  function supportsTopLayerExit() {
    return Boolean(window.CSS?.supports?.('overlay', 'auto') && canTransitionDisplay());
  }

  async function closeModalAnimated(returnValue = '') {
    if (!dialog.open || dialog.hasAttribute('data-closing')) return;
    if (!supportsTopLayerExit()) {
      dialog.setAttribute('data-closing', '');
      const animations = dialog.getAnimations({ subtree: true });
      if (animations.length > 0) {
        await Promise.race([
          Promise.allSettled(animations.map((a) => a.finished)),
          new Promise((resolve) => window.setTimeout(resolve, 400)),
        ]);
      }
      if (!dialog.hasAttribute('data-closing')) return;
      dialog.removeAttribute('data-closing');
    }
    dialog.close(returnValue);
  }

  function showLoadingShell() {
    modalBody.innerHTML = `
      <div class="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
        <span class="inline-block h-8 w-8 animate-spin rounded-full border-2 border-primary border-t-transparent" aria-hidden="true"></span>
        <p class="text-sm font-bold text-secondary/70">جاري تحميل التفاصيل…</p>
      </div>
    `;
  }

  function showErrorShell(message, retryUrl) {
    const safeMsg = message || 'تعذر تحميل النافذة. يرجى المحاولة مرة أخرى.';
    modalBody.innerHTML = `
      <div class="p-6 sm:p-7">
        <div class="mb-4 flex items-center justify-between gap-3 border-b border-secondary/10 pb-4">
          <h1 id="dashboard-modal-title" class="font-display text-xl font-bold text-secondary">تنبيه</h1>
          <button type="button" data-modal-close aria-label="إغلاق" class="atelier-action-btn flex h-10 w-10 cursor-pointer items-center justify-center rounded-xl border border-secondary/12 bg-surface text-secondary/70 hover:border-primary/30 hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
            <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
          </button>
        </div>
        <p class="rounded-xl border border-red-200 bg-red-50 p-4 text-sm font-bold text-red-700" role="alert"></p>
        <div class="mt-5 flex items-center justify-end gap-2.5">
          ${retryUrl ? `<button type="button" data-modal-retry class="atelier-action-btn inline-flex min-h-10 cursor-pointer items-center rounded-xl bg-primary px-4 py-2 text-xs font-bold text-surface hover:bg-primary/90">إعادة المحاولة</button>` : ''}
          <button type="button" data-modal-close class="atelier-action-btn inline-flex min-h-10 cursor-pointer items-center rounded-xl border border-secondary/15 bg-surface px-4 py-2 text-xs font-bold text-secondary hover:bg-background">إغلاق</button>
        </div>
      </div>
    `;
    const alertEl = modalBody.querySelector('[role="alert"]');
    if (alertEl) alertEl.textContent = safeMsg;
    const retryBtn = modalBody.querySelector('[data-modal-retry]');
    if (retryBtn && retryUrl) {
      retryBtn.addEventListener('click', () => openModalFromUrl(retryUrl));
    }
  }

  function applyDialogMeta(mode, size) {
    const dismissMode = mode === 'view' ? 'any' : 'closerequest';
    dialog.setAttribute('closedby', dismissMode);
    dialog.dataset.modalMode = mode || 'form';
    if (size) {
      dialog.setAttribute('data-modal-size', size);
    } else {
      dialog.removeAttribute('data-modal-size');
    }
  }

  function focusInitialControl() {
    const firstInvalid = modalBody.querySelector('[aria-invalid="true"]');
    if (firstInvalid && typeof firstInvalid.focus === 'function') {
      firstInvalid.focus({ preventScroll: false });
      return;
    }
    const autoTarget = modalBody.querySelector('[autofocus]');
    if (autoTarget && typeof autoTarget.focus === 'function') {
      autoTarget.focus();
      return;
    }
    const closeBtn = modalBody.querySelector('[data-modal-close]');
    if (closeBtn && typeof closeBtn.focus === 'function') {
      closeBtn.focus();
    }
  }

  function slugifyLatin(value) {
    return (value || '')
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9\s-]/g, '')
      .replace(/[\s_-]+/g, '-')
      .replace(/^-+|-+$/g, '');
  }

  function hydrateModalContent(root = modalBody) {
    if (!root) return;

    // 1. Auto-slug suggestion on create forms
    const slugSource = root.querySelector('[data-slug-source]');
    const slugTarget = root.querySelector('[data-slug-target]');
    if (slugSource && slugTarget && !slugTarget.value.trim()) {
      let userEdited = false;
      slugTarget.addEventListener('input', () => {
        userEdited = slugTarget.value.trim().length > 0;
      });
      slugSource.addEventListener('input', () => {
        if (!userEdited) {
          slugTarget.value = slugifyLatin(slugSource.value);
        }
      });
    }

    // 2. Featured slide_type switcher (product vs banner)
    const slideRadios = root.querySelectorAll('input[name="slide_type"]');
    if (slideRadios.length) {
      const syncSlideSections = () => {
        const checked = root.querySelector('input[name="slide_type"]:checked');
        const mode = checked ? checked.value : 'product';
        root.querySelectorAll('[data-slide-section]').forEach((section) => {
          const isMatch = section.getAttribute('data-slide-section') === mode;
          section.hidden = !isMatch;
        });
      };
      slideRadios.forEach((radio) => radio.addEventListener('change', syncSlideSections));
      syncSlideSections();
    }

    // 3. Two-way hex color picker sync in Store Settings modal
    root.querySelectorAll('[data-hex-group]').forEach((group) => {
      const textInput = group.querySelector('input[type="text"]');
      const pickerInput = group.querySelector('input[type="color"]');
      const swatch = group.querySelector('[data-hex-swatch]');
      if (!textInput || !pickerInput) return;

      const syncSwatch = (hex) => {
        if (swatch) swatch.style.backgroundColor = hex;
      };

      textInput.addEventListener('input', () => {
        const val = textInput.value.trim();
        if (/^#[0-9a-fA-F]{6}$/.test(val)) {
          pickerInput.value = val.toLowerCase();
          syncSwatch(val.toLowerCase());
        }
      });

      pickerInput.addEventListener('input', () => {
        textInput.value = pickerInput.value;
        syncSwatch(pickerInput.value);
      });
    });

    // 4. Live image upload preview
    root.querySelectorAll('input[type="file"][data-image-input]').forEach((input) => {
      input.addEventListener('change', () => {
        const file = input.files && input.files[0];
        if (!file) return;
        const previewId = input.getAttribute('data-image-input');
        const preview = previewId ? root.querySelector(`[data-image-preview="${previewId}"]`) : null;
        if (!preview) return;
        const reader = new FileReader();
        reader.onload = (e) => {
          if (typeof e.target?.result === 'string') {
            preview.src = e.target.result;
            preview.classList.remove('hidden');
          }
        };
        reader.readAsDataURL(file);
      });
    });

    // 5. Live SAR -> YER conversion preview in Store Settings modal
    const rateInput = root.querySelector('[data-rate-input]');
    const rateSample = root.querySelector('[data-rate-sample]');
    if (rateInput && rateSample) {
      const updateSample = () => {
        const rate = parseFloat(rateInput.value);
        if (!Number.isNaN(rate) && rate > 0) {
          const sampleYer = Math.round(100 * rate).toLocaleString('en-US');
          rateSample.textContent = `100 ر.س ≈ ${sampleYer} ر.ي`;
        }
      };
      rateInput.addEventListener('input', updateSample);
      updateSample();
    }

    // 6. Wire aria-invalid for server-rendered field errors
    root.querySelectorAll('[data-field-group]').forEach((group) => {
      const err = group.querySelector('[data-field-error]');
      const input = group.querySelector('input, textarea, select');
      if (err && input) {
        input.setAttribute('aria-invalid', 'true');
        if (err.id) input.setAttribute('aria-describedby', err.id);
      }
    });
  }

  function showInlineModalNotice(message) {
    if (!message) return;
    const scrollBody = modalBody.querySelector('.overflow-y-auto') || modalBody;
    const existing = scrollBody.querySelector('[data-modal-inline-notice]');
    if (existing) existing.remove();

    const banner = document.createElement('div');
    banner.setAttribute('data-modal-inline-notice', '');
    banner.setAttribute('role', 'status');
    banner.setAttribute('aria-live', 'polite');
    banner.className =
      'rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-800';
    banner.textContent = message;
    scrollBody.prepend(banner);
  }

  function renderModalHtml(html, fallbackMode, fallbackSize) {
    modalBody.innerHTML = html;
    const rootMeta = modalBody.querySelector('[data-modal-meta]');
    if (rootMeta) {
      applyDialogMeta(
        rootMeta.getAttribute('data-modal-mode') || fallbackMode,
        rootMeta.getAttribute('data-modal-size') || fallbackSize
      );
    }
    hydrateModalContent(modalBody);
    focusInitialControl();
  }

  async function openModalFromUrl(url, { mode = 'form', size = '', notice = '' } = {}) {
    if (!url) return;

    if (activeAbortController) {
      activeAbortController.abort();
    }
    activeAbortController = new AbortController();

    applyDialogMeta(mode, size);
    showLoadingShell();

    if (!dialog.open) {
      dialog.removeAttribute('data-closing');
      dialog.showModal();
    }

    try {
      const response = await fetch(url, {
        method: 'GET',
        headers: {
          'X-Requested-With': 'XMLHttpRequest',
          Accept: 'text/html',
        },
        credentials: 'same-origin',
        signal: activeAbortController.signal,
      });

      if (response.redirected && response.url.includes('/login')) {
        window.location.assign(response.url);
        return;
      }

      const html = await response.text();
      if (!response.ok) {
        if ((response.status === 403 || response.status === 422 || response.status === 400) && html.includes('data-modal-meta')) {
          renderModalHtml(html, mode, size);
          return;
        }
        showErrorShell('تعذر تحميل المحتوى المطلوب.', url);
        return;
      }

      renderModalHtml(html, mode, size);
      if (notice) {
        showInlineModalNotice(notice);
      }
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      showErrorShell('تعذر الاتصال بالخادم. تحققي من الاتصال ثم أعيدي المحاولة.', url);
    }
  }

  async function handleModalFormSubmit(form) {
    if (form.dataset.modalSubmitting === 'true') return;
    if (!form.noValidate && typeof form.checkValidity === 'function' && !form.checkValidity()) {
      form.reportValidity();
      return;
    }

    const submitBtn = form.querySelector('button[type="submit"]');
    form.dataset.modalSubmitting = 'true';
    if (submitBtn) {
      const rect = submitBtn.getBoundingClientRect();
      if (rect.width > 0) submitBtn.style.minWidth = `${Math.ceil(rect.width)}px`;
      submitBtn.disabled = true;
      submitBtn.setAttribute('aria-busy', 'true');
      submitBtn.classList.add('opacity-80', 'cursor-wait');
    }

    try {
      const formData = new FormData(form);
      const response = await fetch(form.action, {
        method: 'POST',
        body: formData,
        headers: {
          'X-Requested-With': 'XMLHttpRequest',
          Accept: 'application/json, text/html',
        },
        credentials: 'same-origin',
      });

      const contentType = response.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        const payload = await response.json();
        if (response.ok && payload && payload.ok) {
          if (payload.reload_modal_url) {
            needsParentReload = true;
            await openModalFromUrl(payload.reload_modal_url, {
              mode: payload.reload_modal_mode || 'view',
              size: payload.reload_modal_size || '',
              notice: payload.message || '',
            });
            return;
          }
          needsParentReload = false;
          await closeModalAnimated('submitted');
          if (payload.redirect_url) {
            window.location.assign(payload.redirect_url);
          } else {
            window.location.reload();
          }
          return;
        }
        showErrorShell((payload && payload.message) || 'تعذر حفظ التغييرات.', '');
        return;
      }

      const html = await response.text();
      if (
        response.status === 422 ||
        response.status === 400 ||
        response.status === 403 ||
        response.ok
      ) {
        if (html.includes('data-modal-meta') || response.ok) {
          renderModalHtml(html, 'form', '');
          return;
        }
      }
      showErrorShell('حدث خطأ غير متوقع أثناء الحفظ.', '');
    } catch {
      showErrorShell('تعذر الاتصال بالخادم أثناء الحفظ.', '');
    } finally {
      form.dataset.modalSubmitting = 'false';
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.removeAttribute('aria-busy');
        submitBtn.classList.remove('opacity-80', 'cursor-wait');
      }
    }
  }

  // Hydrate standalone modal pages (direct URL / non-AJAX progressive enhancement)
  const standaloneRoot = document.querySelector('[data-modal-standalone]');
  if (standaloneRoot) {
    hydrateModalContent(standaloneRoot);
  }

  // Click delegation for modal open & close controls
  document.addEventListener('click', (event) => {
    const closeTrigger = event.target.closest('[data-modal-close]');
    if (closeTrigger) {
      if (dialog.contains(closeTrigger)) {
        event.preventDefault();
        closeModalAnimated('cancel');
        return;
      }
      const standalone = closeTrigger.closest('[data-modal-standalone]');
      if (standalone) {
        event.preventDefault();
        const backUrl = standalone.getAttribute('data-back-url');
        if (backUrl) {
          window.location.assign(backUrl);
        } else {
          window.history.back();
        }
        return;
      }
    }

    const openTrigger = event.target.closest('[data-modal-url]');
    if (!openTrigger) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

    event.preventDefault();
    const url = openTrigger.getAttribute('data-modal-url') || openTrigger.getAttribute('href');
    const mode = openTrigger.getAttribute('data-modal-mode') || 'form';
    const size = openTrigger.getAttribute('data-modal-size') || '';
    openModalFromUrl(url, { mode, size });
  });

  // Form submission inside modal
  dialog.addEventListener('submit', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.method.toLowerCase() === 'dialog') return;
    if (!form.hasAttribute('data-modal-form')) return;

    event.preventDefault();
    handleModalFormSubmit(form);
  });

  // Intercept native cancel (Esc / closedby light dismiss) to animate exit when needed
  dialog.addEventListener('cancel', (event) => {
    if (!supportsTopLayerExit()) {
      event.preventDefault();
      closeModalAnimated('cancel');
    }
  });

  // Reset returnValue on close & sync underlying page if in-modal sub-actions mutated state
  dialog.addEventListener('close', () => {
    dialog.returnValue = '';
    dialog.removeAttribute('data-closing');
    if (needsParentReload) {
      needsParentReload = false;
      window.location.reload();
    }
  });

  // Fallback for browsers without native <dialog closedby="any"> support (e.g., Safari)
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    const isOutside = (event) => {
      const rect = dialog.getBoundingClientRect();
      return (
        event.clientX < rect.left ||
        event.clientX > rect.right ||
        event.clientY < rect.top ||
        event.clientY > rect.bottom
      );
    };

    let pressedOutside = false;
    dialog.addEventListener('pointerdown', (event) => {
      pressedOutside = dialog.getAttribute('closedby') === 'any' && isOutside(event);
    });
    dialog.addEventListener('pointerup', (event) => {
      if (pressedOutside && dialog.getAttribute('closedby') === 'any' && isOutside(event)) {
        closeModalAnimated('backdrop');
      }
      pressedOutside = false;
    });
  }
})();
