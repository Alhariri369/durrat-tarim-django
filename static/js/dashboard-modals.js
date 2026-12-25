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
  const activePreviewUrls = new Set();

  function revokePreviewUrls(urls = activePreviewUrls) {
    urls.forEach((url) => {
      try {
        URL.revokeObjectURL(url);
      } catch {
        // Ignore already-revoked object URLs.
      }
      activePreviewUrls.delete(url);
    });
  }

  function formatFileSize(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return '';
    if (bytes >= 1024 * 1024) {
      return `${(bytes / (1024 * 1024)).toFixed(1)} م.ب`;
    }
    return `${Math.max(1, Math.round(bytes / 1024))} ك.ب`;
  }

  function arabicPendingCountLabel(count) {
    if (count === 1) return 'تم اختيار صورة واحدة للرفع';
    if (count === 2) return 'تم اختيار صورتين للرفع';
    if (count >= 3 && count <= 10) return `تم اختيار ${count} صور للرفع`;
    return `تم اختيار ${count} صورة للرفع`;
  }

  function arabicDeleteCountLabel(count) {
    if (count === 1) return 'سيتم حذف صورة واحدة عند الحفظ';
    if (count === 2) return 'سيتم حذف صورتين عند الحفظ';
    if (count >= 3 && count <= 10) return `سيتم حذف ${count} صور عند الحفظ`;
    return `سيتم حذف ${count} صورة عند الحفظ`;
  }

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
    revokePreviewUrls();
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

    // 4. Live image upload preview (+ instant site-image dimension & orientation guardrails)
    root.querySelectorAll('input[type="file"][data-image-input]').forEach((input) => {
      input.addEventListener('change', () => {
        const file = input.files && input.files[0];
        const previewId = input.getAttribute('data-image-input');
        const feedback = previewId
          ? root.querySelector(`[data-site-image-feedback="${previewId}"]`)
          : null;
        if (!file) {
          if (feedback) {
            feedback.textContent = '';
            feedback.classList.add('hidden');
          }
          return;
        }
        const clearCheckbox = previewId
          ? root.querySelector(`[data-clear-site-image="${previewId}"]`)
          : null;
        if (clearCheckbox) clearCheckbox.checked = false;

        const preview = previewId ? root.querySelector(`[data-image-preview="${previewId}"]`) : null;
        if (preview) {
          const reader = new FileReader();
          reader.onload = (e) => {
            if (typeof e.target?.result === 'string') {
              preview.src = e.target.result;
              preview.classList.remove('hidden');
            }
          };
          reader.readAsDataURL(file);
        }

        const minW = parseInt(input.getAttribute('data-min-w') || '', 10);
        if (!feedback || Number.isNaN(minW)) return;

        const minH = parseInt(input.getAttribute('data-min-h') || '0', 10);
        const maxW = parseInt(input.getAttribute('data-max-w') || '4096', 10);
        const maxH = parseInt(input.getAttribute('data-max-h') || '4096', 10);
        const minRatio = parseFloat(input.getAttribute('data-min-ratio') || '0');
        const maxRatio = parseFloat(input.getAttribute('data-max-ratio') || '100');
        const maxBytes = parseInt(input.getAttribute('data-max-bytes') || '0', 10);
        const recommended = input.getAttribute('data-recommended') || '';
        const aspectLabel = input.getAttribute('data-aspect-label') || '';
        const siteField = input.getAttribute('data-site-field') || '';

        const setFeedback = (ok, text) => {
          feedback.textContent = text;
          feedback.className = ok
            ? 'rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800'
            : 'rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-bold text-red-700';
        };

        if (maxBytes > 0 && file.size > maxBytes) {
          const actualMb = (file.size / (1024 * 1024)).toFixed(1);
          const limitMb = (maxBytes / (1024 * 1024)).toFixed(maxBytes % (1024 * 1024) === 0 ? 0 : 1);
          setFeedback(false, `حجم الملف كبير جداً (${actualMb} م.ب). الحد الأقصى هو ${limitMb} م.ب.`);
          return;
        }

        const objectUrl = URL.createObjectURL(file);
        const probe = new Image();
        probe.onload = () => {
          const w = probe.naturalWidth;
          const h = probe.naturalHeight;
          URL.revokeObjectURL(objectUrl);

          if (w < minW || h < minH) {
            setFeedback(
              false,
              `دقة الصورة منخفضة جداً (${w}×${h} بكسل). الحد الأدنى ${minW}×${minH} (الموصى به: ${recommended}).`
            );
            return;
          }
          if (w > maxW || h > maxH) {
            setFeedback(
              false,
              `أبعاد الصورة كبيرة جداً (${w}×${h} بكسل). الحد الأقصى ${maxW}×${maxH} بكسل.`
            );
            return;
          }
          const ratio = w / h;
          if (ratio < minRatio || ratio > maxRatio) {
            if (siteField === 'site_favicon') {
              setFeedback(false, `الأيقونة غير مربعة (${w}×${h} بكسل). يجب أن يكون الطول مساوياً للعرض.`);
              return;
            }
            if (siteField === 'hero_background' && ratio < minRatio) {
              setFeedback(false, `هذه الصورة عمودية (${w}×${h})؛ هذا الموضع يتطلب صورة أفقية عريضة (${recommended}).`);
              return;
            }
            if (siteField === 'og_default_image' && ratio < minRatio) {
              setFeedback(false, `هذه الصورة عمودية (${w}×${h})؛ صورة مشاركة الروابط يجب أن تكون أفقية (${recommended}).`);
              return;
            }
            if (siteField === 'hero_showcase' && ratio > maxRatio) {
              setFeedback(false, `هذه الصورة عريضة جداً (${w}×${h})؛ صورة العرض الجانبية يجب أن تكون عمودية (${recommended}).`);
              return;
            }
            setFeedback(
              false,
              `نسبة أبعاد الصورة (${w}×${h}) غير مناسبة. المطلوب: ${aspectLabel} (${recommended}).`
            );
            return;
          }
          setFeedback(true, `مقاس ممتاز: ${w}×${h} بكسل — مناسب تماماً لهذا الموضع.`);
        };
        probe.onerror = () => {
          URL.revokeObjectURL(objectUrl);
          setFeedback(false, 'تعذر قراءة الصورة. تأكدي من أن الملف صورة صالحة وغير تالف.');
        };
        probe.src = objectUrl;
      });
    });

    // 4b. Multi-file gallery upload with live multi-thumbnail preview & DataTransfer sync
    root.querySelectorAll('[data-gallery-upload]').forEach((container) => {
      const input = container.querySelector('input[type="file"][data-gallery-input]');
      const previewGrid = container.querySelector('[data-gallery-preview-grid]');
      const pendingHeader = container.querySelector('[data-gallery-pending-header]');
      const pendingCount = container.querySelector('[data-gallery-pending-count]');
      const clearBtn = container.querySelector('[data-gallery-clear]');
      if (!input || !previewGrid) return;

      let selectedFiles = [];
      let localUrls = [];

      const syncInputFiles = () => {
        if (typeof DataTransfer === 'undefined') return;
        const dt = new DataTransfer();
        selectedFiles.forEach((file) => dt.items.add(file));
        input.files = dt.files;
      };

      const renderPreviews = () => {
        revokePreviewUrls(localUrls);
        localUrls = [];
        previewGrid.replaceChildren();

        const hasFiles = selectedFiles.length > 0;
        previewGrid.classList.toggle('hidden', !hasFiles);
        previewGrid.classList.toggle('grid', hasFiles);
        if (pendingHeader) {
          pendingHeader.classList.toggle('hidden', !hasFiles);
          pendingHeader.classList.toggle('flex', hasFiles);
        }
        if (pendingCount) {
          pendingCount.textContent = hasFiles ? arabicPendingCountLabel(selectedFiles.length) : '';
        }
        if (!hasFiles) return;

        selectedFiles.forEach((file, index) => {
          const objectUrl = URL.createObjectURL(file);
          localUrls.push(objectUrl);
          activePreviewUrls.add(objectUrl);

          const card = document.createElement('div');
          card.className =
            'atelier-hover relative flex flex-col overflow-hidden rounded-xl border border-primary/25 bg-surface';

          const media = document.createElement('div');
          media.className = 'atelier-thumb-hover relative aspect-[3/4] bg-background';

          const img = document.createElement('img');
          img.src = objectUrl;
          img.alt = file.name || `صورة جديدة ${index + 1}`;
          img.className = 'h-full w-full object-cover';
          media.appendChild(img);

          const badge = document.createElement('span');
          badge.className =
            'absolute start-2 top-2 inline-flex items-center rounded-md bg-primary/90 px-1.5 py-0.5 text-[10px] font-bold text-surface tabular-nums';
          badge.textContent = `جديدة #${index + 1}`;
          media.appendChild(badge);

          const footer = document.createElement('div');
          footer.className =
            'flex items-center justify-between gap-1.5 border-t border-secondary/8 bg-surface px-2 py-1.5';

          const meta = document.createElement('div');
          meta.className = 'min-w-0';

          const nameEl = document.createElement('p');
          nameEl.className = 'truncate text-[10px] font-bold text-secondary/80';
          nameEl.setAttribute('dir', 'ltr');
          nameEl.title = file.name;
          nameEl.textContent = file.name;
          meta.appendChild(nameEl);

          const sizeText = formatFileSize(file.size);
          if (sizeText) {
            const sizeEl = document.createElement('p');
            sizeEl.className = 'text-[10px] text-secondary/60 tabular-nums';
            sizeEl.textContent = sizeText;
            meta.appendChild(sizeEl);
          }

          const removeBtn = document.createElement('button');
          removeBtn.type = 'button';
          removeBtn.setAttribute('aria-label', `إزالة الصورة ${file.name}`);
          removeBtn.className =
            'atelier-action-btn inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-red-200 bg-red-50 text-red-700 hover:bg-red-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500';
          removeBtn.innerHTML =
            '<svg xmlns="http://www.w3.org/2000/svg" class="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>';
          removeBtn.addEventListener('click', () => {
            selectedFiles = selectedFiles.filter((_, idx) => idx !== index);
            syncInputFiles();
            renderPreviews();
          });

          footer.appendChild(meta);
          footer.appendChild(removeBtn);

          card.appendChild(media);
          card.appendChild(footer);
          previewGrid.appendChild(card);
        });
      };

      input.addEventListener('change', () => {
        const incoming = Array.from(input.files || []);
        if (!incoming.length) {
          syncInputFiles();
          return;
        }
        const seenKeys = new Set(
          selectedFiles.map((f) => `${f.name}:${f.size}:${f.lastModified}`)
        );
        incoming.forEach((file) => {
          const key = `${file.name}:${file.size}:${file.lastModified}`;
          if (!seenKeys.has(key)) {
            seenKeys.add(key);
            selectedFiles.push(file);
          }
        });
        syncInputFiles();
        renderPreviews();
      });

      if (clearBtn) {
        clearBtn.addEventListener('click', () => {
          selectedFiles = [];
          syncInputFiles();
          renderPreviews();
        });
      }
    });

    // 4c. Existing gallery image delete toggles in Edit Product modal
    const existingCards = root.querySelectorAll('[data-gallery-existing-card]');
    if (existingCards.length) {
      const deleteSummary = root.querySelector('[data-gallery-delete-summary]');
      const syncExistingCards = () => {
        let markedCount = 0;
        existingCards.forEach((card) => {
          const toggle = card.querySelector('[data-gallery-delete-toggle]');
          if (!toggle) return;
          const isMarked = toggle.checked;
          if (isMarked) markedCount += 1;

          card.classList.toggle('border-red-300', isMarked);
          card.classList.toggle('bg-red-50/75', isMarked);
          card.classList.toggle('ring-1', isMarked);
          card.classList.toggle('ring-red-200', isMarked);
          card.classList.toggle('border-secondary/10', !isMarked);
          card.classList.toggle('bg-surface', !isMarked);

          const media = card.querySelector('[data-gallery-existing-media]');
          if (media) {
            media.classList.toggle('opacity-45', isMarked);
            media.classList.toggle('grayscale', isMarked);
          }

          const badge = card.querySelector('[data-gallery-delete-badge]');
          if (badge) {
            badge.classList.toggle('hidden', !isMarked);
            badge.classList.toggle('inline-flex', isMarked);
          }

          const btn = card.querySelector('[data-gallery-delete-btn]');
          if (btn) {
            btn.classList.toggle('border-red-300', isMarked);
            btn.classList.toggle('bg-red-600', isMarked);
            btn.classList.toggle('text-surface', isMarked);
            btn.classList.toggle('hover:bg-red-700', isMarked);
            btn.classList.toggle('border-red-200', !isMarked);
            btn.classList.toggle('bg-red-50', !isMarked);
            btn.classList.toggle('text-red-700', !isMarked);
            btn.classList.toggle('hover:bg-red-100', !isMarked);
          }

          const labelEl = card.querySelector('[data-gallery-delete-label]');
          if (labelEl) {
            labelEl.textContent = isMarked ? 'تراجع عن الحذف' : 'حذف';
          }

          card.querySelectorAll('[data-gallery-meta-input]').forEach((metaInput) => {
            metaInput.disabled = isMarked;
            metaInput.classList.toggle('opacity-50', isMarked);
          });
        });

        if (deleteSummary) {
          deleteSummary.classList.toggle('hidden', markedCount === 0);
          deleteSummary.classList.toggle('inline-flex', markedCount > 0);
          deleteSummary.textContent = markedCount > 0 ? arabicDeleteCountLabel(markedCount) : '';
        }
      };

      existingCards.forEach((card) => {
        const toggle = card.querySelector('[data-gallery-delete-toggle]');
        if (toggle) toggle.addEventListener('change', syncExistingCards);
      });
      syncExistingCards();
    }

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
      const input =
        group.querySelector('[data-gallery-input]') ||
        group.querySelector('input, textarea, select');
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
    revokePreviewUrls();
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

  async function openModalFromUrl(url, { mode = 'form', size = '', notice = '', scrollTo = '' } = {}) {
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
      if (scrollTo) {
        const target = modalBody.querySelector(scrollTo);
        if (target && typeof target.scrollIntoView === 'function') {
          const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
          target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
        }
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
    const scrollTo = openTrigger.getAttribute('data-modal-scroll-to') || '';
    openModalFromUrl(url, { mode, size, scrollTo });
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
    revokePreviewUrls();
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
