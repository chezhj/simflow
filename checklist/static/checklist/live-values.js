// live-values.js
// Draws the connection bar's live values (ground speed, altitude, wind ...) from
// the `live` list the poll returns.
//
// The server decides which values show for the current phase and formats them;
// this file only draws them (ADR-003). An empty or missing list hides the
// containers, so without the sim the bar keeps just the route and the phase.
// Shared by detail.html and idle.html. Everything is written with textContent.
(function (root, factory) {
    if (typeof module === 'object' && module.exports) {
        module.exports = factory();          // node --test
    } else {
        root.SimFlowLive = factory();        // browser
    }
}(typeof self !== 'undefined' ? self : this, function () {
    'use strict';

    /**
     * The items to show for one poll response: [{key, label, value}], or null to
     * leave the page as rendered (a reply without a `live` list, e.g. no session).
     */
    function view(live) {
        if (!Array.isArray(live)) return null;
        var out = [];
        for (var i = 0; i < live.length; i++) {
            var item = live[i];
            if (!item || typeof item.value !== 'string' || !item.value) continue;
            out.push({ key: String(item.key), label: String(item.label || ''), value: item.value });
        }
        return out;
    }

    function signature(items) {
        return items.map(function (it) { return it.key + '=' + it.label + '=' + it.value; }).join('|');
    }

    function build(doc, items, style) {
        var frag = doc.createDocumentFragment();
        items.forEach(function (it) {
            var el = doc.createElement('div');
            el.className = style === 'row' ? 'live-item live-item--row' : 'conn-meta-item';
            el.setAttribute('data-live-key', it.key);
            var val = doc.createElement('span');
            val.className = style === 'row' ? 'live-val' : 'conn-meta-val';
            val.textContent = it.value;
            var lbl = doc.createElement('span');
            lbl.className = style === 'row' ? 'live-lbl' : 'conn-meta-lbl';
            lbl.textContent = it.label;
            if (style === 'row') { el.appendChild(lbl); el.appendChild(val); }
            else { el.appendChild(val); el.appendChild(lbl); }
            frag.appendChild(el);
        });
        return frag;
    }

    /**
     * The chip texts for the next waypoint: {'sim.wp_name': text, 'sim.wp_fuel': text}.
     * Without a waypoint (no sim, no name) both read "—"; without a planned fuel
     * only the fuel does. null leaves the page as rendered (no `waypoint` key).
     */
    function waypointView(wp) {
        if (wp === undefined) return null;
        var name = wp && typeof wp.name === 'string' && wp.name ? wp.name : '';
        var fuel = name && typeof wp.fuel === 'string' && wp.fuel ? wp.fuel : '';
        return { 'sim.wp_name': name || '\u2014', 'sim.wp_fuel': fuel || '\u2014' };
    }

    // A chip is <span class="info-chip"><span class="info-chip-label">LBL</span>text</span>
    function applyWaypoint(data, doc) {
        var texts = waypointView(data && data.waypoint);
        if (!texts) return;
        Object.keys(texts).forEach(function (token) {
            var chips = doc.querySelectorAll('[data-token="' + token + '"]');
            for (var i = 0; i < chips.length; i++) {
                var chip = chips[i];
                var label = chip.querySelector('.info-chip-label');
                var lastNode = chip.lastChild;
                if (!lastNode || lastNode.nodeType !== 3) {
                    lastNode = doc.createTextNode('');
                    chip.appendChild(lastNode);
                }
                lastNode.nodeValue = texts[token];
                chip.title = 'SIM: ' + (label ? label.textContent : '') + ' ' + texts[token];
            }
        });
    }

    function apply(data, doc) {
        doc = doc || (typeof document !== 'undefined' ? document : null);
        if (!doc) return;
        applyWaypoint(data, doc);
        var items = view(data && data.live);
        if (!items) return;
        var sig = signature(items);
        var boxes = doc.querySelectorAll('[data-live-values]');
        for (var i = 0; i < boxes.length; i++) {
            var box = boxes[i];
            box.classList.toggle('js-hidden', items.length === 0);
            if (box.getAttribute('data-live-sig') === sig) continue;
            while (box.firstChild) box.removeChild(box.firstChild);
            box.appendChild(build(doc, items, box.getAttribute('data-live-values') || 'meta'));
            box.setAttribute('data-live-sig', sig);
        }
    }

    return { view: view, waypointView: waypointView, apply: apply };
}));
