"""Provider registry metadata (v3 Wave 2)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from constants import PROVIDER_GOOGLE_FREE, PROVIDERS_NEED_API_KEY
from provider_registry import (
    all_provider_specs,
    get_provider_spec,
    providers_needing_api_key,
    user_visible_repr,
)
from providers.adapters import build_translation_backends


class TestProviderRegistry(unittest.TestCase):
    def test_registry_has_ten_rows(self):
        specs = all_provider_specs()
        self.assertEqual(len(specs), 10)
        self.assertEqual(len({s.id for s in specs}), 10)

    def test_google_free_has_no_key_url(self):
        spec = get_provider_spec(PROVIDER_GOOGLE_FREE)
        assert spec is not None
        self.assertFalse(spec.needs_api_key)
        self.assertIsNone(spec.get_api_key_url)

    def test_endpoints_not_in_user_visible_repr(self):
        for spec in all_provider_specs():
            text = user_visible_repr(spec)
            self.assertNotIn("http", text.lower())
            self.assertNotIn(spec.endpoint_base, text)

    def test_all_keyed_providers_in_needs_api_key(self):
        keyed = {s.id for s in all_provider_specs() if s.needs_api_key}
        self.assertEqual(set(providers_needing_api_key()), keyed)
        self.assertEqual(len(PROVIDERS_NEED_API_KEY), 9)

    def test_build_backends_for_all_ids(self):
        backends = build_translation_backends()
        self.assertEqual(len(backends), 10)
        for spec in all_provider_specs():
            self.assertIn(spec.id, backends)
            self.assertIsNotNone(backends[spec.id])


if __name__ == "__main__":
    unittest.main()