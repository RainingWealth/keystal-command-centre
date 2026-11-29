import contextlib
import copy
import fcntl
import hashlib
import http.client
import io
import json
import os
import re
import stat
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pulse.pulse as pulse


HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
CONFIG = FIXTURES / "config.json"
NOW = "2026-11-29T12:00:00+08:00"


class FixtureHTTP:
    """URL-routed fixture responder. It never opens a socket."""

    def __init__(self):
        self.fail_source = None
        self.fail_with = TimeoutError("fixture timeout")
        self.overrides = {}
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        parsed = urlparse(url)
        if "api.clickup.com" in parsed.netloc:
            parts = parsed.path.split("/")
            list_id = parts[4]
            if self.fail_source == "cu:" + list_id:
                raise self.fail_with
            if len(parts) >= 6 and parts[5] == "task":
                page = parse_qs(parsed.query).get("page", ["0"])[0]
                filename = "cu-{}-page{}.json".format(list_id, page)
            else:
                filename = "cu-{}-meta.json".format(list_id)
        elif "api.airtable.com" in parsed.netloc:
            parts = parsed.path.split("/")
            base, table = parts[-2], parts[-1]
            source_id = "at:{}/{}".format(base, table)
            if self.fail_source == source_id:
                raise self.fail_with
            filename = "airtable-leads.json"
        else:
            raise AssertionError("Unexpected fixture URL authority")
        if filename in self.overrides:
            return copy.deepcopy(self.overrides[filename])
        return json.loads((FIXTURES / filename).read_text(encoding="utf-8"))


class PulseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / "out"
        self.fake = FixtureHTTP()
        self.env_patcher = mock.patch.dict(
            os.environ,
            {"CLICKUP_API_TOKEN": "invented-clickup-token", "AIRTABLE_API_KEY": "invented-airtable-token"},
            clear=False,
        )
        self.env_patcher.start()
        self.addCleanup(self.env_patcher.stop)

    def invoke(self, command="sync", fake=None, extra_args=()):
        argv = [command]
        if command in ("sync", "check", "render"):
            argv.extend(["--config", str(CONFIG), "--out", str(self.out)])
        if command == "sync":
            argv.extend(["--now", NOW])
        argv.extend(extra_args)
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(pulse, "http_get_json", fake or self.fake):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = pulse.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def write_config(self, config):
        path = self.root / "config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def sync_with_config(self, config, fake=None):
        path = self.write_config(config)
        return self.invoke("sync", fake=fake, extra_args=("--config", str(path)))

    def read_pulse(self):
        return json.loads((self.out / "pulse.json").read_text(encoding="utf-8"))

    def read_local(self):
        return json.loads((self.out / "local.json").read_text(encoding="utf-8"))

    @staticmethod
    def alias(task_id):
        digest = hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:10].upper()
        return "CU-" + digest

    def find_source(self, pulse_data, source_id):
        return next(row for row in pulse_data["sources"] if row["id"] == source_id)

    def test_status_mapping_is_trimmed_and_case_insensitive(self):
        code, _, err = self.invoke()
        self.assertEqual((code, err), (0, ""))
        data = self.read_pulse()
        record = next(row for row in data["cases"] if row["id"] == self.alias("taskopenoverdue"))
        self.assertEqual(record["stage"], "case in")
        self.assertEqual(record["bucket"], "open")

    def test_unmapped_status_is_local_only_and_counted_in_needs(self):
        self.invoke()
        data = self.read_pulse()
        local = self.read_local()
        alias = self.alias("taskunmapped")
        record = next(row for row in data["cases"] if row["id"] == alias)
        self.assertEqual((record["stage"], record["bucket"]), ("unmapped", "unmapped"))
        self.assertIn("unmapped", {item["code"] for item in data["needs"]})
        self.assertIn("  Private Unmapped Stage  ", local["unmapped"]["cu:10101"])
        pulse_text = (self.out / "pulse.json").read_text(encoding="utf-8")
        self.assertNotIn("Private Unmapped Stage", pulse_text)

    def test_closed_won_and_closed_lost_money_are_separate(self):
        self.invoke()
        data = self.read_pulse()
        insurance = data["totals"]["insurance"]
        self.assertEqual(insurance["cases_won"], 2)
        self.assertEqual(insurance["cases_lost"], 1)
        self.assertEqual(insurance["income_won_unpaid"], 500)
        self.assertEqual(insurance["income_status_unknown"], 125)
        self.assertEqual(insurance["income_outstanding"], 1234.5 + 500)
        self.assertNotEqual(insurance["income_outstanding"], 1234.5 + 500 + 900)

    def test_money_parser_supports_strings_numbers_and_dropdown_forms(self):
        self.invoke()
        records = self.read_pulse()["cases"]
        by_id = {row["id"]: row for row in records}
        submitted = by_id[self.alias("tasksubmitted")]
        pending = by_id[self.alias("taskwonpending")]
        self.assertNotIn(self.alias("taskwonunknown"), by_id)  # won with blank status: totals only, not listed
        no_value = by_id[self.alias("taskopennodue")]
        self.assertEqual(submitted["income"], 1234.5)
        self.assertEqual(submitted["income_status"], "pending")
        self.assertEqual(submitted["size"], 5000)
        self.assertEqual(pending["income"], 500)
        self.assertEqual(pending["income_status"], "pending")
        self.assertIsNone(no_value["income"])
        self.assertIsNone(no_value["size"])

    def test_money_totals_none_coverage_and_lost_exclusion(self):
        self.invoke()
        totals = self.read_pulse()["totals"]
        insurance = totals["insurance"]
        self.assertEqual(insurance["income_submitted"], 1234.5)
        self.assertEqual(insurance["income_won_unpaid"], 500)
        self.assertEqual(insurance["income_outstanding"], 1734.5)
        self.assertEqual(insurance["income_pipeline"], 2000)
        self.assertEqual(insurance["income_coverage"], [2, 3])
        self.assertEqual(insurance["case_size_coverage"], [2, 3])
        self.assertEqual(insurance["case_size_total"], 13000)
        self.assertIsNone(totals["all"]["case_size_total"])
        self.assertEqual(insurance["income_status_unknown"], 125)

        fake = FixtureHTTP()
        for filename in ("cu-10101-page0.json", "cu-10101-page1.json"):
            payload = json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
            for task in payload["tasks"]:
                task["custom_fields"] = []
            fake.overrides[filename] = payload
        self.out = self.root / "empty-money-out"
        self.invoke(fake=fake)
        empty = self.read_pulse()["totals"]["insurance"]
        self.assertIsNone(empty["income_submitted"])
        self.assertIsNone(empty["income_won_unpaid"])
        self.assertIsNone(empty["income_pipeline"])
        self.assertIsNone(empty["income_outstanding"])
        self.assertIsNone(empty["case_size_total"])
        self.assertIsNone(empty["income_status_unknown"])
        self.assertIn({"code": "income_not_set_up", "n": 3, "ids": [
            self.alias("tasksubmitted"), self.alias("taskopenoverdue"), self.alias("taskopennodue")
        ]}, self.read_pulse()["needs"])

    def test_non_counted_business_has_own_totals_but_is_not_in_all(self):
        self.invoke()
        totals = self.read_pulse()["totals"]
        self.assertEqual(totals["gi"]["cases_open"], 1)
        self.assertEqual(totals["all"]["cases_open"], 2)
        self.assertNotEqual(totals["all"]["cases_open"], totals["insurance"]["cases_open"] + totals["gi"]["cases_open"])

    def test_lead_buckets_to_contact_and_staleness(self):
        self.invoke()
        data = self.read_pulse()
        leads = data["leads"]
        self.assertTrue(any(r["bucket"] == "to_review" for r in leads))
        self.assertTrue(any(r["bucket"] == "potential" for r in leads))
        stale_outstanding = next(r for r in leads if r["bucket"] == "outstanding" and r["age_d"] > 30)
        self.assertGreater(stale_outstanding["age_d"], 30)
        insurance = data["totals"]["insurance"]
        self.assertEqual(insurance["leads_to_review"], 1)
        self.assertEqual(insurance["leads_outstanding"], 2)
        self.assertEqual(insurance["leads_to_contact"], 1)
        self.assertGreaterEqual(insurance["leads_stale"], 1)

    def test_legacy_window_excludes_old_records_and_summarises_source(self):
        self.invoke()
        data = self.read_pulse()
        legacy = data["legacy"]
        self.assertEqual(len(legacy), 1)
        self.assertEqual(legacy[0]["source"], "cu:30303")
        self.assertEqual(legacy[0]["n_total"], 2)
        self.assertEqual(legacy[0]["n_counted"], 1)
        self.assertEqual(legacy[0]["last_touched"], "2026-11-21")
        lead_ids = {row["id"] for row in data["leads"]}
        self.assertNotIn(self.alias("legacyold"), lead_ids)
        self.assertIn(self.alias("legacycurrent"), lead_ids)

    def test_clickup_paging_continues_until_last_page(self):
        self.invoke()
        task_urls = [url for url, _, _ in self.fake.calls if "/task?" in url]
        self.assertEqual(len(task_urls), 4)  # two pages for 10101; one for each other list
        self.assertTrue(any("page=0" in url for url in task_urls))
        self.assertTrue(any("page=1" in url for url in task_urls))

    def test_max_pages_marks_source_incomplete(self):
        self.invoke()
        cache_path = self.out / "cache" / "cu_10101.json"
        cached_before = cache_path.read_bytes()
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        config["max_pages"] = 1
        code, _, err = self.sync_with_config(config)
        self.assertEqual((code, err), (0, ""))
        data = self.read_pulse()
        source = self.find_source(data, "cu:10101")
        self.assertFalse(source["ok"])
        self.assertTrue(source["stale"])
        self.assertEqual(source["error"], "incomplete")
        self.assertTrue(source["complete"])
        self.assertEqual(cache_path.read_bytes(), cached_before)
        task_urls = [url for url, _, _ in self.fake.calls if "/list/10101/task?" in url]
        self.assertEqual(len(task_urls), 3)

    def test_airtable_max_pages_uses_complete_last_good_cache(self):
        self.invoke()
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        config["max_pages"] = 1
        cache_path = next((self.out / "cache").glob("at_*.json"))
        cached_before = cache_path.read_bytes()
        fake = FixtureHTTP()
        payload = json.loads((FIXTURES / "airtable-leads.json").read_text(encoding="utf-8"))
        payload["offset"] = "next-page"
        fake.overrides["airtable-leads.json"] = payload
        code, _, stderr = self.sync_with_config(config, fake=fake)
        self.assertEqual((code, stderr), (0, ""))
        source = self.find_source(self.read_pulse(), "at:appA1B2C3D4E5F6G7/tblA1B2C3D4E5F6G7")
        self.assertFalse(source["ok"])
        self.assertTrue(source["stale"])
        self.assertTrue(source["complete"])
        self.assertEqual(source["error"], "incomplete")
        self.assertEqual(cache_path.read_bytes(), cached_before)

    def test_duplicate_clickup_task_id_is_counted_once(self):
        self.invoke()
        data = self.read_pulse()
        self.assertEqual(sum(row["id"] == self.alias("tasksubmitted") for row in data["cases"]), 1)
        self.assertEqual(data["totals"]["insurance"]["cases_submitted"], 1)

    def test_overdue_and_no_due_use_fixed_now(self):
        self.invoke()
        data = self.read_pulse()
        overdue = [r for r in data["cases"] if r["overdue"]]
        no_due = [r for r in data["cases"] if r["bucket"] in ("open", "submitted") and r["due"] is None]
        self.assertEqual(len(overdue), 1)
        self.assertEqual(overdue[0]["id"], self.alias("taskopenoverdue"))
        self.assertEqual(data["totals"]["insurance"]["overdue"], 1)
        self.assertEqual(data["totals"]["insurance"]["no_due"], 1)
        self.assertEqual(no_due[0]["id"], self.alias("taskopennodue"))

    def test_last_good_cache_is_used_when_source_raises(self):
        code, _, _ = self.invoke()
        self.assertEqual(code, 0)
        baseline = self.read_pulse()["totals"]["insurance"]["cases_submitted"]
        self.fake.fail_source = "cu:10101"
        code, stdout, stderr = self.invoke()
        self.assertEqual((code, stderr), (0, ""))
        data = self.read_pulse()
        source = self.find_source(data, "cu:10101")
        self.assertFalse(source["ok"])
        self.assertTrue(source["stale"])
        self.assertEqual(source["error"], "timeout")
        self.assertGreaterEqual(source["age_s"], 0)
        self.assertEqual(data["totals"]["insurance"]["cases_submitted"], baseline)
        self.assertTrue(stdout.strip())

    def test_undated_records_remain_undated_and_follow_kind_rules(self):
        fake = FixtureHTTP()
        cases = json.loads((FIXTURES / "cu-10101-page0.json").read_text(encoding="utf-8"))
        for task in cases["tasks"]:
            if task["id"] == "taskopenoverdue":
                task["date_updated"] = None
                task["date_created"] = None
        fake.overrides["cu-10101-page0.json"] = cases
        legacy = json.loads((FIXTURES / "cu-30303-page0.json").read_text(encoding="utf-8"))
        for task in legacy["tasks"]:
            if task["id"] == "legacycurrent":
                task["date_updated"] = None
                task["date_created"] = None
        fake.overrides["cu-30303-page0.json"] = legacy
        airtable = json.loads((FIXTURES / "airtable-leads.json").read_text(encoding="utf-8"))
        for record in airtable["records"]:
            if record["id"] == "recB1C2D3E4F5G6H7":
                record["createdTime"] = None
                record["fields"]["fldC1D2E3F4G5H6I7J"] = None
        fake.overrides["airtable-leads.json"] = airtable
        code, _, stderr = self.invoke(fake=fake)
        self.assertEqual((code, stderr), (0, ""))
        data = self.read_pulse()
        undated_case = next(row for row in data["cases"] if row["id"] == self.alias("taskopenoverdue"))
        self.assertIsNone(undated_case["age_d"])
        self.assertFalse(undated_case["stale"])
        airtable_alias = "AT-" + hashlib.sha256(
            b"appA1B2C3D4E5F6G7/tblA1B2C3D4E5F6G7/recB1C2D3E4F5G6H7"
        ).hexdigest()[:10].upper()
        undated_lead = next(row for row in data["leads"] if row["id"] == airtable_alias)
        self.assertIsNone(undated_lead["age_d"])
        self.assertTrue(undated_lead["stale"])
        self.assertEqual(data["totals"]["insurance"]["leads_to_contact"], sum(
            row["bucket"] == "outstanding" and not row["stale"] for row in data["leads"]
        ))
        legacy_summary = data["legacy"][0]
        self.assertEqual((legacy_summary["n_total"], legacy_summary["n_counted"]), (2, 0))

    def test_legacy_airtable_requires_updated_field_and_lists_are_identifiers(self):
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        config["sources"][3]["legacy"] = True
        config["sources"][3]["updated_field"] = None
        code, _, stderr = self.sync_with_config(config)
        self.assertEqual(code, 2)
        self.assertIn("updated_field", stderr)
        self.assertFalse(self.out.exists())

        for list_key in ("excluded", "unknowns"):
            invalid = json.loads(CONFIG.read_text(encoding="utf-8"))
            invalid[list_key].append("Private Name")
            code, _, stderr = self.sync_with_config(invalid)
            self.assertEqual(code, 2)
            self.assertIn("plain identifiers", stderr)
            self.assertFalse(self.out.exists())

    def test_check_accepts_fixture_output_and_rejects_injected_name(self):
        self.invoke()
        code, stdout, stderr = self.invoke("check")
        self.assertEqual(code, 0, stderr)
        self.assertIn("check ok (", stdout)
        data = self.read_pulse()
        data["unknowns"].append("John Tan")
        (self.out / "pulse.json").write_text(json.dumps(data), encoding="utf-8")
        code, stdout, stderr = self.invoke("check")
        self.assertEqual(code, 1)
        self.assertIn("$.unknowns", stderr)
        self.assertNotIn("John Tan", stdout + stderr)

    def test_sync_privacy_violation_preserves_all_existing_output_and_caches(self):
        self.invoke()
        pulse_before = (self.out / "pulse.json").read_bytes()
        local_before = (self.out / "local.json").read_bytes()
        caches_before = {path.name: path.read_bytes() for path in (self.out / "cache").glob("*.json")}
        fake = FixtureHTTP()
        payload = json.loads((FIXTURES / "cu-10101-page0.json").read_text(encoding="utf-8"))
        next(task for task in payload["tasks"] if task["id"] == "taskopenoverdue")["url"] = "https://evil.example/John-Tan"
        fake.overrides["cu-10101-page0.json"] = payload
        code, stdout, stderr = self.invoke(fake=fake)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("$.cases[", stderr)
        self.assertNotIn("evil.example", stderr)
        self.assertNotIn("John-Tan", stderr)
        self.assertEqual((self.out / "pulse.json").read_bytes(), pulse_before)
        self.assertEqual((self.out / "local.json").read_bytes(), local_before)
        self.assertEqual({path.name: path.read_bytes() for path in (self.out / "cache").glob("*.json")}, caches_before)

    def test_check_validates_object_keys_without_printing_the_key_value(self):
        self.invoke()
        data = self.read_pulse()
        data["totals"]["John Tan"] = {}
        (self.out / "pulse.json").write_text(json.dumps(data), encoding="utf-8")
        code, stdout, stderr = self.invoke("check")
        self.assertEqual(code, 1)
        self.assertIn("$.totals", stderr)
        self.assertNotIn("John Tan", stdout + stderr)

    def test_unmapped_income_option_is_excluded_from_money_totals_and_needs_review(self):
        fake = FixtureHTTP()
        payload = json.loads((FIXTURES / "cu-10101-page0.json").read_text(encoding="utf-8"))
        source = next(task for task in payload["tasks"] if task["id"] == "taskwonpending")
        case = copy.deepcopy(source)
        case["id"] = "taskwonmystery"
        case["custom_fields"][0]["value"] = 777
        status_field = next(field for field in case["custom_fields"] if field["name"] == "Income status")
        status_field["type_config"]["options"] = [{"id": "opt-mystery", "name": "Mystery", "orderindex": 0}]
        status_field["value"] = "opt-mystery"
        payload["tasks"].append(case)
        fake.overrides["cu-10101-page0.json"] = payload
        code, _, stderr = self.invoke(fake=fake)
        self.assertEqual((code, stderr), (0, ""))
        data = self.read_pulse()
        record_id = self.alias("taskwonmystery")
        record = next(row for row in data["cases"] if row["id"] == record_id)
        self.assertEqual(record["income_status"], "unmapped")
        totals = data["totals"]["insurance"]
        self.assertEqual(totals["income_won_unpaid"], 500)
        self.assertEqual(totals["income_status_unknown"], 125)
        self.assertEqual(totals["income_outstanding"], 1234.5 + 500)
        need = next(row for row in data["needs"] if row["code"] == "income_status_unmapped")
        self.assertEqual((need["n"], need["ids"]), (1, [record_id]))
        template = (HERE.parent / "template.html").read_text(encoding="utf-8")
        self.assertIn("cases have a payment status Pulse doesn't know", template)
        self.assertIn("Unknown option", template)

    def test_atomic_write_uses_unique_temps_and_preserves_target_on_replace_error(self):
        target = self.root / "atomic.json"
        payloads = [bytes([index]) * 4096 for index in range(16)]
        threads = [threading.Thread(target=pulse._atomic_write, args=(target, payload)) for payload in payloads]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(3)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        contents = target.read_bytes()
        self.assertIn(contents, payloads)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(list(self.root.glob("atomic.json.*")), [])
        with mock.patch.object(pulse.os, "replace", side_effect=OSError("fixture failure")):
            with self.assertRaises(OSError):
                pulse._atomic_write(target, b"replacement")
        self.assertEqual(target.read_bytes(), contents)
        self.assertEqual(list(self.root.glob("atomic.json.*")), [])

    def test_fixture_names_and_ids_do_not_appear_in_pulse_text(self):
        self.invoke()
        pulse_text = (self.out / "pulse.json").read_text(encoding="utf-8")
        for private_text in ("John Tan", "Tan", "Acme", "Mary Lim", "S1234567A"):
            self.assertNotIn(private_text, pulse_text)

    def test_output_stays_under_hard_size_limit_at_configured_caps(self):
        fake = FixtureHTTP()
        case_tasks = []
        for index in range(40):
            case_tasks.append({
                "id": "bulkcase{:03d}".format(index), "name": "Invented Person {}".format(index),
                "status": {"status": "Case In"}, "date_updated": "1795824000000",
                "date_created": "1795000000000", "due_date": None, "custom_fields": [],
            })
        fake.overrides["cu-10101-page0.json"] = {"last_page": True, "tasks": case_tasks}
        fake.overrides["airtable-leads.json"] = {"records": [
            {"id": "rec{:014d}".format(index), "createdTime": "2026-11-24T00:00:00.000Z",
             "fields": {"fldA1B2C3D4E5F6G7H": "Contacted", "fldB1C2D3E4F5G6H7I": "Invented Contact {}".format(index)}}
            for index in range(30)
        ]}
        self.invoke(fake=fake)
        path = self.out / "pulse.json"
        size = path.stat().st_size
        self.assertLess(size, 25 * 1024)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["cases"]), 40)
        self.assertEqual(len(data["leads"]), 30)
        visible_ids = {row["id"] for row in data["cases"] + data["leads"]}
        required_ids = {record_id for need in data["needs"] for record_id in need["ids"]}
        self.assertTrue(required_ids.issubset(visible_ids))

    def test_need_records_survive_configured_case_trimming(self):
        fake = FixtureHTTP()
        tasks = []
        for index in range(40):
            tasks.append({
                "id": "prioritycase{:03d}".format(index),
                "name": "", "status": {"status": "Unknown" if index < 20 else "Case In"},
                "date_updated": "1795824000000", "date_created": "1795000000000",
                "due_date": "1798502400000",
                "custom_fields": [{"id": "f-income", "name": "Income (S$)", "type": "currency", "value": 1}],
            })
        fake.overrides["cu-10101-page0.json"] = {"last_page": True, "tasks": tasks}
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        config["max_cases"] = 20
        code, _, stderr = self.sync_with_config(config, fake=fake)
        self.assertEqual((code, stderr), (0, ""))
        data = self.read_pulse()
        unmapped = next(need for need in data["needs"] if need["code"] == "unmapped")
        self.assertEqual(len(unmapped["ids"]), 20)
        visible_ids = {row["id"] for row in data["cases"]}
        self.assertTrue(set(unmapped["ids"]).issubset(visible_ids))
        self.assertEqual(len(data["cases"]), config["max_cases"])
        self.assertLess((self.out / "pulse.json").stat().st_size, 25 * 1024)

    def test_initials_examples(self):
        examples = {
            "Insurance - New Business - John Tan": "J.T.",
            "[Non-GI] Refund - Mary Lim": "M.L.",
            "TAN AH KOW S1234567A claim 99887766": "T.A.",
            "Acme Engineering Pte Ltd": "A.E.",
            "": None,
        }
        for value, expected in examples.items():
            with self.subTest(value=value):
                self.assertEqual(pulse.initials(value), expected)

    def test_env_file_tokens_are_used_without_leaking_to_output(self):
        env_file = self.root / "tokens.env"
        env_file.write_text("# fixture credentials\nCLICKUP_API_TOKEN='file-clickup-secret'\nAIRTABLE_API_KEY=\"file-airtable-secret\"\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=True):
            code, stdout, stderr = self.invoke(extra_args=("--env-file", str(env_file)))
        self.assertEqual((code, stderr), (0, ""))
        output = stdout + stderr + (self.out / "pulse.json").read_text(encoding="utf-8") + (self.out / "local.json").read_text(encoding="utf-8")
        for secret in ("file-clickup-secret", "file-airtable-secret"):
            self.assertNotIn(secret, output)
        self.assertTrue(all("Authorization" in headers for _, headers, _ in self.fake.calls))
        self.assertTrue(all(timeout == 20 for _, _, timeout in self.fake.calls))

    def test_second_sync_fails_with_lock_exit_code(self):
        self.out.mkdir(parents=True, exist_ok=True)
        lock_path = self.out / ".pulse.lock"
        with lock_path.open("a+") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, stdout, stderr = self.invoke()
            self.assertEqual(code, 3)
            self.assertEqual(stdout, "")
            self.assertIn("another sync is running", stderr)

    def test_sync_files_and_directories_have_private_modes(self):
        self.invoke()
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.out / "pulse.json").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.out / "local.json").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.out / "cache").stat().st_mode), 0o700)
        cache_file = next((self.out / "cache").glob("*.json"))
        self.assertEqual(stat.S_IMODE(cache_file.stat().st_mode), 0o600)

    def test_sync_leaves_no_tmp_files(self):
        self.invoke()
        self.assertEqual(list(self.out.rglob("*.tmp")), [])

    def test_render_embeds_data_and_escapes_all_html_sensitive_separators(self):
        self.invoke()
        local = self.read_local()
        local["unmapped"]["cu:10101"] = ["<!--<script>alert(1)</script>\u2028\u2029"]
        (self.out / "local.json").write_text(json.dumps(local), encoding="utf-8")
        code, stdout, stderr = self.invoke("render")
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("render complete", stdout)
        page = (self.out / "pulse.html").read_text(encoding="utf-8")
        match = re.search(r'<script id="pulse-data" type="application/json">(.*?)</script>', page, re.S)
        self.assertIsNotNone(match)
        self.assertIn("\\u003c!--\\u003cscript", match.group(1))
        self.assertIn("\\u2028\\u2029", match.group(1))
        self.assertNotIn("<", match.group(1))
        embedded = json.loads(match.group(1))
        self.assertEqual(embedded["pulse"], self.read_pulse())
        self.assertEqual(embedded["local"], local)
        self.assertEqual(stat.S_IMODE((self.out / "pulse.html").stat().st_mode), 0o600)
        self.assertLess((self.out / "pulse.html").stat().st_size, 80 * 1024)

    def test_render_in_memory_does_not_write_page(self):
        self.invoke()
        handler = object.__new__(pulse._PulseRequestHandler)
        handler.out = self.out
        handler._host_is_local = lambda: True
        handler._path = lambda: "/"
        sent = []
        handler._send = lambda status, body, content_type: sent.append((status, body, content_type))
        handler.do_GET()
        self.assertEqual(sent[0][0], 200)
        self.assertIn(b'<title>Pulse</title>', sent[0][1])
        self.assertFalse((self.out / "pulse.html").exists())

    def test_render_page_has_no_external_assets_or_nonrecord_urls(self):
        self.invoke()
        code, _, stderr = self.invoke("render")
        self.assertEqual((code, stderr), (0, ""))
        page = (self.out / "pulse.html").read_text(encoding="utf-8")
        self.assertNotRegex(page.lower(), r'<link\b[^>]*https?://')
        self.assertNotIn("serviceWorker", page)
        self.assertLess((HERE.parent / "template.html").stat().st_size, 45 * 1024)
        urls = re.findall(r'https?://[^"\s<>]+', page)
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue(
                url.startswith("https://app.clickup.com/t/") or url.startswith("https://airtable.com/"),
                url,
            )

    def test_template_contains_pulse_render_contracts(self):
        template = (HERE.parent / "template.html").read_text(encoding="utf-8")
        contracts = (
            '.source-alert[hidden] { display:none; }',
            'function countPhrase(value, singular, plural)',
            'return activeId === "all" && Array.isArray(pulse.needs) ? pulse.needs : [];',
            'const records = cases.filter(function (row) { return ids.indexOf(row.id) >= 0; });',
            'list.appendChild(caseRow(record, function (row, rowButton)',
            'window.setTimeout(finishSheetClose, 400)',
            'dialog.addEventListener("cancel"',
            'new IntersectionObserver(function (entries)',
            'sessionStorage.setItem("pulse-tab", activeId)',
            'if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;',
            'node("details", "footer-details")',
            'node("summary", "", "Not counted (" + count(excluded.length) + ")")',
            '@media (min-width:700px)',
            'max-width:480px',
        )
        for contract in contracts:
            with self.subTest(contract=contract):
                self.assertIn(contract, template)
        self.assertNotIn("innerHTML", template)
        self.assertLess(len(template.encode("utf-8")), 50 * 1024)

    def test_serve_handler_routes_and_security_headers(self):
        self.invoke()
        try:
            server = pulse._make_server(CONFIG, self.out, 0)
        except OSError as exc:
            self.skipTest("local sockets are blocked: {}".format(exc))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def stop_server():
            server.shutdown()
            thread.join(3)
            server.server_close()
        self.addCleanup(stop_server)
        port = server.server_port

        def request(method, path, headers=None):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                actual_headers = {"Host": "127.0.0.1:{}".format(port)}
                actual_headers.update(headers or {})
                connection.request(method, path, headers=actual_headers)
                response = connection.getresponse()
                body = response.read()
                return response.status, response.getheaders(), body
            finally:
                connection.close()

        try:
            status, headers, body = request("GET", "/")
        except OSError as exc:
            self.skipTest("local sockets are blocked: {}".format(exc))
        self.assertEqual(status, 200)
        response_headers = {key.lower(): value for key, value in headers}
        self.assertEqual(response_headers["cache-control"], "no-store")
        self.assertEqual(response_headers["x-content-type-options"], "nosniff")
        self.assertEqual(response_headers["referrer-policy"], "no-referrer")
        self.assertIn("default-src 'none'", response_headers["content-security-policy"])
        self.assertIn(b'<title>Pulse</title>', body)

        status, headers, _ = request("GET", "/other")
        self.assertEqual(status, 404)
        self.assertEqual(dict((key.lower(), value) for key, value in headers)["cache-control"], "no-store")
        status, _, _ = request("POST", "/other", {"X-Pulse": "1"})
        self.assertEqual(status, 404)
        status, headers, _ = request("GET", "/", {"Host": "localhost:{}".format(port)})
        self.assertEqual(status, 403)
        self.assertEqual(dict((key.lower(), value) for key, value in headers)["x-content-type-options"], "nosniff")
        status, _, body = request("POST", "/refresh", {"X-Pulse": "1", "Origin": "http://elsewhere"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {"ok": False, "code": "forbidden"})
        origin = "http://127.0.0.1:{}".format(port)
        with mock.patch.object(pulse, "_sync", return_value=0):
            status, headers, body = request("POST", "/refresh", {"X-Pulse": "1", "Origin": origin})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True})
        self.assertEqual(dict((key.lower(), value) for key, value in headers)["cache-control"], "no-store")
        with mock.patch.object(pulse, "_sync", return_value=0):
            status, _, body = request("POST", "/refresh", {"X-Pulse": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True})
        status, _, body = request("POST", "/refresh", {"Origin": origin})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {"ok": False, "code": "forbidden"})

    def test_install_keeps_existing_config(self):
        dest = self.root / "installed"
        dest.mkdir()
        existing = dest / "config.json"
        existing.write_text('{"keep":"this fixture"}', encoding="utf-8")
        code, stdout, stderr = self.invoke("install", extra_args=("--dest", str(dest)))
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(json.loads(existing.read_text(encoding="utf-8")), {"keep": "this fixture"})
        self.assertIn("config.json kept", stdout)
        self.assertTrue((dest / "pulse.py").is_file())
        self.assertFalse((dest / "config.example.json").exists())


if __name__ == "__main__":
    unittest.main()
