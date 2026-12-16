// flight-data-panel.js
// DEP/ARR toggle of the sidebar flight data panel. The server renders both
// sides and picks the default one (DEP until cruise, ARR from cruise), and the
// poll's `flight_panel.default` repeats that pick, so a page that stays open
// follows the flight. A pilot's own tap always wins: it stays until the server's
// pick changes again (the next phase boundary), and only then does the panel
// switch by itself. Not persisted.
(function (root, factory) {
    if (typeof module === 'object' && module.exports) {
        module.exports = factory();          // node --test
    } else {
        root.SimFlowPanel = factory();       // browser
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', function () { root.SimFlowPanel.init(document); });
        } else {
            root.SimFlowPanel.init(document);
        }
    }
}(typeof self !== 'undefined' ? self : this, function () {
    'use strict';

    var SIDES = { dep: true, arr: true };

    /**
     * What a poll means for one panel. `state` is {shown, serverDefault};
     * `serverDefault` is the pick the server had last time we looked. Returns the
     * next state plus the side to switch to, or null to leave the panel alone.
     */
    function decide(state, polledDefault) {
        if (!SIDES[polledDefault] || polledDefault === state.serverDefault) {
            return { state: state, switchTo: null };
        }
        return {
            state: { shown: polledDefault, serverDefault: polledDefault },
            switchTo: polledDefault !== state.shown ? polledDefault : null
        };
    }

    var panels = [];

    function show(panel, side) {
        Array.prototype.forEach.call(panel.buttons, function (b) {
            b.setAttribute('aria-pressed', b.getAttribute('data-fdp-side') === side ? 'true' : 'false');
        });
        Array.prototype.forEach.call(panel.grids, function (g) {
            g.classList.toggle('js-hidden', g.getAttribute('data-fdp-grid') !== side);
        });
    }

    function init(doc) {
        panels = [];
        var els = doc.querySelectorAll('[data-flight-panel]');
        Array.prototype.forEach.call(els, function (el) {
            var def = el.getAttribute('data-default');
            var panel = {
                buttons: el.querySelectorAll('[data-fdp-side]'),
                grids: el.querySelectorAll('[data-fdp-grid]'),
                state: { shown: def, serverDefault: def }
            };
            panels.push(panel);
            Array.prototype.forEach.call(panel.buttons, function (btn) {
                btn.addEventListener('click', function () {
                    var side = btn.getAttribute('data-fdp-side');
                    panel.state = { shown: side, serverDefault: panel.state.serverDefault };
                    show(panel, side);
                });
            });
        });
    }

    /** Called from both poll loops with the whole poll response. */
    function apply(data) {
        var fp = data && data.flight_panel;
        if (!fp) return;
        panels.forEach(function (panel) {
            var next = decide(panel.state, fp.default);
            panel.state = next.state;
            if (next.switchTo) show(panel, next.switchTo);
        });
    }

    return { decide: decide, init: init, apply: apply };
}));
