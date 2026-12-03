from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from itertools import product
from math import prod
from typing import Any


MAX_MARKUSH_INPUTS = 30
MAX_SUBSTRUCTURE_MATCHES = 1000
MAX_UNSUPPORTED_PATTERN_EXAMPLES = 100


def _record_payload(item: dict[str, Any]) -> dict[str, Any]:
    payload = item.get("record")
    return payload if isinstance(payload, dict) else item


def _compound_label(item: dict[str, Any]) -> dict[str, Any]:
    payload = _record_payload(item)
    return {
        "record_id": item.get("id"),
        "compound_id": item.get("compound_id") or payload.get("compound_id"),
        "compound_number": item.get("compound_number") or payload.get("compound_number"),
        "original_ids": payload.get("original_ids", []),
        "canonical_smiles": (
            (payload.get("structure") or {}).get("canonical_smiles")
            or (payload.get("structure") or {}).get("smiles")
        ),
    }


def _fragment_smiles(fragment, r_group_number: int, Chem) -> str:
    """Replace RDKit's core-atom isotope label with an R-group map label."""
    fragment = Chem.Mol(fragment)
    for atom in fragment.GetAtoms():
        if atom.GetAtomicNum() == 0:
            atom.SetIsotope(0)
            atom.SetAtomMapNum(r_group_number)
    return Chem.MolToSmiles(
        fragment,
        canonical=True,
        isomericSmiles=True,
    )


def build_markush_proposal(
    compound_records: list[dict[str, Any]],
    timeout_seconds: int = 15,
) -> dict[str, Any]:
    """Build an evidence-bounded Markush proposal from an explicit compound set.

    The common scaffold is an RDKit MCS with element, bond-order, ring and
    stereochemical constraints. Only substituents actually present in the
    selected compounds are enumerated. The returned structure is a technical
    proposal for expert review, not a patentability or claim-scope opinion.
    """
    try:
        from rdkit import Chem, rdBase
        from rdkit.Chem import rdFMCS
    except ImportError as exc:
        raise RuntimeError(
            "Для построения общего ядра требуется RDKit. Установите его через conda-forge."
        ) from exc

    if len(compound_records) < 2:
        raise ValueError("Для построения общего ядра выберите не менее двух соединений.")
    if len(compound_records) > MAX_MARKUSH_INPUTS:
        raise ValueError(
            f"За один расчёт можно выбрать не более {MAX_MARKUSH_INPUTS} соединений."
        )

    molecules = []
    labels = []
    canonical_keys = set()
    for item in compound_records:
        label = _compound_label(item)
        smiles = label["canonical_smiles"]
        if not smiles:
            raise ValueError(
                f"У соединения {label.get('compound_id') or label.get('record_id') or 'без ID'} "
                "нет сохранённого SMILES."
            )
        molecule = Chem.MolFromSmiles(str(smiles))
        if molecule is None:
            raise ValueError(
                f"Не удалось прочитать SMILES соединения "
                f"{label.get('compound_id') or label.get('record_id') or smiles}."
            )
        canonical_smiles = Chem.MolToSmiles(
            molecule, canonical=True, isomericSmiles=True
        )
        label["canonical_smiles"] = canonical_smiles
        canonical_keys.add(canonical_smiles)
        molecules.append(molecule)
        labels.append(label)

    if len(canonical_keys) < 2:
        raise ValueError(
            "В выборке меньше двух различных структур. Выберите разные соединения."
        )

    mcs = rdFMCS.FindMCS(
        molecules,
        timeout=max(1, min(int(timeout_seconds), 60)),
        atomCompare=rdFMCS.AtomCompare.CompareElements,
        bondCompare=rdFMCS.BondCompare.CompareOrder,
        ringMatchesRingOnly=True,
        completeRingsOnly=True,
        matchValences=True,
        matchChiralTag=True,
    )
    if mcs.canceled:
        raise ValueError(
            "Поиск общего ядра превысил лимит времени. Уменьшите число соединений "
            "или разделите набор на химически более близкие подгруппы."
        )
    if mcs.numAtoms < 2 or mcs.numBonds < 1:
        raise ValueError(
            "Не удалось найти общее ядро достаточного размера. "
            "Проверьте структуры и разделите набор на более близкие подгруппы."
        )

    core_query = Chem.MolFromSmarts(mcs.smartsString)
    if core_query is None:
        raise ValueError("RDKit не смог преобразовать общее ядро в SMARTS.")

    fragments_by_site: dict[int, list[tuple[Any, dict[str, Any]]]] = defaultdict(list)
    bond_types_by_site: dict[int, set[Any]] = defaultdict(set)
    per_compound_fragments: list[dict[int, Any]] = []
    matches_by_compound: list[tuple[int, ...]] = []
    mapping_warnings = []

    for molecule, label in zip(molecules, labels):
        matches = molecule.GetSubstructMatches(
            core_query,
            uniquify=False,
            maxMatches=MAX_SUBSTRUCTURE_MATCHES,
            useChirality=True,
        )
        if not matches:
            raise ValueError(
                f"Общее ядро не сопоставилось с соединением {label.get('compound_id') or 'без ID'}."
            )
        if len(matches) > 1:
            mapping_warnings.append(
                {
                    "compound_id": label.get("compound_id"),
                    "match_count_capped": len(matches),
                    "message": (
                        "У ядра есть несколько симметрийно эквивалентных размещений; "
                        "положение R-групп требует экспертной проверки."
                    ),
                }
            )

        match = matches[0]
        matches_by_compound.append(match)
        replaced = Chem.ReplaceCore(
            molecule,
            core_query,
            match,
            replaceDummies=True,
            labelByIndex=True,
            requireDummyMatch=False,
        )

        compound_fragments: dict[int, str] = {}
        if replaced is not None:
            components = Chem.GetMolFrags(
                replaced,
                asMols=True,
                # ReplaceCore can leave a substituent attached through an
                # aromatic boundary atom. RDKit's eager fragment sanitization
                # rejects that intermediate before the wildcard is relabelled.
                # MolToSmiles below canonicalizes valid extracted fragments.
                sanitizeFrags=False,
            )
            for fragment in components:
                dummies = [
                    atom for atom in fragment.GetAtoms()
                    if atom.GetAtomicNum() == 0
                ]
                if not dummies:
                    continue
                if len(dummies) != 1:
                    sites = sorted({atom.GetIsotope() for atom in dummies})
                    raise ValueError(
                        "Обнаружен заместитель, который связывает несколько точек "
                        f"общего ядра (core atom indices: {sites}). "
                        "Такой мостиковый фрагмент нельзя безопасно представить "
                        "как независимые R-группы в текущей версии."
                    )

                dummy = dummies[0]
                core_site = int(dummy.GetIsotope())
                if core_site < 0 or core_site >= core_query.GetNumAtoms():
                    raise ValueError("RDKit вернул некорректный индекс точки замещения.")
                if core_site in compound_fragments:
                    raise ValueError(
                        "В одном соединении обнаружено несколько заместителей "
                        f"в одной точке ядра (core atom index {core_site})."
                    )

                neighbor = dummy.GetNeighbors()[0]
                attachment_bond = fragment.GetBondBetweenAtoms(
                    dummy.GetIdx(), neighbor.GetIdx()
                )
                bond_types_by_site[core_site].add(attachment_bond.GetBondType())
                fragments_by_site[core_site].append((fragment, label))
                compound_fragments[core_site] = fragment

        per_compound_fragments.append(compound_fragments)

    reference_signature = [
        (
            molecules[0].GetAtomWithIdx(matches_by_compound[0][index]).GetAtomicNum(),
            molecules[0].GetAtomWithIdx(matches_by_compound[0][index]).GetFormalCharge(),
            molecules[0].GetAtomWithIdx(matches_by_compound[0][index]).GetIsAromatic(),
            molecules[0].GetAtomWithIdx(matches_by_compound[0][index]).GetIsotope(),
        )
        for index in range(core_query.GetNumAtoms())
    ]
    for molecule, match in zip(molecules[1:], matches_by_compound[1:]):
        current_signature = [
            (
                molecule.GetAtomWithIdx(match[index]).GetAtomicNum(),
                molecule.GetAtomWithIdx(match[index]).GetFormalCharge(),
                molecule.GetAtomWithIdx(match[index]).GetIsAromatic(),
                molecule.GetAtomWithIdx(match[index]).GetIsotope(),
            )
            for index in range(core_query.GetNumAtoms())
        ]
        if current_signature != reference_signature:
            raise ValueError(
                "В общем ядре различаются формальный заряд, ароматичность или изотопный состав. "
                "Разделите соединения на совместимые подгруппы и проверьте структуры."
            )

    sites = sorted(fragments_by_site)
    if not sites:
        raise ValueError(
            "Общее ядро совпадает с полными структурами: переменные заместители не найдены."
        )

    for core_site, bond_types in bond_types_by_site.items():
        if len(bond_types) != 1:
            names = sorted(str(value) for value in bond_types)
            raise ValueError(
                f"В точке R общего ядра обнаружены разные типы связи: {names}. "
                "Нужна отдельная химическая проверка."
            )

    site_to_r_number = {
        core_site: index
        for index, core_site in enumerate(sites, start=1)
    }

    r_group_options = []
    site_variant_index: dict[int, dict[str, dict[str, Any]]] = {}
    for core_site in sites:
        r_number = site_to_r_number[core_site]
        variant_map: dict[str, dict[str, Any]] = {}

        for fragment, label in fragments_by_site[core_site]:
            smiles = _fragment_smiles(fragment, r_number, Chem)
            variant = variant_map.setdefault(
                smiles,
                {
                    "label": f"R{r_number}-{len(variant_map) + 1}",
                    "smiles": smiles,
                    "is_hydrogen": False,
                    "supporting_compounds": [],
                },
            )
            variant["supporting_compounds"].append(
                {
                    "record_id": label.get("record_id"),
                    "compound_id": label.get("compound_id"),
                    "compound_number": label.get("compound_number"),
                    "original_ids": label.get("original_ids", []),
                }
            )

        # A missing side chain is called R=H only if the corresponding core atom
        # actually carries hydrogen in that selected molecule.
        for molecule, label, fragment_map in zip(
            molecules, labels, per_compound_fragments
        ):
            if core_site in fragment_map:
                continue
            match = molecule.GetSubstructMatch(core_query, useChirality=True)
            if not match:
                raise ValueError("Не удалось восстановить размещение общего ядра.")
            core_atom = molecule.GetAtomWithIdx(match[core_site])
            if core_atom.GetTotalNumHs() <= 0:
                raise ValueError(
                    f"В соединении {label.get('compound_id') or 'без ID'} "
                    f"в точке R{r_number} нет заместителя, но нет и атома H. "
                    "Текущее представление не может безопасно закодировать этот вариант."
                )
            variant = variant_map.setdefault(
                "H",
                {
                    "label": f"R{r_number}-H",
                    "smiles": "H",
                    "is_hydrogen": True,
                    "supporting_compounds": [],
                },
            )
            variant["supporting_compounds"].append(
                {
                    "record_id": label.get("record_id"),
                    "compound_id": label.get("compound_id"),
                    "compound_number": label.get("compound_number"),
                    "original_ids": label.get("original_ids", []),
                }
            )

        site_variant_index[core_site] = variant_map
        r_group_options.append(
            {
                "r_group": f"R{r_number}",
                "core_atom_index": core_site,
                "attachment_bond": str(next(iter(bond_types_by_site[core_site]))),
                "observed_options": list(variant_map.values()),
            }
        )

    # Add mapped wildcard atoms to the MCS query to produce a labelled scaffold SMARTS.
    editable_core = Chem.RWMol(core_query)
    for core_site in sites:
        r_number = site_to_r_number[core_site]
        wildcard = Chem.AtomFromSmarts(f"[*:{r_number}]")
        wildcard_index = editable_core.AddAtom(wildcard)
        editable_core.AddBond(
            core_site,
            wildcard_index,
            next(iter(bond_types_by_site[core_site])),
        )
    scaffold_smarts = Chem.MolToSmarts(editable_core.GetMol())

    observed_patterns: dict[str, dict[str, Any]] = {}
    for label, fragment_map in zip(labels, per_compound_fragments):
        substituents = {}
        for core_site in sites:
            r_name = f"R{site_to_r_number[core_site]}"
            if core_site in fragment_map:
                substituents[r_name] = _fragment_smiles(
                    fragment_map[core_site],
                    site_to_r_number[core_site],
                    Chem,
                )
            else:
                substituents[r_name] = "H"

        pattern_key = "|".join(
            f"{key}={substituents[key]}" for key in sorted(substituents)
        )
        pattern = observed_patterns.setdefault(
            pattern_key,
            {
                "pattern": substituents,
                "supporting_compounds": [],
            },
        )
        pattern["supporting_compounds"].append(
            {
                "record_id": label.get("record_id"),
                "compound_id": label.get("compound_id"),
                "compound_number": label.get("compound_number"),
                "original_ids": label.get("original_ids", []),
                "canonical_smiles": label["canonical_smiles"],
            }
        )

    observed_pattern_list = list(observed_patterns.values())
    group_names = [group["r_group"] for group in r_group_options]
    observed_pattern_keys = {
        tuple((name, pattern["pattern"].get(name)) for name in group_names)
        for pattern in observed_pattern_list
    }
    choices_by_group = [
        [option["smiles"] for option in group["observed_options"]]
        for group in r_group_options
    ]
    possible_combination_count = prod(len(choices) for choices in choices_by_group)
    unsupported_combination_count = max(
        0, possible_combination_count - len(observed_pattern_keys)
    )
    unsupported_pattern_examples = []
    if unsupported_combination_count:
        for values in product(*choices_by_group):
            candidate = dict(zip(group_names, values))
            key = tuple((name, candidate[name]) for name in group_names)
            if key not in observed_pattern_keys:
                unsupported_pattern_examples.append(candidate)
                if len(unsupported_pattern_examples) >= MAX_UNSUPPORTED_PATTERN_EXAMPLES:
                    break

    observed_only_variant = {
        "id": "observed_combinations_only",
        "title": "Узкий вариант: только экспериментально наблюдавшиеся комбинации",
        "scope_expression": (
            f"{scaffold_smarts}; разрешены только комбинации из таблицы "
            "экспериментально представленных вариантов R-групп"
        ),
        "combination_count": len(observed_pattern_keys),
        "directly_observed_combination_count": len(observed_pattern_keys),
        "unobserved_combination_count": 0,
        "dataset_observation_fraction": 1.0,
        "independent_r_group_choices": False,
        "allowed_patterns": observed_pattern_list,
        "support_note": (
            "Каждая разрешённая комбинация прямо представлена выбранными записями. "
            "Это не заключение о юридической достаточности раскрытия."
        ),
    }
    independent_choices_variant = {
        "id": "independent_observed_r_groups",
        "title": "Широкий вариант: независимый выбор каждого R без ограничений на пары",
        "scope_expression": (
            f"{scaffold_smarts}; "
            + "; ".join(
                f"{group['r_group']} ∈ "
                "{"
                + ", ".join(
                    option["smiles"] for option in group["observed_options"]
                )
                + "}"
                for group in r_group_options
            )
            + "; выборы R-групп независимы"
        ),
        "combination_count": possible_combination_count,
        "directly_observed_combination_count": len(observed_pattern_keys),
        "unobserved_combination_count": unsupported_combination_count,
        "dataset_observation_fraction": (
            len(observed_pattern_keys) / possible_combination_count
            if possible_combination_count
            else 0.0
        ),
        "independent_r_group_choices": True,
        "allowed_patterns": None,
        "unobserved_pattern_examples": unsupported_pattern_examples,
        "unobserved_examples_truncated": (
            unsupported_combination_count > len(unsupported_pattern_examples)
        ),
        "support_note": (
            "Каждая отдельная R-группа наблюдалась в наборе, но комбинации без "
            "прямой экспериментальной записи не подтверждены как совместимые. "
            "Доля отражает только покрытие комбинаций в данном наборе; химическая "
            "совместимость всех комбинаций отдельно не проверялась."
        ),
    }
    scope_variants = [observed_only_variant, independent_choices_variant]

    warnings = [
        "Результат является вычислительным черновиком, а не юридически проверенной формулой Маркуша.",
        "MCS и R-группы требуют проверки химиком; SMARTS не заменяет патентное описание и формулу изобретения.",
        "Подтверждены только перечисленные экспериментальные комбинации заместителей. Все возможные перекрёстные комбинации этим набором не подтверждаются.",
        "Единая формула может требовать отдельной проверки таутомерии, солей, стереохимии, валентности и допустимости вариантов.",
    ]
    if unsupported_combination_count:
        warnings.append(
            f"Независимый широкий вариант содержит {unsupported_combination_count} "
            "сочетаний R-групп без прямого экспериментального подтверждения в наборе."
        )
    if mapping_warnings:
        warnings.append(
            "У некоторых молекул несколько симметрийно эквивалентных размещений ядра; "
            "проверить привязку R-групп к позициям."
        )

    return {
        "status": "draft_requires_expert_review",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rdkit_version": rdBase.rdkitVersion,
        "method": {
            "algorithm": "RDKit rdFMCS",
            "atom_compare": "element",
            "bond_compare": "bond_order",
            "ring_matches_ring_only": True,
            "complete_rings_only": True,
            "match_valences": True,
            "match_chiral_tag": True,
            "timeout_seconds": max(1, min(int(timeout_seconds), 60)),
            "mcs_atoms": int(mcs.numAtoms),
            "mcs_bonds": int(mcs.numBonds),
        },
        "selected_compounds": labels,
        "scaffold_smarts": scaffold_smarts,
        "r_group_options": r_group_options,
        "observed_compound_patterns": observed_pattern_list,
        "scope_variants": scope_variants,
        "experimental_support": {
            "selected_compound_count": len(labels),
            "distinct_structure_count": len(canonical_keys),
            "observed_pattern_count": len(observed_patterns),
            "possible_independent_combination_count": possible_combination_count,
            "unobserved_independent_combination_count": unsupported_combination_count,
            "scope_variant_count": len(scope_variants),
            "scope_note": (
                "Поддержка относится только к сохранённым соединениям и "
                "перечисленным сочетаниям R-групп. Непроверенные комбинации "
                "не считаются экспериментально подтверждёнными."
            ),
        },
        "mapping_warnings": mapping_warnings,
        "warnings": warnings,
    }
