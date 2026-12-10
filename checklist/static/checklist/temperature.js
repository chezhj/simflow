// temperature.js
// Keeps the Temp card and the header's Temp item in step with the `temperature`
// object the poll returns. The server decides which value applies (the sim's
// while connected, else the SimBrief plan's); this file only draws it. Shared by
// detail.html and idle.html. Everything is written with textContent.
(function (root, factory) {
    if (typeof module === 'object' && module.exports) {
        module.exports = factory();          // node --test
    } else {
        root.SimFlowTemp = factory();        // browser
    }
}(typeof self !== 'undefined' ? self : this, function () {
    'use strict';

    var NONE = '—';   // em dash: no temperature known

    /**
     * What to show for one poll response, or null to leave the page as rendered
     * (a reply without a temperature, e.g. when there is no flight session yet).
     */
    function view(temperature) {
        if (!temperature || typeof temperature !== 'object') return null;
        var best = typeof temperature.best === 'string' ? temperature.best : '';
        return {
            value: best || NONE,
            source: temperature.source === 'sim' ? ' (sim)' : ''
        };
    }

    function setText(el, text) {
        if (el && el.textContent !== text) el.textContent = text;
    }

    function apply(data, doc) {
        doc = doc || document;
        var v = view(data && data.temperature);
        if (!v) return;
        var values = doc.querySelectorAll('[data-temp-value]');
        for (var i = 0; i < values.length; i++) setText(values[i], v.value);
        var sources = doc.querySelectorAll('[data-temp-source]');
        for (var j = 0; j < sources.length; j++) setText(sources[j], v.source);
    }

    return { view: view, apply: apply };
}));
