"""Exact-byte append-only registry witnesses for LF and Windows CRLF checkouts.

The protected Git blob is LF, but Windows CI may materialize registry as CRLF.
Neither newline convention permits changing existing historical bytes.
"""
import json
from pathlib import Path

import pytest

from scripts import yoga6_native_reconcile_v1 as reconcile


REGISTRY = Path(__file__).resolve().parents[1] / reconcile.REGISTRY
KEY = reconcile.PACKAGE[reconcile.REGISTRY]


def _witness(eol):
    old_lf = REGISTRY.read_bytes().replace(b"\r\n", b"\n")
    trailer = b"\n  ]\n}\n"
    assert old_lf.endswith(trailer)
    item = dict(json.loads(old_lf)["entries"][-1])
    item["id"] = "YOGA6_INDEPENDENT_CRLF_TEST_APPEND"
    item["signature"] = "YOGA6_INDEPENDENT_CRLF_TEST_APPEND_SIGNATURE"
    new_lf = (old_lf[:-len(trailer)] + b",\n    "
              + json.dumps(item, sort_keys=True).encode("utf-8") + trailer)
    assert len(json.loads(new_lf)["entries"]) == len(json.loads(old_lf)["entries"]) + 1
    return (old_lf.replace(b"\n", eol), new_lf.replace(b"\n", eol))


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"], ids=["LF", "CRLF"])
def test_append_preserves_exact_historical_registry_bytes(eol):
    before, after = _witness(eol)
    reconcile.registry_extension({KEY: before}, {KEY: after})


@pytest.mark.parametrize("change", ["rewrite_prior", "change_newline_convention"])
def test_append_rejects_existing_byte_changes_even_when_json_is_equivalent(change):
    before, after = _witness(b"\r\n")
    if change == "rewrite_prior":
        after = after.replace(b'  "entries"', b'    "entries"', 1)
    else:
        after = after.replace(b"\r\n", b"\n")
    assert json.loads(before)["entries"] == json.loads(after)["entries"][:-1]
    with pytest.raises(reconcile.Held, match="RECONCILE_RULE_OR_APPEND_ONLY_HISTORY_UNVERIFIED"):
        reconcile.registry_extension({KEY: before}, {KEY: after})
