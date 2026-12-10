(() => {
    "use strict";

    function syncSlideSections() {
        const checkedRadio = document.querySelector('input[name="slide_type"]:checked');
        const selectEl = document.querySelector('select[name="slide_type"]');
        const value = checkedRadio ? checkedRadio.value : (selectEl ? selectEl.value : "product");
        const isBanner = value === "banner";

        document.querySelectorAll(".featured-section-product").forEach((el) => {
            el.style.display = isBanner ? "none" : "";
        });
        document.querySelectorAll(".featured-section-banner").forEach((el) => {
            el.style.display = isBanner ? "" : "none";
        });
    }

    function init() {
        const inputs = document.querySelectorAll('input[name="slide_type"], select[name="slide_type"]');
        if (!inputs.length) return;
        inputs.forEach((input) => input.addEventListener("change", syncSlideSections));
        syncSlideSections();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
