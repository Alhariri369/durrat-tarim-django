/**
 * Durrat Tarim – Amazon-Style Product Gallery, Progressive Secondary Preloader,
 * Accessible Lightbox, Share Button, and Product Detail Accordions.
 */
(() => {
    "use strict";

    function initProductGallery() {
        const root = document.querySelector("[data-product-gallery]");
        if (!root) return;

        const mainImg = root.querySelector("[data-gallery-main]");
        const stage = root.querySelector("[data-gallery-stage]");
        const loader = root.querySelector("[data-gallery-loader]");
        const counter = root.querySelector("[data-gallery-counter]");
        const prevBtn = root.querySelector("[data-gallery-prev]");
        const nextBtn = root.querySelector("[data-gallery-next]");
        const zoomBtn = root.querySelector("[data-gallery-zoom]");
        const thumbs = [...root.querySelectorAll("[data-gallery-thumb]")];

        const lightbox = root.querySelector("[data-gallery-lightbox]");
        const lightboxImg = root.querySelector("[data-lightbox-img]");
        const lightboxCounter = root.querySelector("[data-lightbox-counter]");
        const lightboxClose = root.querySelector("[data-lightbox-close]");
        const lightboxPrev = root.querySelector("[data-lightbox-prev]");
        const lightboxNext = root.querySelector("[data-lightbox-next]");

        if (!mainImg) return;

        const isRtl = document.documentElement.dir === "rtl";
        const slides = thumbs.length
            ? thumbs.map((btn) => ({
                  fullSrc: btn.dataset.fullSrc || mainImg.src,
                  alt: btn.dataset.alt || mainImg.alt || "",
              }))
            : [{ fullSrc: mainImg.src, alt: mainImg.alt || "" }];

        let currentIndex = 0;
        let switchToken = 0;
        let lastFocusedBeforeLightbox = null;
        let touchStartX = null;

        const preloadPromises = new Map();
        const loadedUrls = new Set([mainImg.src]);
        if (slides[0]?.fullSrc) {
            loadedUrls.add(slides[0].fullSrc);
        }

        function preloadImage(src) {
            if (!src) return Promise.resolve();
            if (loadedUrls.has(src)) return Promise.resolve();
            if (preloadPromises.has(src)) return preloadPromises.get(src);

            const promise = new Promise((resolve) => {
                const img = new Image();
                img.decoding = "async";
                img.onload = () => {
                    loadedUrls.add(src);
                    resolve();
                };
                img.onerror = () => {
                    resolve();
                };
                img.src = src;
            });

            preloadPromises.set(src, promise);
            return promise;
        }

        function scheduleBackgroundPreload() {
            if (slides.length <= 1) return;
            const queue = slides.slice(1).map((s) => s.fullSrc);

            const runNext = () => {
                if (!queue.length) return;
                const nextUrl = queue.shift();
                preloadImage(nextUrl).then(() => {
                    if ("requestIdleCallback" in window) {
                        window.requestIdleCallback(runNext, { timeout: 2000 });
                    } else {
                        window.setTimeout(runNext, 250);
                    }
                });
            };

            const kickOff = () => {
                if ("requestIdleCallback" in window) {
                    window.requestIdleCallback(runNext, { timeout: 1500 });
                } else {
                    window.setTimeout(runNext, 400);
                }
            };

            if (document.readyState === "complete") {
                kickOff();
            } else {
                window.addEventListener("load", kickOff, { once: true });
            }
        }

        function syncThumbs(activeIndex) {
            thumbs.forEach((btn, idx) => {
                const active = idx === activeIndex;
                btn.setAttribute("aria-current", active ? "true" : "false");
                btn.classList.toggle("border-primary", active);
                btn.classList.toggle("opacity-100", active);
                btn.classList.toggle("border-secondary/12", !active);
                btn.classList.toggle("opacity-75", !active);
            });
            const counterText = `${activeIndex + 1} / ${slides.length}`;
            if (counter) counter.textContent = counterText;
            if (lightboxCounter) lightboxCounter.textContent = counterText;
        }

        function showSlide(index) {
            if (!slides.length) return;
            currentIndex = (index + slides.length) % slides.length;
            const slide = slides[currentIndex];
            const token = ++switchToken;

            syncThumbs(currentIndex);

            const applySrc = () => {
                if (token !== switchToken) return;
                mainImg.src = slide.fullSrc;
                mainImg.alt = slide.alt;
                if (lightboxImg) {
                    lightboxImg.src = slide.fullSrc;
                    lightboxImg.alt = slide.alt;
                }
                if (loader) loader.hidden = true;
                mainImg.classList.remove("opacity-60");
            };

            if (loadedUrls.has(slide.fullSrc)) {
                applySrc();
            } else {
                if (loader) loader.hidden = false;
                mainImg.classList.add("opacity-60");
                preloadImage(slide.fullSrc).then(applySrc);
            }
        }

        thumbs.forEach((btn, idx) => {
            btn.addEventListener("click", () => showSlide(idx));
            btn.addEventListener("mouseenter", () => {
                preloadImage(slides[idx]?.fullSrc);
            });
            btn.addEventListener("focus", () => {
                preloadImage(slides[idx]?.fullSrc);
            });
        });

        prevBtn?.addEventListener("click", () => showSlide(currentIndex - 1));
        nextBtn?.addEventListener("click", () => showSlide(currentIndex + 1));
        lightboxPrev?.addEventListener("click", () => showSlide(currentIndex - 1));
        lightboxNext?.addEventListener("click", () => showSlide(currentIndex + 1));

        if (stage && slides.length > 1) {
            stage.addEventListener(
                "touchstart",
                (event) => {
                    touchStartX = event.changedTouches[0].clientX;
                },
                { passive: true }
            );
            stage.addEventListener(
                "touchend",
                (event) => {
                    if (touchStartX === null) return;
                    const delta = event.changedTouches[0].clientX - touchStartX;
                    if (Math.abs(delta) > 45) {
                        const step = isRtl
                            ? delta > 0
                                ? 1
                                : -1
                            : delta > 0
                              ? -1
                              : 1;
                        showSlide(currentIndex + step);
                    }
                    touchStartX = null;
                },
                { passive: true }
            );
        }

        function openLightbox() {
            if (!lightbox) return;
            lastFocusedBeforeLightbox = document.activeElement;
            const slide = slides[currentIndex];
            if (lightboxImg && slide) {
                lightboxImg.src = slide.fullSrc;
                lightboxImg.alt = slide.alt;
            }
            lightbox.hidden = false;
            document.body.classList.add("overflow-hidden");
            lightboxClose?.focus();
        }

        function closeLightbox() {
            if (!lightbox || lightbox.hidden) return;
            lightbox.hidden = true;
            document.body.classList.remove("overflow-hidden");
            if (
                lastFocusedBeforeLightbox &&
                typeof lastFocusedBeforeLightbox.focus === "function"
            ) {
                lastFocusedBeforeLightbox.focus();
            }
        }

        zoomBtn?.addEventListener("click", openLightbox);
        mainImg.addEventListener("click", openLightbox);
        lightboxClose?.addEventListener("click", closeLightbox);
        lightbox?.addEventListener("click", (event) => {
            if (event.target === lightbox) {
                closeLightbox();
            }
        });

        document.addEventListener("keydown", (event) => {
            const lightboxOpen = lightbox && !lightbox.hidden;
            if (event.key === "Escape" && lightboxOpen) {
                event.preventDefault();
                closeLightbox();
                return;
            }
            if (slides.length <= 1) return;
            const focusedInside =
                lightboxOpen || root.contains(document.activeElement);
            if (!focusedInside) return;

            if (event.key === "ArrowRight") {
                event.preventDefault();
                showSlide(currentIndex + (isRtl ? -1 : 1));
            } else if (event.key === "ArrowLeft") {
                event.preventDefault();
                showSlide(currentIndex + (isRtl ? 1 : -1));
            }
        });

        scheduleBackgroundPreload();
    }

    function initDetailAccordions() {
        const toggles = document.querySelectorAll("[data-detail-accordion]");
        toggles.forEach((button) => {
            button.addEventListener("click", () => {
                const panelId = button.getAttribute("aria-controls");
                const panel = panelId ? document.getElementById(panelId) : null;
                if (!panel) return;
                const expanded = button.getAttribute("aria-expanded") === "true";
                button.setAttribute("aria-expanded", String(!expanded));
                panel.hidden = expanded;
                const icon = button.querySelector("[data-accordion-icon]");
                if (icon) icon.classList.toggle("rotate-180", !expanded);
            });
        });
    }

    function initShareButton() {
        const shareBtn = document.querySelector("[data-share-product]");
        if (!shareBtn) return;

        const label = shareBtn.querySelector("[data-share-label]");
        const defaultText = label ? label.textContent : "مشاركة";
        let resetTimer = null;

        const flashCopied = () => {
            if (!label) return;
            label.textContent = "تم نسخ الرابط";
            window.clearTimeout(resetTimer);
            resetTimer = window.setTimeout(() => {
                label.textContent = defaultText;
            }, 2200);
        };

        shareBtn.addEventListener("click", async () => {
            const url = shareBtn.dataset.shareUrl || window.location.href;
            const title = shareBtn.dataset.shareTitle || document.title;
            if (navigator.share) {
                try {
                    await navigator.share({ title, url });
                    return;
                } catch {
                    // User cancelled or share unsupported; fall back to clipboard.
                }
            }
            if (navigator.clipboard && navigator.clipboard.writeText) {
                try {
                    await navigator.clipboard.writeText(url);
                    flashCopied();
                } catch {
                    // Clipboard permission denied; silently ignore.
                }
            }
        });
    }

    function init() {
        initProductGallery();
        initDetailAccordions();
        initShareButton();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
