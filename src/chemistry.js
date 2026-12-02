const proton = 1.0072764666;

function canonical(rd, input) {
  try {
    const mol = rd.get_mol(input);
    if (!mol?.is_valid()) { mol?.delete(); return null; }
    return mol;
  } catch {
    return null;
  }
}

export function moleculeKey(rd, input) {
  const mol = input && canonical(rd, input);
  if (!mol) return '';
  try { return mol.get_smiles(); } finally { mol.delete(); }
}

export function structures(rd, sources) {
  const molecules = [];
  const bySmiles = new Map();
  const problems = [];
  for (const { name, input } of sources) {
    for (const entry of input.structures ?? []) {
      const mol = canonical(rd, entry.molblock ?? entry.smiles);
      if (!mol) {
        problems.push({ level: 'warning', title: 'Не удалось прочитать структуру',
          message: `${name}, запись ${entry.record}. Проверьте формат и валентности.` });
        continue;
      }
      try {
        const smiles = mol.get_smiles();
        const origin = { source: name, record: entry.record, id: entry.id || '', label: entry.label || '' };
        if (bySmiles.has(smiles)) {
          bySmiles.get(smiles).origins.push(origin);
          continue;
        }
        const descriptor = JSON.parse(mol.get_descriptors());
        let inchiKey = '';
        try { inchiKey = rd.get_inchikey_for_inchi(mol.get_inchi()); } catch { /* Optional representation. */ }
        const compound = { number: molecules.length + 1, smiles, inchiKey, origins: [origin],
          mass: Number((descriptor.exactmw + proton).toFixed(4)), heavyAtoms: descriptor.NumHeavyAtoms,
          svg: mol.get_svg(300, 180) };
        molecules.push(compound);
        bySmiles.set(smiles, compound);
      } finally {
        mol.delete();
      }
    }
  }
  return { molecules, problems };
}

function graph(mol) {
  const json = JSON.parse(mol.get_json());
  const entry = json.molecules[0];
  const representation = entry.extensions.find(ext => ext.name === 'rdkitRepresentation');
  const aromaticAtoms = new Set(representation?.aromaticAtoms);
  const aromaticBonds = new Set(representation?.aromaticBonds);
  const atoms = entry.atoms.map((atom, index) => ({ ...json.defaults.atom, ...atom, aromatic: aromaticAtoms.has(index) }));
  const edges = entry.bonds.map(({ atoms: [a, b], bo }, index) => ({ a, b, order: aromaticBonds.has(index) ? ':' : ({ 1: '-', 2: '=', 3: '#' })[bo ?? 1] ?? '~' }));
  const neighbors = atoms.map(() => []);
  for (const { a, b, order } of edges) {
    neighbors[a].push({ to: b, order });
    neighbors[b].push({ to: a, order });
  }
  return { atoms, edges, neighbors, rings: representation?.atomRings ?? [] };
}

function notation(g, selected, label, root) {
  const tree = new Map();
  const order = [];
  const ringEdges = new Map();
  const ringNumbers = [];
  for (const index of selected) ringEdges.set(index, []);
  function walk(index, parent) {
    tree.set(index, []);
    order.push(index);
    for (const { to, order: bond } of g.neighbors[index]) {
      if (!selected.has(to) || to === parent) continue;
      if (!tree.has(to)) {
        tree.get(index).push({ to, bond });
        walk(to, index);
      } else if (!tree.get(to).some(edge => edge.to === index) && !ringNumbers.some(edge =>
        (edge[0] === index && edge[1] === to) || (edge[1] === index && edge[0] === to))) {
        ringNumbers.push([index, to]);
        const n = ringNumbers.length;
        const digit = n < 10 ? String(n) : `%${n}`;
        ringEdges.get(to).push(bond + digit);
        ringEdges.get(index).push(digit);
      }
    }
  }
  walk(root ?? Math.min(...selected), -1);
  function emit(index) {
    const children = tree.get(index);
    const branches = children.map(({ to, bond }, i) => {
      const path = bond + emit(to);
      return i < children.length - 1 ? `(${path})` : path;
    });
    return label(index) + ringEdges.get(index).join('') + branches.join('');
  }
  return { text: emit(order[0]), order };
}

function queryFor(g, selected) {
  return notation(g, selected, i => {
    const { z, aromatic, isotope, chg } = g.atoms[i];
    return `[${isotope || ''}#${z};${aromatic ? 'a' : 'A'};${chg >= 0 ? '+' : ''}${chg}]`;
  });
}

function neighborsOf(g, core) {
  const ringAtoms = new Map();
  for (const ring of g.rings) {
    for (const i of ring) {
      if (!ringAtoms.has(i)) ringAtoms.set(i, []);
      ringAtoms.get(i).push(ring);
    }
  }
  return [...new Set([...core].flatMap(index => g.neighbors[index].map(edge => edge.to)).filter(index => !core.has(index)))]
    .flatMap(index => (ringAtoms.get(index) ?? [[index]]).map(add => new Set([...core, ...add])));
}

function findCommonCore(rd, graphs, molecules) {
  const g = graphs[0];
  const seen = new Set();
  let evaluated = 0;
  let candidates = [];
  const best = [];
  function evaluate(candidate) {
    const key = [...candidate].sort((a, b) => a - b).join(',');
    if (seen.has(key) || evaluated >= 480) return null;
    seen.add(key);
    evaluated += 1;
    const { text, order } = queryFor(g, candidate);
    const query = rd.get_qmol(text);
    if (!query) return null;
    try {
      if (!molecules.every(mol => JSON.parse(mol.get_substruct_match(query)).atoms?.length === order.length)) return null;
      const score = candidate.size + g.rings.filter(ring => ring.every(index => candidate.has(index))).length * 0.1;
      const match = { candidate, text, order, score };
      best.push(match);
      return match;
    } finally { query.delete(); }
  }
  const rings = g.rings.map(ring => new Set(ring));
  const nonHydrogens = g.atoms.flatMap((atom, i) => atom.z === 1 ? [] : [new Set([i])]);
  candidates = [...rings, ...nonHydrogens].map(evaluate).filter(Boolean).sort((a, b) => b.score - a.score).slice(0, 7);
  while (candidates.length && evaluated < 480) {
    candidates = candidates.flatMap(({ candidate }) => neighborsOf(g, candidate)).sort((a, b) => b.size - a.size)
      .map(evaluate).filter(Boolean).sort((a, b) => b.score - a.score).slice(0, 7);
  }
  return best.sort((a, b) => b.score - a.score)[0];
}

function substitutedGroups(rd, g, mapping) {
  const core = new Map(mapping.map((atom, index) => [atom, index + 1]));
  const visited = new Set(core.keys());
  const labels = [];
  const element = { 1: 'H', 5: 'B', 6: 'C', 7: 'N', 8: 'O', 9: 'F', 14: 'Si', 15: 'P', 16: 'S', 17: 'Cl', 35: 'Br', 53: 'I' };
  for (const first of core.keys()) {
    for (const edge of g.neighbors[first]) {
      if (visited.has(edge.to)) continue;
      const component = new Set([edge.to]);
      const links = [];
      const stack = [edge.to];
      visited.add(edge.to);
      while (stack.length) {
        const atom = stack.pop();
        for (const next of g.neighbors[atom]) {
          if (core.has(next.to)) {
            links.push({ atom, anchor: core.get(next.to), order: next.order });
          } else if (!visited.has(next.to)) {
            visited.add(next.to);
            component.add(next.to);
            stack.push(next.to);
          }
        }
      }
      const subGraph = { neighbors: g.neighbors.map(list => [...list]) };
      const dummies = new Map();
      for (const link of links) {
        const i = subGraph.neighbors.length;
        subGraph.neighbors.push([{ to: link.atom, order: link.order }]);
        subGraph.neighbors[link.atom].push({ to: i, order: link.order });
        component.add(i);
        dummies.set(i, link.anchor);
      }
      const { text } = notation(subGraph, component, i => {
        if (dummies.has(i)) return `[*:${dummies.get(i)}]`;
        const { z, aromatic, isotope, chg, impHs } = g.atoms[i];
        const symbol = aromatic ? element[z]?.toLowerCase() : element[z];
        const charge = chg ? (chg > 0 ? '+' : '-') + (Math.abs(chg) > 1 ? Math.abs(chg) : '') : '';
        return `[${isotope || ''}${symbol || '*'}${impHs ? 'H' + (impHs === 1 ? '' : impHs) : ''}${charge}]`;
      }, subGraph.neighbors.length - links.length);
      const positions = [...new Set(links.map(link => link.anchor))].sort((a, b) => a - b);
      const fragment = moleculeKey(rd, text) || text;
      labels.push({ positions, fragment, connectionCount: links.length });
    }
  }
  return labels.sort((a, b) => a.positions[0] - b.positions[0] || a.fragment.localeCompare(b.fragment));
}

function narrowFallback(compounds) {
  return { kind: 'list', covers: compounds.map(compound => compound.number), sites: [], observed: [],
    message: 'Общий связный каркас для этой выборки не выделен. Доступен вариант с перечислением структур.' };
}

function drawCore(rd, mol, mapping, groups, sites) {
  const block = mol.get_molblock().split('\n');
  if (!block[3]?.includes('V2000')) return '';
  const count = Number(block[3].slice(0, 3));
  const indices = new Map(mapping.map((atom, i) => [atom, i + 1]));
  const atoms = mapping.map(atom => block[4 + atom]);
  const bonds = [];
  for (const line of block.slice(4 + count)) {
    if (line.startsWith('M  ') || !line.trim()) break;
    const a = indices.get(Number(line.slice(0, 3)) - 1);
    const b = indices.get(Number(line.slice(3, 6)) - 1);
    if (a && b) bonds.push(String(a).padStart(3) + String(b).padStart(3) + line.slice(6));
  }
  const symbols = [];
  for (const { position } of sites) {
    const parent = mapping[position - 1];
    const external = groups.neighbors[parent].find(edge => !indices.has(edge.to));
    const coords = external ? block[4 + external.to].slice(0, 30) : block[4 + parent].slice(0, 30);
    atoms.push(coords + ' R#  0  0  0  0  0  0  0  0  0  0  0  0');
    bonds.push(String(position).padStart(3) + String(atoms.length).padStart(3) + '  1  0  0  0  0');
    symbols.push(`M  RGP  1${String(atoms.length).padStart(4)}${String(position).padStart(4)}`);
  }
  const header = ['Formula I', '     Patent Workbench 2D', '',
    String(atoms.length).padStart(3) + String(bonds.length).padStart(3) + '  0  0  0  0  0  0  0  0999 V2000'];
  const picture = rd.get_mol([...header, ...atoms, ...bonds, ...symbols, 'M  END', ''].join('\n'),
    JSON.stringify({ sanitize: false, removeHs: false }));
  try { return picture?.get_svg(580, 260) || ''; } finally { picture?.delete(); }
}

export function buildMarkush(rd, compounds) {
  if (compounds.length < 2) return narrowFallback(compounds);
  if (compounds.length > 60) throw new Error('Для одного варианта Маркуша выберите до 60 соединений.');
  const sorted = [...compounds].sort((a, b) => a.heavyAtoms - b.heavyAtoms || a.number - b.number);
  const mols = sorted.map(compound => canonical(rd, compound.smiles));
  try {
    if (mols.some(mol => !mol)) return narrowFallback(compounds);
    const graphs = mols.map(graph);
    const core = findCommonCore(rd, graphs, mols);
    if (!core || core.order.length < 4) return narrowFallback(compounds);
    const query = rd.get_qmol(core.text);
    const representativeSvg = mols[0].get_svg_with_highlights(JSON.stringify({ atoms: core.order, width: 580, height: 260 }));
    let observed;
    try {
      observed = sorted.map((compound, i) => {
        const mappings = JSON.parse(mols[i].get_substruct_matches(query));
        const first = Array.isArray(mappings) ? mappings[0] : null;
        if (!first?.atoms) throw new Error(`Не удалось подтвердить покрытие соединения №${compound.number}.`);
        return { number: compound.number, groups: substitutedGroups(rd, graphs[i], first.atoms), symmetry: mappings.length > 1 };
      }).sort((a, b) => a.number - b.number);
    } finally { query.delete(); }
    const positions = [...new Set(observed.flatMap(entry => entry.groups.flatMap(group => group.positions)))].sort((a, b) => a - b);
    const variations = new Map(positions.map(position => [position, new Map()]));
    for (const entry of observed) {
      for (const position of positions) {
        const groups = entry.groups.filter(group => group.positions.includes(position));
        const string = groups.map(group => group.fragment).join(' . ') || 'Нет заместителя';
        const found = variations.get(position);
        if (!found.has(string)) found.set(string, []);
        found.get(string).push(entry.number);
      }
    }
    const sites = [...variations].map(([position, options]) => ({ position, options: [...options].map(([fragment, numbers]) => ({ fragment, numbers })) }));
    const independent = sites.length > 1 && observed.every(entry =>
      entry.groups.every(group => group.connectionCount === 1) &&
      sites.every(site => entry.groups.filter(group => group.positions.includes(site.position)).length <= 1)
    );
    const observedDistinct = new Set(observed.map(item => JSON.stringify(item.groups.map(group => group.fragment)))).size;
    const combinations = independent ? sites.reduce((count, site) => count * site.options.length, 1) : observedDistinct;
    let formulaSvg = '';
    try { formulaSvg = drawCore(rd, mols[0], core.order, graphs[0], sites); } catch { /* The highlighted structure is still available. */ }
    const svg = formulaSvg || representativeSvg;
    return { kind: 'core', covers: observed.map(item => item.number), core: core.text, atoms: core.order.length,
      representative: sorted[0].number, svg, formulaDrawn: Boolean(formulaSvg), sites, observed, independent, combinations, observedDistinct };
  } finally { mols.forEach(mol => mol?.delete()); }
}
