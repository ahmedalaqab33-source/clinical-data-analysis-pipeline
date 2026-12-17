import json
from pathlib import Path

import pandas as pd
import pytest

from main import load_data, preprocess_data, quality_report, run


def test_preprocess_and_quality_report():
    frame = pd.DataFrame({" Patient ID ": [1, 1, 2], "Outcome (%)": [5, 5, None]})
    cleaned, removed = preprocess_data(frame, drop_exact_duplicates=True)
    assert cleaned.columns.tolist() == ["patient_id", "outcome"]
    assert len(cleaned) == 2
    assert removed == 1
    assert quality_report(cleaned, removed)["missing_values_by_column"]["outcome"] == 1


def test_duplicate_standardised_columns_are_rejected():
    frame = pd.DataFrame([[1, 2]], columns=["Patient ID", "patient_id"])
    with pytest.raises(ValueError, match="duplicate"):
        preprocess_data(frame)


def test_empty_input_is_rejected(tmp_path: Path):
    source = tmp_path / "empty.csv"
    source.write_text("a,b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no data rows"):
        load_data(source)


def test_smoke_run_writes_expected_outputs(tmp_path: Path):
    source = tmp_path / "input.csv"
    pd.DataFrame({"age": [30, 40], "outcome": [0, 1]}).to_csv(source, index=False)
    output = tmp_path / "outputs"
    run(source, output)
    assert (output / "descriptive_summary.csv").is_file()
    assert (output / "quality_control.json").is_file()


@pytest.mark.parametrize("drop,expected_rows,removed", [(False, 3, 0), (True, 2, 1)])
def test_duplicate_policy_preserves_observations_by_default(tmp_path, drop, expected_rows, removed):
    source = tmp_path / "repeated.csv"
    source.write_text("age,outcome\n30,1\n30,1\n40,0\n", encoding="utf-8")
    original = source.read_bytes()
    output = tmp_path / "outputs"
    run(source, output, drop_exact_duplicates=drop)
    report = json.loads((output / "quality_control.json").read_text())
    assert report["rows_before_preprocessing"] == 3
    assert report["rows_after_preprocessing"] == expected_rows
    assert report["exact_duplicate_rows_detected"] == 1
    assert report["duplicates_removed"] == removed
    assert report["duplicate_policy"] == ("drop_exact" if drop else "preserve")
    assert source.read_bytes() == original


@pytest.mark.parametrize("header", ["age,age", "Age, age ", "age,!!!"])
def test_invalid_csv_headers_are_rejected_before_pandas_renames_them(tmp_path, header):
    source = tmp_path / "bad.csv"
    source.write_text(header + "\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate|empty"):
        load_data(source)


def test_default_reports_exclude_categorical_and_numeric_values(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("label,record_id\nAUDIT_FAKE_A,812345\nAUDIT_FAKE_A,812346\n")
    output = tmp_path / "reports"
    run(source, output)
    for report in output.iterdir():
        text = report.read_text()
        assert "AUDIT_FAKE_A" not in text
        assert "812345" not in text
    summary = pd.read_csv(output / "descriptive_summary.csv", index_col=0)
    assert list(summary.columns) == ["observed", "missing"]
    assert summary.loc["label", "observed"] == 2


def test_numeric_is_explicit_and_limited_to_selected_fields(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("score,other\n" + "".join(f"{i},50\n" for i in range(10)))
    output = tmp_path / "reports"
    run(source, output, numeric_columns=("score",))
    summary = pd.read_csv(output / "descriptive_summary.csv", index_col=0)
    assert summary.loc["score", "mean"] == 4.5
    assert pd.isna(summary.loc["other", "mean"])
    assert set(summary.columns) == {"observed", "missing", "mean", "sd"}


@pytest.mark.parametrize("field", ["label", "record_id", "absent", "sparse"])
def test_reject_unsafe_or_unknown_numeric_selection(tmp_path, field):
    source = tmp_path / "input.csv"
    source.write_text("label,record_id,sparse\n" + "text,10,2\n" * 9 + "text,11,\n")
    output = tmp_path / "reports"
    with pytest.raises(ValueError):
        run(source, output, numeric_columns=(field,))
    assert not output.exists()


def test_output_cannot_replace_source(tmp_path):
    source = tmp_path / "descriptive_summary.csv"
    source.write_text("value\n3\n")
    with pytest.raises(ValueError, match="overwrite"):
        run(source, tmp_path)
    assert source.read_text() == "value\n3\n"
