// flight-data-panel.js
// DEP/ARR toggle of the sidebar flight data panel. The server renders both
// sides and the default one; this only switches between them. Not persisted.
(function () {
    'use strict';

    function init(doc) {
        var panels = doc.querySelectorAll('[data-flight-panel]');
        Array.prototype.forEach.call(panels, function (panel) {
            var buttons = panel.querySelectorAll('[data-fdp-side]');
            var grids = panel.querySelectorAll('[data-fdp-grid]');
            Array.prototype.forEach.call(buttons, function (btn) {
                btn.addEventListener('click', function () {
                    var side = btn.getAttribute('data-fdp-side');
                    Array.prototype.forEach.call(buttons, function (b) {
                        b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
                    });
                    Array.prototype.forEach.call(grids, function (g) {
                        g.classList.toggle('js-hidden', g.getAttribute('data-fdp-grid') !== side);
                    });
                });
            });
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { init(document); });
    } else {
        init(document);
    }
}());
