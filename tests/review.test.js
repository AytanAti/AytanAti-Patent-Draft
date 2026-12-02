import test from 'node:test';
import assert from 'node:assert/strict';
import { nextReview, reviewProgress } from '../src/review.js';

test('review queue keeps unresolved links and advances past resolved or rejected links', () => {
  const links = [
    { key: 'one', confidence: 'confirmed' }, { key: 'two', confidence: 'review' },
    { key: 'three', confidence: 'missing' }, { key: 'four', confidence: 'missing' }
  ];
  const progress = reviewProgress(links, { three: { smiles: null } });
  assert.equal(progress.resolved, 1);
  assert.equal(progress.rejected, 1);
  assert.deepEqual(progress.open.map(link => link.key), ['two', 'four']);
  assert.equal(nextReview(progress.open, 'two').key, 'four');
  assert.equal(nextReview(progress.open, 'four').key, 'two');
  assert.equal(nextReview([], 'two'), null);
});
