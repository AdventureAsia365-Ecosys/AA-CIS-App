"""AA-1201 (S304, the Web Vitals slice; CIS 522) — the nineteen Web Vitals settings are compiled with the web.dev
defaults, a plain label and a complete EN + VI guide, and the accessors of shared/web_vitals_settings.py return them in
the units the ingest and the admin page use; a poor value edited below its good value reads as the good value. No DB."""
from unittest.mock import patch

from shared import settings
from shared import web_vitals_settings as w

DEFAULTS = {
    w.SAMPLE_PCT: 100, w.INGEST_REQUESTS_PER_MINUTE: 1200, w.INGEST_GLOBAL_PER_MINUTE: 6000, w.MAX_BODY_BYTES: 4096, w.MAX_METRICS_PER_REPORT: 10,
    w.ALLOWED_ORIGIN_HOSTS: ["lumiguides.it.com"], w.MIN_SAMPLES: 5, w.MAX_ROUTES_SHOWN: 200,
    w.LCP_GOOD_MS: 2500, w.LCP_POOR_MS: 4000, w.INP_GOOD_MS: 200, w.INP_POOR_MS: 500, w.CLS_GOOD: 0.1,
    w.CLS_POOR: 0.25, w.FCP_GOOD_MS: 1800, w.FCP_POOR_MS: 3000, w.TTFB_GOOD_MS: 800, w.TTFB_POOR_MS: 1800,
    w.RETENTION_DAYS: 30,
}


def test_every_key_is_compiled_with_its_default_and_a_guide():
    assert set(w.ALL) == set(DEFAULTS) and len(w.ALL) == len(set(w.ALL)) == 19
    for key, default in DEFAULTS.items():
        d = settings.definition(key)
        area = "retention" if key == w.RETENTION_DAYS else "web_vitals"
        approval = "maker_checker" if key == w.RETENTION_DAYS else "single"
        assert (d.app, d.area, d.scope_kind, d.enforced, d.approval, d.env_override) == (
            "cis", area, "platform", True, approval, None), key
        assert d.default_value == default and d.label, key
        if d.value_type == "list":
            assert d.allowed_values is None, key   # free host names
        else:
            assert d.min_value is not None and d.max_value is not None and d.min_value <= default <= d.max_value, key
        guide = settings.guide(key)
        if key == w.SAMPLE_PCT:   # the share decides what CIS stores, not what the apps send (review S304)
            assert "still sent" in d.description and "stored" in guide["en"]["what"], key
        for lang in ("en", "vi"):
            assert all(guide[lang][part] for part in ("what", "raise", "lower", "when", "example")), (key, lang)


def test_accessors_return_the_defaults_in_page_units():
    assert w.sample_pct() == 100.0 and w.ingest_requests_per_minute() == 1200
    assert w.ingest_global_per_minute() == 6000 and w.max_routes_shown() == 200
    assert (w.max_body_bytes(), w.max_metrics_per_report(), w.min_samples(), w.retention_days()) == (4096, 10, 5, 30)
    assert w.allowed_origin_hosts() == ["lumiguides.it.com"]
    t = w.thresholds()
    assert set(t) == set(w.METRICS)
    assert (t["LCP"]["good"], t["LCP"]["poor"], t["LCP"]["unit"]) == (2500.0, 4000.0, "ms")
    assert (t["CLS"]["good"], t["CLS"]["poor"], t["CLS"]["unit"]) == (0.1, 0.25, "")
    assert t["TTFB"]["good_key"] == w.TTFB_GOOD_MS and t["TTFB"]["poor_key"] == w.TTFB_POOR_MS


def test_a_poor_value_below_good_reads_as_good_and_hosts_are_normalised():
    served = {w.INP_GOOD_MS: 300, w.INP_POOR_MS: 250, w.ALLOWED_ORIGIN_HOSTS: [" .Example.ORG ", "", "zz.test"]}
    real = settings.get

    def fake(key, tenant_id=None):
        return served[key] if key in served else real(key, tenant_id)

    with patch.object(settings, "get", side_effect=fake):
        assert (w.thresholds()["INP"]["good"], w.thresholds()["INP"]["poor"]) == (300.0, 300.0)
        assert w.allowed_origin_hosts() == ["example.org", "zz.test"]
