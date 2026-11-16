from __future__ import annotations

import copy
import json

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from referencing.exceptions import Unresolvable

from app.engines.review_protocol import schemas

V = schemas.LATEST_VERSION


def _example(name: str) -> dict:
    return json.loads((schemas.version_dir(V) / "examples" / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", sorted(schemas.version_dir(V).glob("*.schema.json")), ids=lambda p: p.name)
def test_every_schema_is_valid_2020_12(path):
    Draft202012Validator.check_schema(json.loads(path.read_text(encoding="utf-8")))


def test_spec_part9_example_validates_verbatim():
    schemas.validator("review_response").validate(_example("spec_part9_response.json"))


def test_unknown_properties_are_allowed_in_responses():
    doc = _example("spec_part9_response.json")
    doc["x_extra"] = {"anything": True}
    doc["findings"][0]["novel_field"] = "kept"
    schemas.validator("review_response").validate(doc)


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(protocol="XYZ"),
    lambda d: d.update(protocol_version="2.0"),
    lambda d: d.pop("findings"),
    lambda d: d["reviewer"].pop("provider"),
    lambda d: d["findings"][0].pop("claim"),
    lambda d: d["findings"][0].update(severity="catastrophic"),
    lambda d: d["findings"][0].update(finding_id="../../etc"),
    lambda d: d["findings"][0].update(claim="x" * 5001),
])
def test_invalid_responses_rejected(mutate):
    doc = copy.deepcopy(_example("spec_part9_response.json"))
    mutate(doc)
    with pytest.raises(ValidationError):
        schemas.validator("review_response").validate(doc)


def test_finding_validator_validates_single_finding():
    f = _example("spec_part9_response.json")["findings"][0]
    schemas.finding_validator().validate(f)
    bad = dict(f, severity="HIGHEST")
    assert list(schemas.finding_validator().iter_errors(bad))


def test_remote_refs_are_never_retrieved():
    schema = {"$ref": "https://example.com/evil.schema.json"}
    v = Draft202012Validator(schema, registry=schemas._registry(V))
    with pytest.raises(Unresolvable):
        v.validate({})


@pytest.mark.parametrize("version,ok", [("1.0", True), ("1.9", False), ("2.0", False), (1.0, False), ("1", False)])
def test_version_support(version, ok):
    assert schemas.is_supported_version(version) is ok
