"""Epitaph store protocol against an in-memory gateway stand-in (T16-T19, T37). Test-only fakes."""
import unittest

from tests.fakes import FakePineconeGateway
from worker.epitaph import epitaph_sha256
from worker.gateway import GatewayClient, GatewayError, RouteNotAllowed, with_retries
from worker.memory import EpitaphStore, MemoryConflict, MemoryVerificationError, pinecone_routes

NS = "ashes-run-0001-test"


def store(**kw):
    gw = FakePineconeGateway(**{k: v for k, v in kw.items() if k in ("fetch_supported", "lag_reads")})
    mode = kw.get("read_mode", "fetch")
    return EpitaphStore(gw, "ashes-memory", 8, read_mode=mode, sleep=lambda s: None), gw


class TestEpitaphStore(unittest.TestCase):
    def test_save_and_exact_read(self):
        s, gw = store()
        res = s.save_verified(NS, 1, "Brass key in basement.", "ok")
        self.assertTrue(res["wrote"])
        self.assertTrue(res["verified"])
        self.assertEqual(res["record_id"], "life-0001")
        recs = s.read_verified(NS, [(1, epitaph_sha256("Brass key in basement."))])
        self.assertEqual(recs, [(1, "Brass key in basement.", "ok")])
        meta = gw.ns[NS]["life-0001"]["metadata"]
        self.assertEqual(set(meta), {"schema_version", "life", "text", "sha256", "status"})
        self.assertEqual(gw.ns[NS]["life-0001"]["values"][0], 1.0)

    def test_filter_mode_when_fetch_unavailable(self):
        s, gw = store(fetch_supported=False, read_mode="filter")
        s.save_verified(NS, 1, "Avoid the oven.", "ok")
        s.save_verified(NS, 2, "Code starts 41.", "ok")
        recs = s.read_verified(NS, [(2, epitaph_sha256("Code starts 41.")), (1, epitaph_sha256("Avoid the oven."))])
        self.assertEqual([r[0] for r in recs], [1, 2])

    def test_similarity_only_mode_refused(self):
        with self.assertRaises(ValueError):
            EpitaphStore(FakePineconeGateway(), "ashes-memory", 8, read_mode="similarity")

    def test_T16_identical_rewrite_idempotent_different_halts(self):
        s, gw = store()
        s.save_verified(NS, 1, "Avoid the oven.", "ok")
        again = s.save_verified(NS, 1, "Avoid the oven.", "ok")
        self.assertFalse(again["wrote"])
        with self.assertRaises(MemoryConflict):
            s.save_verified(NS, 1, "Trust the oven.", "ok")
        self.assertEqual(gw.ns[NS]["life-0001"]["metadata"]["text"], "Avoid the oven.")

    def test_T17_namespaces_isolated(self):
        s, gw = store()
        s.save_verified("ashes-run-aaaa", 1, "From run A.", "ok")
        with self.assertRaises(MemoryVerificationError):
            s.read_verified("ashes-run-bbbb", [(1, None)], attempts=2)

    def test_T18_order_and_only_text(self):
        s, gw = store()
        for n, t in [(2, "second"), (1, "first"), (3, "third")]:
            s.save_verified(NS, n, t, "ok")
        recs = s.read_verified(NS, [(3, None), (1, None), (2, None)])
        self.assertEqual([(n, t) for n, t, _ in recs], [(1, "first"), (2, "second"), (3, "third")])

    def test_empty_epitaph_record(self):
        s, gw = store()
        s.save_verified(NS, 1, "", "empty")
        self.assertEqual(s.read_verified(NS, [(1, epitaph_sha256(""))]), [(1, "", "empty")])
        with self.assertRaises(ValueError):
            s.build_record(1, "text", "empty")

    def test_T37_stale_then_consistent(self):
        s, gw = store(lag_reads=2)
        s.upsert(NS, s.build_record(1, "eventually", "ok"))
        self.assertEqual(s.read_verified(NS, [(1, None)])[0][1], "eventually")

    def test_T37_missing_record_pauses(self):
        s, gw = store()
        with self.assertRaises(MemoryVerificationError):
            s.read_verified(NS, [(1, None)], attempts=3)

    def test_hash_mismatch_with_ledger(self):
        s, gw = store()
        s.save_verified(NS, 1, "real text", "ok")
        with self.assertRaises(MemoryVerificationError):
            s.read_verified(NS, [(1, epitaph_sha256("other text"))], attempts=1)

    def test_tampered_record_detected(self):
        s, gw = store()
        s.save_verified(NS, 1, "real text", "ok")
        gw.ns[NS]["life-0001"]["metadata"]["text"] = "edited"
        with self.assertRaises(MemoryVerificationError):
            s.read_verified(NS, [(1, None)], attempts=1)

    def test_bad_namespace_rejected(self):
        s, gw = store()
        with self.assertRaises(ValueError):
            s.read_verified("other/ns", [(1, None)])


class TestGatewayClient(unittest.TestCase):
    def test_T36_unauthorized_route_denied_before_network(self):
        calls = []
        gw = GatewayClient("https://api.sprites.dev/v1/gateway/pinecone/conn_abc123",
                           pinecone_routes("ashes-memory"), opener=lambda *a, **k: calls.append(a))
        for method, path in [("DELETE", "/indexes/ashes-memory"), ("POST", "/indexes/other/query"),
                             ("GET", "/../admin"), ("POST", "/indexes/ashes-memory/vectors/delete"),
                             ("GET", "//evil.example/x"), ("POST", "/indexes/ashes-memory/query/../../x")]:
            with self.assertRaises(RouteNotAllowed):
                gw.request(method, path)
        self.assertEqual(calls, [])

    def test_base_url_must_be_gateway(self):
        for bad in ["https://evil.example/v1/gateway/ollama/x", "http://api.sprites.dev/v1/gateway/ollama/x",
                    "https://api.sprites.dev/v1/other/ollama/x"]:
            with self.assertRaises(ValueError):
                GatewayClient(bad, [])

    def test_T19_bounded_retries(self):
        attempts = []

        def fail():
            attempts.append(1)
            raise GatewayError("rate_limited", 429)
        with self.assertRaises(GatewayError):
            with_retries(fail, attempts=3, sleep=lambda s: None)
        self.assertEqual(len(attempts), 3)

        attempts.clear()

        def denied():
            attempts.append(1)
            raise GatewayError("denied", 403)
        with self.assertRaises(GatewayError):
            with_retries(denied, attempts=3, sleep=lambda s: None)
        self.assertEqual(len(attempts), 1)  # non-transient: no retry


if __name__ == "__main__":
    unittest.main()
