// Unit tests for temperature.js. Run with: npm test  (node --test)
const test = require('node:test');
const assert = require('node:assert');
const Temp = require('../checklist/static/checklist/temperature.js');

test('no temperature in the reply leaves the page as rendered', () => {
    assert.equal(Temp.view(undefined), null);
    assert.equal(Temp.view(null), null);
    assert.equal(Temp.view('x'), null);
});

test('the sim value is labelled', () => {
    assert.deepEqual(Temp.view({ best: '-2°C', source: 'sim' }), { value: '-2°C', source: ' (sim)' });
});

test('the plan value carries no label', () => {
    assert.deepEqual(Temp.view({ best: '-4°C', source: 'simbrief' }), { value: '-4°C', source: '' });
});

test('nothing known shows a dash', () => {
    assert.deepEqual(Temp.view({ best: '', source: '' }), { value: '—', source: '' });
});

function fakeDoc() {
    const mk = () => ({ textContent: '' });
    const values = [mk(), mk()], sources = [mk(), mk()];
    return {
        values, sources,
        querySelectorAll: (sel) => (sel === '[data-temp-value]' ? values : sources),
    };
}

test('apply writes every card and header slot', () => {
    const doc = fakeDoc();
    Temp.apply({ temperature: { best: '5°C', source: 'sim' } }, doc);
    assert.deepEqual(doc.values.map(e => e.textContent), ['5°C', '5°C']);
    assert.deepEqual(doc.sources.map(e => e.textContent), [' (sim)', ' (sim)']);
});

test('apply does nothing without a temperature', () => {
    const doc = fakeDoc();
    Temp.apply({}, doc);
    assert.deepEqual(doc.values.map(e => e.textContent), ['', '']);
});
