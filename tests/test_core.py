"""Модульні тести ключових функцій. Запуск із кореня проєкту:
    python -m unittest tests.test_core -v
Мовна модель і PDF не потрібні: зовнішні виклики замінено заглушками."""
import json
import unittest
from unittest import mock

from src import custom
from src.agent import merge, missing_fields, rank_pages
from src.baseline import _kb, rules_from_pages
from src.extractor import _evidence_ok, _tokens, verify_evidence
from src.schema import DatasheetData, ParamValue

PAGE = "Operating Voltage: 1.8 - 5.5V for ATmega328P. 23 Programmable I/O Lines."


def empty() -> DatasheetData:
    names = [n for n in DatasheetData.model_fields if n != "device_name"]
    return DatasheetData(**{n: ParamValue(found=False) for n in names})


class TestVerifier(unittest.TestCase):
    def test_real_quote_is_confirmed(self):
        self.assertTrue(_evidence_ok("1.8 - 5.5V for ATmega328P", _tokens(PAGE)))

    def test_invented_quote_is_rejected(self):
        self.assertFalse(_evidence_ok("operating voltage 3.0 - 3.6V", _tokens(PAGE)))

    def test_ellipsis_fragments(self):
        self.assertTrue(_evidence_ok("Operating Voltage ... 5.5V", _tokens(PAGE)))

    def test_verify_marks_unconfirmed_value(self):
        data = empty()
        data.supply_voltage_min = ParamValue(
            found=True, value=3.0, unit="V", page=1, evidence="supply 3.0 - 3.6V")
        pages = [{"page": 1, "text": PAGE}]
        verify_evidence(data, pages)
        self.assertFalse(data.supply_voltage_min.found)
        self.assertTrue(data.supply_voltage_min.evidence.startswith("[НЕ ПІДТВЕРДЖЕНО]"))


class TestAgentHelpers(unittest.TestCase):
    def test_merge_keeps_better_status(self):
        base, new = empty(), empty()
        new.sram = ParamValue(found=True, value=2, unit="KB", page=1, evidence="2K SRAM")
        merged = merge(base, new)
        self.assertTrue(merged.sram.found)
        self.assertIn("flash_memory", missing_fields(merged))
        self.assertNotIn("sram", missing_fields(merged))

    def test_unconfirmed_does_not_replace_confirmed(self):
        base, new = empty(), empty()
        base.sram = ParamValue(found=True, value=2, unit="KB", page=1, evidence="2K SRAM")
        new.sram = ParamValue(found=False, value=4, unit="KB", page=2, evidence="[НЕ ПІДТВЕРДЖЕНО] x")
        self.assertEqual(merge(base, new).sram.value, 2)

    def test_rank_pages_prefers_keyword_pages(self):
        texts = ["lorem ipsum", "Supply voltage, clock MHz, flash, SRAM, temperature", "other"]
        self.assertEqual(rank_pages(texts)[0], 2)


class TestCustomHelpers(unittest.TestCase):
    def test_pages_spec(self):
        self.assertEqual(custom.parse_pages_spec("11-12"), [11, 12])
        self.assertEqual(custom.parse_pages_spec("3,5,8-9"), [3, 5, 8, 9])

    def test_rank_by_queries(self):
        texts = ["nothing here", "maximum clock frequency 20 MHz"]
        self.assertEqual(custom.rank_by_queries(texts, ["clock frequency"]), [2])

    def _reply(self, status_found=True):
        return json.dumps({"items": [{"query": "q", "found": status_found, "value": "20",
                                      "unit": "MHz", "page": 1, "evidence": "x"}]})

    def test_small_scan_is_read_entirely(self):
        with mock.patch.object(custom, "inspect_pdf", return_value=(5, "scan", [""] * 5)), \
             mock.patch.object(custom, "auto_rotation", return_value=0), \
             mock.patch.object(custom, "render_page", return_value=b"png"), \
             mock.patch.object(custom, "ask_with_images", return_value=self._reply()):
            res = custom.run_custom("x.pdf", ["q"], log=lambda m: None)
        self.assertEqual(res["pages_read"], [1, 2, 3, 4, 5])
        self.assertEqual(res["items"][0].status, "з зображення, перевірте вручну")

    def test_big_scan_requires_pages(self):
        with mock.patch.object(custom, "inspect_pdf", return_value=(30, "scan", [""] * 30)):
            res = custom.run_custom("x.pdf", ["q"], log=lambda m: None)
        self.assertEqual(res["items"], [])

    def test_text_without_matches_falls_back_to_first_pages(self):
        pages = lambda p, b: [{"page": n, "text": "lorem ipsum"} for n in b]
        with mock.patch.object(custom, "inspect_pdf", return_value=(20, "text", ["lorem"] * 20)), \
             mock.patch.object(custom, "english_keywords", return_value=[]), \
             mock.patch.object(custom, "parse_pages", side_effect=pages), \
             mock.patch.object(custom, "call_llm_retry", return_value=self._reply(False)):
            res = custom.run_custom("x.pdf", ["q"], log=lambda m: None)
        self.assertEqual(res["pages_read"], list(range(1, 9)))


class TestBaseline(unittest.TestCase):
    def test_memory_units(self):
        self.assertEqual(_kb("32", "K"), 32)
        self.assertEqual(_kb("1", "M"), 1024)
        self.assertEqual(_kb("512", None), 0.5)

    def test_rules_find_basic_parameters(self):
        text = ("Supply voltage 1.8 to 5.5 V. 23 Programmable I/O Lines. "
                "10-bit ADC. 32K Bytes of Flash.")
        data = rules_from_pages([(1, text)])
        self.assertEqual(data.supply_voltage_min.value, 1.8)
        self.assertEqual(data.supply_voltage_max.value, 5.5)
        self.assertEqual(data.gpio_count.value, 23)
        self.assertEqual(data.adc_resolution.value, 10)
        self.assertEqual(data.flash_memory.value, 32)
        self.assertFalse(data.eeprom.found)


if __name__ == "__main__":
    unittest.main()