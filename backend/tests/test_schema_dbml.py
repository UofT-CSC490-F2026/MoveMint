"""The checked-in app schema diagram (data_pipeline/diagrams/app_schema.dbml) matches the models."""

from backend.app import schema_dbml
from backend.app.db import Base


def test_checked_in_dbml_matches_models():
    expected = schema_dbml.render()
    actual = schema_dbml.OUTPUT.read_text(encoding="utf-8")
    assert actual == expected, "app_schema.dbml is stale: run `python -m backend.app.schema_dbml --write`"


def test_every_table_and_foreign_key_is_drawn():
    text = schema_dbml.render()
    for table in Base.metadata.tables.values():
        assert f"Table {table.name} {{" in text
        for key in table.foreign_keys:
            assert f"Ref: {table.name}.{key.parent.name} > {key.column.table.name}.{key.column.name}" in text


def test_main_prints_or_writes(tmp_path, monkeypatch, capsys):
    schema_dbml.main([])
    assert capsys.readouterr().out == schema_dbml.render()
    monkeypatch.setattr(schema_dbml, "OUTPUT", tmp_path / "app.dbml")
    schema_dbml.main(["--write"])
    assert (tmp_path / "app.dbml").read_text(encoding="utf-8") == schema_dbml.render()
