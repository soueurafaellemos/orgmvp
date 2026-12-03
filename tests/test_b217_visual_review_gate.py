from __future__ import annotations

from types import SimpleNamespace

from media_library import fetch_primary_media_assets


class FakeQuery:
    def __init__(self, records):
        self.records = list(records)

    def select(self, *a):
        return self

    def eq(self, field, value):
        self.records = [row for row in self.records if row.get(field) == value]
        return self

    def in_(self, field, values):
        self.records = [row for row in self.records if row.get(field) in values]
        return self

    def execute(self):
        return SimpleNamespace(data=list(self.records))


class FakeClient:
    def __init__(self, data):
        self.data = data

    def table(self, name):
        assert name == "media_assets"
        return FakeQuery(self.data)


def _media():
    return [
        {
            "entity_type": "product", "entity_id": "wine", "is_primary": True,
            "auto_generated": True, "metadata": {"review_recommended": True},
            "external_url": "https://example.com/wrong.jpg",
        },
        {
            "entity_type": "product", "entity_id": "moleskine", "is_primary": True,
            "auto_generated": True, "metadata": {"review_status": "approved"},
            "external_url": "https://example.com/reviewed.jpg",
        },
    ]


def test_incident_mode_hides_unverified_auto_generated_wrong_image():
    result = fetch_primary_media_assets(
        FakeClient(_media()),
        [("product", "wine"), ("product", "moleskine")],
        verified_only=True,
    )
    assert ("product", "wine") not in result
    assert ("product", "moleskine") in result


def test_legacy_callers_do_not_change_without_optin():
    result = fetch_primary_media_assets(
        FakeClient(_media()), [("product", "wine"), ("product", "moleskine")]
    )
    assert len(result) == 2


def test_manual_image_still_needs_explicit_review():
    manually_uploaded = {
        "entity_type": "product", "entity_id": "manually-uploaded",
        "is_primary": True, "auto_generated": False, "metadata": {},
        "external_url": "https://example.com/manual.jpg",
    }
    result = fetch_primary_media_assets(
        FakeClient([manually_uploaded]),
        [("product", "manually-uploaded")],
        verified_only=True,
    )
    assert result == {}
