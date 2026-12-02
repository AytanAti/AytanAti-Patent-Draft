export function reviewProgress(links, decisions) {
  const resolved = links.filter(link => link.confidence === 'confirmed').length;
  const rejected = links.filter(link => decisions[link.key]?.smiles === null).length;
  const open = links.filter(link => link.confidence !== 'confirmed' && decisions[link.key]?.smiles !== null);
  return { open, resolved, rejected, total: links.length };
}

export function nextReview(open, currentKey) {
  if (!open.length) return null;
  const index = open.findIndex(link => link.key === currentKey);
  return open[(index + 1) % open.length];
}
