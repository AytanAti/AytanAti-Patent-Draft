from io import BytesIO

import pytest

pytest.importorskip("rdkit")

from modules.chemistry.markush_analysis import build_markush_proposal
from modules.chemistry.registry import sdf_records_to_compound_records
from modules.chemistry.sdf_reader import read_sdf
from scripts.generate_synthetic_demo import build_csv, build_sdf


def test_synthetic_demo_files_build_unambiguous_markush(tmp_path):
    sdf_path = tmp_path / "SYNTHETIC_DEMO_compounds.sdf"
    csv_path = tmp_path / "SYNTHETIC_DEMO_activity.csv"
    build_sdf(sdf_path)
    build_csv(csv_path)

    sdf_records = read_sdf(BytesIO(sdf_path.read_bytes()))
    assert len(sdf_records) == 3
    assert [record["original_ids"][0] for record in sdf_records] == [
        "SAMPLE-1",
        "SAMPLE-2",
        "SAMPLE-3",
    ]
    assert all(
        "SYNTHETIC FIXTURE - NOT EXPERIMENTAL DATA" in record["source_properties"]
        for record in sdf_records
    )

    compound_records = sdf_records_to_compound_records(
        sdf_records,
        source_file_id="synthetic-demo-file",
        source_file_name=sdf_path.name,
    )
    proposal = build_markush_proposal(compound_records)

    assert proposal["experimental_support"]["selected_compound_count"] == 3
    assert proposal["mapping_warnings"] == []
    assert len(proposal["r_group_options"]) == 2
    assert [
        len(group["observed_options"]) for group in proposal["r_group_options"]
    ] == [3, 3]
    assert len(proposal["observed_compound_patterns"]) == 3
    assert (
        "SYNTHETIC FIXTURE - NOT EXPERIMENTAL DATA"
        in csv_path.read_text(encoding="utf-8")
    )
