// Unit tests for flight-data-panel.js. Run with: npm test  (node --test)
const test = require('node:test');
const assert = require('node:assert');
const Panel = require('../checklist/static/checklist/flight-data-panel.js');

const st = (shown, serverDefault) => ({ shown, serverDefault });

test('an unchanged server pick leaves the panel alone', () => {
    const r = Panel.decide(st('dep', 'dep'), 'dep');
    assert.equal(r.switchTo, null);
    assert.deepEqual(r.state, st('dep', 'dep'));
});

test('the server crossing into cruise switches to ARR', () => {
    const r = Panel.decide(st('dep', 'dep'), 'arr');
    assert.equal(r.switchTo, 'arr');
    assert.deepEqual(r.state, st('arr', 'arr'));
});

test('a manual choice survives polls that keep the same pick', () => {
    const r = Panel.decide(st('arr', 'dep'), 'dep');
    assert.equal(r.switchTo, null);
    assert.deepEqual(r.state, st('arr', 'dep'));
});

test('a manual choice gives way when the server pick changes', () => {
    const r = Panel.decide(st('dep', 'arr'), 'arr'.replace('arr', 'dep'));
    assert.equal(r.switchTo, null);   // server went arr -> dep, pilot already on dep
    const r2 = Panel.decide(st('arr', 'arr'), 'dep');
    assert.equal(r2.switchTo, 'dep');
});

test('nothing to do when the pilot already shows the new pick', () => {
    const r = Panel.decide(st('arr', 'dep'), 'arr');
    assert.equal(r.switchTo, null);
    assert.deepEqual(r.state, st('arr', 'arr'));
});

test('a missing or unknown pick is ignored', () => {
    assert.equal(Panel.decide(st('dep', 'dep'), undefined).switchTo, null);
    assert.equal(Panel.decide(st('dep', 'dep'), 'xyz').switchTo, null);
});
