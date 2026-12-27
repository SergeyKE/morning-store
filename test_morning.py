import csv
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

import morning as m


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.csv = self.root / "sales.csv"
        self.data = (m.ROOT / "sales.csv").read_text(encoding="utf-8")
        self.csv.write_text(self.data, encoding="utf-8")
        (self.root / "cases.csv").write_bytes((m.ROOT / "cases.csv").read_bytes())

    def test_priority_leave_one_out(self):
        with (m.ROOT / "cases.csv").open(encoding="utf-8") as file:
            cases = [list(map(int, row.values())) for row in csv.DictReader(file)]
        correct = sum(m.priority(cases[:i] + cases[i+1:], *case[:3]) == case[3]
                      for i, case in enumerate(cases))
        self.assertGreaterEqual(correct, 17)
        self.assertEqual(m.priority(cases, 20, 5, 50), 3)

    def test_reference(self):
        _, full, short = m.report(self.csv)
        self.assertEqual(full, short)
        self.assertIn("4 из 12", short)
        self.assertEqual([line.split(" · ")[1] for line in short.splitlines() if " · " in line],
                         ["LED-04", "BOX-01", "MAT-03", "CUP-02"])
        for fact in ("480 ₽", "1.8 дн.", "22.2%", "с 22 до 11 (-50%)", "22.0%"):
            self.assertIn(fact, short)
        self.assertNotIn("убыт", short.lower())

    def test_limits(self):
        _, products = m.read_sales(self.csv)
        cases = [[20, 10, 0, 1]] * 3
        for sku in ("RUG-06", "VASE-07"):
            self.assertIsNone(m.analyze(sku, products[sku], cases))
        rows = [("Тест", 10, 100, 0, 100)] * 2 + [("Тест", 7, 100, 0, 100)]
        self.assertIn("-30%", m.analyze("A", rows, cases)[2])

    def test_no_sales(self):
        rows = [("Тест", 0, 0, 0, 1)] * 3
        self.assertIsNone(m.analyze("A", rows, []))
        rows[-1] = ("Тест", 0, 0, 0, 0)
        self.assertEqual(m.analyze("A", rows, [])[0], 4)

    def test_invalid_export(self):
        for bad in (self.data + self.data.splitlines()[1], self.data.rsplit("\n", 2)[0],
                    self.data.replace(",27,", ",-1,"), self.data.replace("10-06", "10-09")):
            self.csv.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                m.report(self.csv)

    def test_top_five(self):
        rows = [self.data.splitlines()[0]]
        for line in self.data.splitlines()[1:]:
            rows.append(line.rsplit(",", 1)[0] + ",0")
        self.csv.write_text("\n".join(rows), encoding="utf-8")
        _, full, short = m.report(self.csv)
        self.assertEqual(full.count(" · "), 12)
        self.assertEqual(short.count(" · "), 5)
        self.assertIn("Ещё 7", short)

    def test_telegram_demo(self):
        updates = [{"message": {"text": "abc", "from": {"id": 42}, "chat": {"type": "private", "id": 42}}},
                   {"message": {"text": "other", "chat": {"type": "private", "id": 43}}}]
        replies = [io.BytesIO(json.dumps(dict(ok=True, result=r)).encode())
                   for r in (updates, {"message_id": 1, "chat": {"type": "private", "id": 42}})]
        with (patch.object(m, "ROOT", self.root), patch.object(sys, "argv", ["morning.py", "--send"]),
              patch.dict(m.os.environ, {"TELEGRAM_BOT_TOKEN": "123:fake"}, clear=True),
              patch("builtins.input", return_value=""), patch.object(m.secrets, "token_hex", return_value="abc"),
              patch.object(m, "urlopen", side_effect=replies) as api, patch("sys.stdout", io.StringIO())):
            m.main()
        req = api.call_args.args[0]
        self.assertTrue(req.full_url.endswith("/sendMessage"))
        self.assertEqual(req.get_method(), "POST")
        saved = (self.root / "reports" / "2026-10-07.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(json.loads(req.data), {"chat_id": "42", "text": saved, "protect_content": True})

    def test_strangers_cannot_request_report(self):
        updates = [{"message": {"text": text, "from": {"id": 8}, "chat": {"type": kind, "id": chat}}}
                   for text, kind, chat in [("/start", "private", 8), ("/report", "private", 8),
                                            ("abc", "group", -5), ("abc", "private", 10)]]
        with (patch("builtins.input", return_value=""), patch.object(m.secrets, "token_hex", return_value="abc"),
              patch.object(m, "telegram", return_value=updates) as api):
            with self.assertRaises(ValueError):
                m.private_chat("123:fake")
            with self.assertRaises(ValueError):
                m.send("test", "123:fake", "-5")
            api.assert_called_once_with("123:fake", "getUpdates", {"timeout": 2})

    def test_fixed_recipient(self):
        with patch.object(m, "telegram", return_value={"message_id": 1, "chat": {"type": "private", "id": 99}}) as api:
            with self.assertRaises(ValueError):
                m.send("test", "123:fake", "42")
            self.assertEqual(api.call_args.args[2]["chat_id"], "42")

    def test_failed_delivery(self):
        for failure in (URLError("123:fake"), io.BytesIO(b'{"ok":false}')):
            with patch.object(m, "urlopen", side_effect=[failure]), self.assertRaises(ValueError) as err:
                m.send("test", "123:fake", "42")
            self.assertNotIn("fake", str(err.exception))
