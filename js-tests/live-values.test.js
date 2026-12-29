// Unit tests for live-values.js. Run with: npm test  (node --test)
const test = require('node:test');
const assert = require('node:assert');
const Live = require('../checklist/static/checklist/live-values.js');

test('a reply without a live list leaves the page as rendered', () => {
    assert.equal(Live.view(undefined), null);
    assert.equal(Live.view('x'), null);
});

test('items without text are dropped', () => {
    const items = Live.view([{ key: 'gs', label: 'GS kt', value: '12' }, { key: 'hdg', label: 'HDG', value: '' }, null]);
    assert.deepEqual(items, [{ key: 'gs', label: 'GS kt', value: '12' }]);
});

function fakeDoc(styles) {
    const mkEl = () => {
        const el = {
            children: [], attrs: {}, classes: new Set(), textContent: '', className: '',
            get firstChild() { return this.children[0] || null; },
            appendChild(c) { (c.isFrag ? c.children.splice(0) : [c]).forEach(x => this.children.push(x)); },
            removeChild(c) { this.children.splice(this.children.indexOf(c), 1); },
            setAttribute(k, v) { this.attrs[k] = v; },
            getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
            classList: null,
        };
        el.classList = {
            toggle: (n, on) => (on ? el.classes.add(n) : el.classes.delete(n)),
        };
        return el;
    };
    const boxes = styles.map(s => { const b = mkEl(); b.attrs['data-live-values'] = s; return b; });
    return {
        boxes,
        createElement: mkEl,
        createDocumentFragment: () => Object.assign(mkEl(), { isFrag: true }),
        querySelectorAll: () => boxes,
    };
}

test('apply fills every container and unhides it', () => {
    const doc = fakeDoc(['meta', 'row']);
    Live.apply({ live: [{ key: 'wind', label: 'Wind', value: '097/48' }] }, doc);
    doc.boxes.forEach(b => {
        assert.equal(b.children.length, 1);
        assert.equal(b.classes.has('js-hidden'), false);
    });
    assert.equal(doc.boxes[0].children[0].children[0].textContent, '097/48');
    assert.equal(doc.boxes[1].children[0].children[1].textContent, '097/48');
});

test('an empty list hides the containers', () => {
    const doc = fakeDoc(['meta']);
    Live.apply({ live: [{ key: 'gs', label: 'GS kt', value: '3' }] }, doc);
    Live.apply({ live: [] }, doc);
    assert.equal(doc.boxes[0].classes.has('js-hidden'), true);
});

test('apply does nothing without a live list', () => {
    const doc = fakeDoc(['meta']);
    Live.apply({}, doc);
    assert.equal(doc.boxes[0].children.length, 0);
});

test('waypoint chips: name and fuel, or dashes', () => {
    assert.equal(Live.waypointView(undefined), null);
    assert.deepEqual(Live.waypointView({ name: 'PIZCU', fuel: '4000 kg' }),
        { 'sim.wp_name': 'PIZCU', 'sim.wp_fuel': '4000 kg' });
    assert.deepEqual(Live.waypointView({ name: 'MG555', fuel: '' }),
        { 'sim.wp_name': 'MG555', 'sim.wp_fuel': '\u2014' });
    assert.deepEqual(Live.waypointView(null),
        { 'sim.wp_name': '\u2014', 'sim.wp_fuel': '\u2014' });
});
