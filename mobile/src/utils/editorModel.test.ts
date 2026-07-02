import assert from 'node:assert/strict';
import test from 'node:test';

import {
  blockLabelOverrideKey,
  buildParamDefaults,
  clampParamValue,
  effectBlockIndex,
  ioBlockIndex,
  isUsefulRealName,
  paramStateKey,
  rowToFlow,
} from './editorModel';

test('row and block index helpers map visible rows to protocol positions', () => {
  assert.equal(rowToFlow(0), 0);
  assert.equal(rowToFlow(1), 0);
  assert.equal(rowToFlow(2), 1);
  assert.equal(rowToFlow(3), 1);

  assert.equal(ioBlockIndex(0, 'input'), 0);
  assert.equal(ioBlockIndex(1, 'input'), 14);
  assert.equal(ioBlockIndex(2, 'output'), 13);
  assert.equal(ioBlockIndex(3, 'output'), 27);

  assert.equal(effectBlockIndex(0, 0), 1);
  assert.equal(effectBlockIndex(1, 0), 15);
  assert.equal(effectBlockIndex(2, 11), 12);
  assert.equal(effectBlockIndex(3, 11), 26);
});

test('paramStateKey distinguishes normal, property, and harness params', () => {
  assert.equal(paramStateKey({ id: 3, key: 'Drive', type: 'f', min: 0, max: 1 }), '3');
  assert.equal(
    paramStateKey({ id: null, key: 'Open', property_key: 'volatile.open', type: 'b', min: 0, max: 1 }),
    'volatile.open'
  );
  assert.equal(paramStateKey({ id: 7, key: 'Level', harness: true, type: 'f', min: 0, max: 1 }), 'h:7');
});

test('buildParamDefaults uses protocol state keys', () => {
  assert.deepEqual(
    buildParamDefaults([
      { id: 1, key: 'Drive', type: 'f', min: 0, max: 1, def: 0.5 },
      { id: 2, key: 'Bypass', type: 'b', min: 0, max: 1, def: true, harness: true },
      { id: null, key: 'NoDefault', type: 'i', min: 0, max: 10 },
    ]),
    { '1': 0.5, 'h:2': true }
  );
});

test('clampParamValue handles bool, int, float, and invalid inputs', () => {
  assert.equal(clampParamValue({ id: 1, key: 'Bypass', type: 'b', min: 0, max: 1 }, 0), false);
  assert.equal(clampParamValue({ id: 1, key: 'Mode', type: 'i', min: 0, max: 3 }, 2.7), 3);
  assert.equal(clampParamValue({ id: 1, key: 'Drive', type: 'f', min: 0, max: 10 }, 11), 10);
  assert.equal(clampParamValue({ id: 1, key: 'Drive', type: 'f', min: 0, max: 10 }, Number.NaN), null);
});

test('real names and label keys keep user-facing labels stable', () => {
  assert.equal(isUsefulRealName('Line 6 Original'), false);
  assert.equal(isUsefulRealName('  Plexi Lead 100  '), true);
  assert.equal(blockLabelOverrideKey(490, 0, 3, 628), '490:0:3:628');
  assert.equal(blockLabelOverrideKey(null, 1, undefined, 841), 'live:1:slot:841');
});
