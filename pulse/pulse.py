from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


CASE_BUCKETS = {"open", "submitted", "closed_won", "closed_lost", "dormant", "retainer", "servicing"}
LEAD_BUCKETS = {"outstanding", "contacted", "potential", "converted", "dead", "to_review", "dormant"}
LEAD_STALE_BUCKETS = {"outstanding", "contacted", "potential", "to_review"}
CASE_STALE_BUCKETS = {"open", "submitted"}
NEED_CODES = {"source_failed", "unmapped", "overdue", "no_due", "no_income", "income_not_set_up", "income_status_unmapped"}
ERROR_CODES = {
    "http_401", "http_403", "http_404", "http_429", "http_5xx", "http_other",
    "timeout", "invalid_response", "list_mismatch", "deadline", "token_missing", "incomplete",
}
INITIAL_STOPWORDS = {
    "insurance", "new", "business", "renewal", "gi", "life", "eb", "keyman", "buy", "sell",
    "refund", "non", "case", "cases", "policy", "claim", "claims", "mortgage", "refinancing",
    "refi", "loan", "loans", "ai", "agency", "pte", "ltd", "llp", "sdn", "bhd", "co",
    "company", "group", "holdings", "plan", "proposal", "follow", "up", "quote", "lead", "leads",
    "prospect", "the", "and", "for", "of", "mr", "mrs", "ms", "dr", "madam",
}


class ConfigError(Exception):
    pass


class SourceError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def http_get_json(url: str, headers: dict, timeout: float) -> dict:
    """Perform the single allowed network operation: an HTTP GET returning JSON."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("JSON response is not an object")
    return payload


def initials(name: Optional[str], stopwords: Optional[Iterable[str]] = None) -> Optional[str]:
    if not isinstance(name, str):
        return None
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", name)
    excluded = {word.strip().lower() for word in (stopwords if stopwords is not None else INITIAL_STOPWORDS)}
    tokens = re.findall(r"[^\W_]+", text, flags=re.UNICODE)
    words = []
    for token in tokens:
        if any(char.isdigit() for char in token):
            continue
        if not token or not all(unicodedata.category(char).startswith("L") for char in token):
            continue
        if token.lower() in excluded:
            continue
        words.append(token)
    if not words:
        return None
    return ".".join(word[0].upper() for word in words[:2]) + "."


def _normal_status(value: Any) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def _validate_config(config: Any) -> Dict[str, Any]:
    if not isinstance(config, dict):
        raise ConfigError("config root must be an object")
    if type(config.get("version")) is not int or config.get("version") != 1:
        raise ConfigError("config version must be 1")
    try:
        ZoneInfo(config.get("timezone", ""))
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        raise ConfigError("config timezone is invalid")
    for key in ("currency",):
        if not isinstance(config.get(key), str) or not config[key]:
            raise ConfigError("config {} must be a non-empty string".format(key))
    for key, minimum in (("stale_days", 0), ("lead_window_days", 0), ("max_pages", 1), ("request_timeout_s", 0.01), ("run_deadline_s", 0.01), ("max_cases", 0), ("max_leads", 0)):
        value = config.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < minimum:
            raise ConfigError("config {} must be at least {}".format(key, minimum))
    businesses = config.get("businesses")
    if not isinstance(businesses, list) or not businesses:
        raise ConfigError("config businesses must be a non-empty array")
    business_ids = set()
    for business in businesses:
        if not isinstance(business, dict) or not isinstance(business.get("id"), str) or not business.get("id"):
            raise ConfigError("each business needs a string id")
        if business["id"] in business_ids:
            raise ConfigError("duplicate business id: {}".format(business["id"]))
        business_ids.add(business["id"])
        if not isinstance(business.get("name"), str) or not isinstance(business.get("counted"), bool):
            raise ConfigError("each business needs a name and counted boolean")
        if business.get("note_code") is not None and not isinstance(business.get("note_code"), str):
            raise ConfigError("business note_code must be a string or null")
    sources = config.get("sources")
    if not isinstance(sources, list):
        raise ConfigError("config sources must be an array")
    for index, source in enumerate(sources):
        label = "source {}".format(index)
        if not isinstance(source, dict):
            raise ConfigError("{} must be an object".format(label))
        if source.get("system") not in ("clickup", "airtable"):
            raise ConfigError("{} system must be clickup or airtable".format(label))
        if source.get("kind") not in ("cases", "leads"):
            raise ConfigError("{} kind must be cases or leads".format(label))
        if source.get("business") not in business_ids:
            raise ConfigError("{} has unknown business id: {}".format(label, source.get("business")))
        for key in ("id", "name", "type") if source["system"] == "clickup" else ("base", "table", "name", "type"):
            if not isinstance(source.get(key), str) or not source[key]:
                raise ConfigError("{} needs a non-empty {}".format(label, key))
        if source["system"] == "airtable":
            for key in ("status_field", "name_field"):
                if not isinstance(source.get(key), str) or not source[key]:
                    raise ConfigError("{} needs a non-empty {}".format(label, key))
            if source.get("updated_field") is not None and not isinstance(source["updated_field"], str):
                raise ConfigError("{} updated_field must be a string or null".format(label))
            if source.get("legacy", False) and not source.get("updated_field"):
                raise ConfigError("{} legacy Airtable source needs updated_field".format(label))
        statuses = source.get("statuses")
        if not isinstance(statuses, dict):
            raise ConfigError("{} statuses must be an object".format(label))
        normalised = {}
        for key, bucket in statuses.items():
            if not isinstance(key, str) or not isinstance(bucket, str):
                raise ConfigError("{} statuses must map strings to strings".format(label))
            norm_key = key.strip().lower()
            if not norm_key:
                raise ConfigError("{} has an empty status key".format(label))
            if norm_key in normalised:
                raise ConfigError("{} has duplicate normalised status key: {}".format(label, norm_key))
            if source["kind"] == "cases" and bucket.startswith("lead:"):
                if bucket[5:] not in LEAD_BUCKETS:
                    raise ConfigError("{} has invalid lead bucket: {}".format(label, bucket))
            elif source["kind"] == "cases":
                if bucket not in CASE_BUCKETS:
                    raise ConfigError("{} has invalid case bucket: {}".format(label, bucket))
            elif bucket not in LEAD_BUCKETS:
                raise ConfigError("{} has invalid lead bucket: {}".format(label, bucket))
            normalised[norm_key] = bucket
        source["_statuses"] = normalised
        if type(source.get("legacy", False)) is not bool:
            raise ConfigError("{} legacy must be boolean".format(label))
    money_fields = config.get("money_fields", {})
    if not isinstance(money_fields, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in money_fields.items()):
        raise ConfigError("config money_fields must map strings to strings")
    income_status_map = config.get("income_status_map", {})
    if not isinstance(income_status_map, dict):
        raise ConfigError("config income_status_map must be an object")
    for key, value in income_status_map.items():
        if not isinstance(key, str) or not isinstance(value, str) or value not in ("pending", "paid", "clawed_back"):
            raise ConfigError("income_status_map values must be pending, paid, or clawed_back")
    for key in ("excluded", "unknowns"):
        if key in config and (
            not isinstance(config[key], list)
            or any(not isinstance(item, str) or not re.fullmatch(r"[a-z0-9_]+", item) for item in config[key])
        ):
            raise ConfigError("config {} must contain plain identifiers".format(key))
    config["_business_ids"] = business_ids
    config["_business_by_id"] = {row["id"]: row for row in businesses}
    config["_money_fields_norm"] = {key: value.strip().lower() for key, value in money_fields.items()}
    config["_income_status_map_norm"] = {_normal_status(key): value for key, value in income_status_map.items()}
    return config


def _load_config(path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError("cannot read config file") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise ConfigError("config is not valid JSON") from exc
    return _validate_config(payload)


def _config_path(value: Optional[str]) -> Path:
    if value:
        return Path(value).expanduser().resolve()
    env_value = os.environ.get("PULSE_CONFIG")
    if env_value:
        return Path(env_value).expanduser().resolve()
    return Path(__file__).resolve().with_name("config.json")


def _out_path(value: Optional[str], config_path: Path) -> Path:
    return Path(value).expanduser().resolve() if value else config_path.parent / "out"


def _load_tokens(env_file: Optional[str]) -> Dict[str, Optional[str]]:
    tokens: Dict[str, Optional[str]] = {
        "CLICKUP_API_TOKEN": os.environ.get("CLICKUP_API_TOKEN") or None,
        "AIRTABLE_API_KEY": os.environ.get("AIRTABLE_API_KEY") or None,
    }
    path = Path(env_file).expanduser() if env_file else Path.home() / ".hermes" / ".env"
    missing = {key for key, value in tokens.items() if not value}
    if missing:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            key = key.strip()
            if key not in missing:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if value:
                tokens[key] = value.strip()
                missing.discard(key)
    return tokens


def _parse_iso(value: Any, timezone: ZoneInfo) -> Optional[dt.datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone)
    return parsed.astimezone(timezone)


def _parse_now(value: Optional[str], timezone: ZoneInfo) -> dt.datetime:
    if value is None:
        return dt.datetime.now(timezone)
    parsed = _parse_iso(value, timezone)
    if parsed is None:
        raise ConfigError("--now must be an ISO datetime")
    return parsed


def _parse_epoch_ms(value: Any, timezone: ZoneInfo) -> Optional[dt.datetime]:
    if value is None or value == "":
        return None
    try:
        number = float(value) / 1000.0
        if not math.isfinite(number):
            return None
        return dt.datetime.fromtimestamp(number, tz=dt.timezone.utc).astimezone(timezone)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _age_days(updated: dt.datetime, now: dt.datetime) -> int:
    delta = now.astimezone(dt.timezone.utc) - updated.astimezone(dt.timezone.utc)
    return max(0, int(delta.total_seconds() // 86400))


def _alias_clickup(task_id: str) -> str:
    return "CU-" + hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:10].upper()


def _alias_airtable(base: str, table: str, record_id: str) -> str:
    key = base + "/" + table + "/" + record_id
    return "AT-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10].upper()


def _money_value(value: Any) -> Optional[Any]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    if number == number.to_integral_value():
        try:
            return int(number)
        except (ValueError, OverflowError):
            return None
    converted = float(number)
    return converted if math.isfinite(converted) else None


def _field_by_name(fields: Any, target: Optional[str]) -> Optional[dict]:
    if not target or not isinstance(fields, list):
        return None
    target_norm = target.strip().lower()
    for field in fields:
        if isinstance(field, dict) and _normal_status(field.get("name")) == target_norm:
            return field
    return None


def _dropdown_value(field: Optional[dict], status_map: Dict[str, str]) -> Optional[str]:
    if not field:
        return None
    value = field.get("value")
    if value is None or value == "":
        return None
    options = field.get("type_config", {}).get("options", []) if isinstance(field.get("type_config"), dict) else []
    if not isinstance(options, list):
        return None
    selected = None
    for option in options:
        if not isinstance(option, dict):
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and option.get("orderindex") == value:
            selected = option.get("name")
            break
        if isinstance(value, str) and option.get("id") == value:
            selected = option.get("name")
            break
    if isinstance(selected, str):
        return status_map.get(_normal_status(selected), "unmapped")
    return None


def _response_error(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403, 404, 429):
            return "http_{}".format(exc.code)
        if 500 <= exc.code <= 599:
            return "http_5xx"
        return "http_other"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return "timeout"
        return "http_other"
    if isinstance(exc, (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError)):
        return "invalid_response"
    return "http_other"


def _request_json(url: str, headers: dict, timeout: float, deadline: float) -> dict:
    if time.monotonic() >= deadline:
        raise SourceError("deadline")
    try:
        result = http_get_json(url, headers, timeout)
    except Exception as exc:
        raise SourceError(_response_error(exc)) from None
    if not isinstance(result, dict):
        raise SourceError("invalid_response")
    return result


def _fetch_clickup(source: dict, token: str, config: dict, deadline: float) -> Tuple[List[dict], bool]:
    list_id = source["id"]
    root = "https://api.clickup.com/api/v2/list/{}".format(urllib.parse.quote(list_id, safe=""))
    headers = {"Authorization": token}
    metadata = _request_json(root, headers, float(config["request_timeout_s"]), deadline)
    if str(metadata.get("id", "")) != str(list_id):
        raise SourceError("list_mismatch")
    tasks: List[dict] = []
    seen = set()
    complete = False
    for page in range(int(config["max_pages"])):
        query = "archived=false&include_closed=true&subtasks=true&order_by=id&page={}".format(page)
        response = _request_json(root + "/task?" + query, headers, float(config["request_timeout_s"]), deadline)
        page_tasks = response.get("tasks")
        if not isinstance(page_tasks, list):
            raise SourceError("invalid_response")
        if not page_tasks:
            complete = True
            break
        for task in page_tasks:
            if not isinstance(task, dict) or task.get("id") is None:
                raise SourceError("invalid_response")
            task_id = str(task["id"])
            if task_id not in seen:
                seen.add(task_id)
                tasks.append(task)
        last_page = response.get("last_page")
        if not isinstance(last_page, bool):
            raise SourceError("invalid_response")
        if last_page:
            complete = True
            break
    if not complete:
        raise SourceError("incomplete")
    return tasks, True


def _fetch_airtable(source: dict, token: str, config: dict, deadline: float) -> Tuple[List[dict], bool]:
    base, table = source["base"], source["table"]
    root = "https://api.airtable.com/v0/{}/{}".format(
        urllib.parse.quote(base, safe=""), urllib.parse.quote(table, safe="")
    )
    headers = {"Authorization": "Bearer " + token}
    records: List[dict] = []
    seen = set()
    offset = None
    complete = False
    for _page in range(int(config["max_pages"])):
        params: List[Tuple[str, str]] = [
            ("pageSize", "100"),
            ("returnFieldsByFieldId", "true"),
            ("fields[]", source["status_field"]),
            ("fields[]", source["name_field"]),
        ]
        if source.get("updated_field"):
            params.append(("fields[]", source["updated_field"]))
        if offset is not None:
            params.append(("offset", str(offset)))
        url = root + "?" + urllib.parse.urlencode(params)
        response = _request_json(url, headers, float(config["request_timeout_s"]), deadline)
        page_records = response.get("records")
        if not isinstance(page_records, list):
            raise SourceError("invalid_response")
        for record in page_records:
            if not isinstance(record, dict) or record.get("id") is None or not isinstance(record.get("fields", {}), dict):
                raise SourceError("invalid_response")
            record_id = str(record["id"])
            if record_id not in seen:
                seen.add(record_id)
                records.append(record)
        offset = response.get("offset")
        if offset is None:
            complete = True
            break
    if not complete:
        raise SourceError("incomplete")
    return records, True


def _bucket_for(source: dict, raw_status: Any) -> Tuple[str, str, str]:
    norm = _normal_status(raw_status)
    statuses = source.get("_statuses", {})
    if norm not in statuses:
        return "unmapped", "unmapped", "leads" if source.get("kind") == "leads" else "cases"
    configured_key = norm
    value = statuses[norm]
    if source.get("kind") == "cases" and value.startswith("lead:"):
        return configured_key, value[5:], "leads"
    return configured_key, value, source.get("kind", "cases")


def _stale_for(record: dict, config: dict) -> bool:
    bucket = record.get("bucket")
    if record.get("_kind") == "cases":
        return record.get("age_d") is not None and bucket in CASE_STALE_BUCKETS and record["age_d"] > config["stale_days"]
    if record.get("age_d") is None:
        return True
    return bucket in LEAD_STALE_BUCKETS and record["age_d"] > config["stale_days"]


def _normalise_updated(raw_updated: Any, fallback: Any, timezone: ZoneInfo, now: dt.datetime) -> Optional[dt.datetime]:
    updated = _parse_epoch_ms(raw_updated, timezone)
    if updated is None:
        updated = _parse_iso(raw_updated, timezone)
    if updated is None:
        updated = _parse_epoch_ms(fallback, timezone)
    if updated is None:
        updated = _parse_iso(fallback, timezone)
    return updated


def _normalise_clickup_task(task: dict, source: dict, config: dict, now: dt.datetime) -> Tuple[dict, Optional[str], Optional[str], bool]:
    task_id = str(task["id"])
    task_name = task.get("name") if isinstance(task.get("name"), str) else ""
    status_object = task.get("status") if isinstance(task.get("status"), dict) else {}
    raw_status = status_object.get("status", "")
    stage, bucket, record_kind = _bucket_for(source, raw_status)
    updated = _normalise_updated(task.get("date_updated"), task.get("date_created"), now.tzinfo, now)
    alias = _alias_clickup(task_id)
    url = task.get("url") if isinstance(task.get("url"), str) and task.get("url") else "https://app.clickup.com/t/{}".format(task_id)
    record = {
        "id": alias,
        "business": source["business"],
        "type": source["type"],
        "stage": stage,
        "bucket": bucket,
        "age_d": _age_days(updated, now) if updated else None,
        "url": url,
        "_kind": record_kind,
        "_updated": updated.isoformat() if updated else None,
    }
    has_income_field = False
    if record_kind == "cases":
        due_dt = _parse_epoch_ms(task.get("due_date"), now.tzinfo)
        income_field = _field_by_name(task.get("custom_fields"), config["_money_fields_norm"].get("income"))
        status_field = _field_by_name(task.get("custom_fields"), config["_money_fields_norm"].get("income_status"))
        size_field = _field_by_name(task.get("custom_fields"), config["_money_fields_norm"].get("case_size"))
        has_income_field = income_field is not None
        record["due"] = due_dt.date().isoformat() if due_dt else None
        record["overdue"] = bool(due_dt and due_dt.date() < now.date() and bucket in CASE_STALE_BUCKETS)
        record["size"] = _money_value(size_field.get("value")) if size_field else None
        record["income"] = _money_value(income_field.get("value")) if income_field else None
        record["income_status"] = _dropdown_value(status_field, config["_income_status_map_norm"])
    else:
        has_income_field = _field_by_name(task.get("custom_fields"), config["_money_fields_norm"].get("income")) is not None
    record["stale"] = _stale_for(record, config)
    return record, initials(task_name), raw_status if isinstance(raw_status, str) else "", has_income_field


def _normalise_airtable_record(record_data: dict, source: dict, config: dict, now: dt.datetime) -> Tuple[dict, Optional[str], Optional[str]]:
    record_id = str(record_data["id"])
    fields = record_data.get("fields", {})
    raw_status = fields.get(source["status_field"], "")
    if not isinstance(raw_status, str):
        raw_status = ""
    stage, bucket, record_kind = _bucket_for(source, raw_status)
    raw_updated = fields.get(source.get("updated_field")) if source.get("updated_field") else None
    updated = _normalise_updated(raw_updated, record_data.get("createdTime"), now.tzinfo, now)
    name = fields.get(source["name_field"], "")
    if not isinstance(name, str):
        name = ""
    record = {
        "id": _alias_airtable(source["base"], source["table"], record_id),
        "business": source["business"],
        "type": source["type"],
        "stage": stage,
        "bucket": bucket,
        "age_d": _age_days(updated, now) if updated else None,
        "url": "https://airtable.com/{}/{}/{}".format(source["base"], source["table"], record_id),
        "_kind": record_kind,
        "_updated": updated.isoformat() if updated else None,
        "stale": False,
    }
    record["stale"] = _stale_for(record, config)
    return record, initials(name), raw_status


def _cache_path(cache_dir: Path, source_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", source_id)
    return cache_dir / (safe + ".json")


def _read_cache(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("records"), list):
            return None
        if not isinstance(data.get("fetched_at"), (int, float)):
            return None
        return data
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _atomic_write(path: Path, payload: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd = None
    temp_path = None
    try:
        fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".")
        temp_path = Path(temp_name)
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), mode)
        os.replace(str(temp_path), str(path))
    finally:
        if fd is not None:
            os.close(fd)
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


def _json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _source_id(source: dict) -> str:
    if source["system"] == "clickup":
        return "cu:" + source["id"]
    return "at:{}/{}".format(source["base"], source["table"])


def _prepare_record(record: dict, source: dict, config: dict, now: dt.datetime) -> dict:
    output = dict(record)
    updated = _parse_iso(output.get("_updated"), now.tzinfo)
    output["age_d"] = _age_days(updated, now) if updated else None
    if output.get("_kind") == "cases":
        due = output.get("due")
        try:
            due_date = dt.date.fromisoformat(due) if isinstance(due, str) else None
        except ValueError:
            due_date = None
        output["overdue"] = bool(due_date and due_date < now.date() and output.get("bucket") in CASE_STALE_BUCKETS)
    output["stale"] = _stale_for(output, config)
    return output


def _sum_values(records: Sequence[dict], field: str) -> Optional[Any]:
    values = [record.get(field) for record in records if record.get(field) is not None]
    if not values:
        return None
    total = sum(values)
    if isinstance(total, float) and total.is_integer():
        return int(total)
    return total


def _coverage(records: Sequence[dict], field: str) -> List[int]:
    return [sum(record.get(field) is not None for record in records), len(records)]


def _totals_for(records: List[dict], business_ids: set, source_rows: List[dict], all_scope: bool = False) -> dict:
    scoped = [record for record in records if record.get("business") in business_ids]
    cases = [record for record in scoped if record.get("_kind") == "cases"]
    leads = [record for record in scoped if record.get("_kind") == "leads"]
    active_money_cases = [record for record in cases if record.get("bucket") in ("open", "submitted")]
    submitted = [record for record in cases if record.get("bucket") == "submitted"]
    submitted_counted = [record for record in submitted if record.get("income_status") != "unmapped"]
    open_cases = [record for record in cases if record.get("bucket") == "open"]
    won = [record for record in cases if record.get("bucket") == "closed_won"]
    won_pending = [record for record in won if record.get("income_status") == "pending"]
    won_unknown = [record for record in won if record.get("income_status") is None]
    income_submitted = _sum_values(submitted_counted, "income")
    income_won_unpaid = _sum_values(won_pending, "income")
    if income_submitted is None and income_won_unpaid is None:
        income_outstanding = None
    else:
        income_outstanding = (income_submitted or 0) + (income_won_unpaid or 0)
    business_sources = [row for row in source_rows if row["business"] in business_ids]
    money_setup = any(row.get("money_fields", False) for row in business_sources)
    result = {
        "cases_open": len(open_cases),
        "cases_submitted": len(submitted),
        "cases_won": len(won),
        "cases_lost": sum(record.get("bucket") == "closed_lost" for record in cases),
        "retainer": sum(record.get("bucket") == "retainer" for record in cases),
        "servicing": sum(record.get("bucket") == "servicing" for record in cases),
        "unmapped": sum(record.get("bucket") == "unmapped" for record in scoped),
        "overdue": sum(bool(record.get("overdue")) for record in cases),
        "no_due": sum(record.get("bucket") in CASE_STALE_BUCKETS and record.get("due") is None for record in cases),
        "stale_cases": sum(record.get("bucket") in CASE_STALE_BUCKETS and bool(record.get("stale")) for record in cases),
        "income_submitted": income_submitted,
        "income_won_unpaid": income_won_unpaid,
        "income_status_unknown": _sum_values(won_unknown, "income"),
        "income_outstanding": income_outstanding,
        "income_pipeline": _sum_values(open_cases, "income"),
        "income_coverage": _coverage(active_money_cases, "income"),
        "case_size_total": None if all_scope else _sum_values(active_money_cases, "size"),
        "case_size_coverage": _coverage(active_money_cases, "size"),
        "money_fields": money_setup,
    }
    for bucket in sorted(LEAD_BUCKETS):
        result["leads_" + bucket] = sum(record.get("bucket") == bucket for record in leads)
    result["leads_stale"] = sum(bool(record.get("stale")) for record in leads)
    result["leads_to_contact"] = sum(record.get("bucket") == "outstanding" and not record.get("stale") for record in leads)
    return result


def _case_sort_key(record: dict) -> tuple:
    bucket = record.get("bucket")
    if bucket == "submitted":
        group = 0
    elif bucket == "open":
        group = 1
    elif bucket == "closed_won" and record.get("income_status") == "pending":
        group = 2
    elif bucket == "closed_won":
        group = 3
    elif bucket == "closed_lost":
        group = 4
    else:
        group = 5
    due = record.get("due") or "9999-12-31"
    return (group, 0 if record.get("overdue") else 1, due, -int(record.get("age_d") or 0), record.get("id", ""))


def _lead_sort_key(record: dict) -> tuple:
    bucket = record.get("bucket")
    if bucket == "outstanding" and not record.get("stale"):
        group = 0
    elif bucket == "potential":
        group = 1
    elif bucket == "contacted":
        group = 2
    elif bucket == "to_review":
        group = 3
    elif bucket == "outstanding":
        group = 4
    else:
        group = 5
    return (group, -int(record.get("age_d") or 0), record.get("id", ""))


def _public_record(record: dict) -> dict:
    return {key: value for key, value in record.items() if not key.startswith("_")}


def _needs(records: List[dict], source_rows: List[dict], counted_business_ids: set) -> List[dict]:
    scoped = [record for record in records if record.get("business") in counted_business_ids]
    relevant_sources = [row for row in source_rows if row.get("business") in counted_business_ids]
    cases = [record for record in scoped if record.get("_kind") == "cases"]
    active = [record for record in cases if record.get("bucket") in CASE_STALE_BUCKETS]
    missing_income = [record for record in active if record.get("income") is None]
    unmapped = [record for record in scoped if record.get("bucket") == "unmapped"]
    unmapped_income_status = [record for record in cases if record.get("income_status") == "unmapped"]
    overdue = [record for record in cases if record.get("overdue")]
    no_due = [record for record in active if record.get("due") is None]
    failed_count = sum(not row.get("ok") for row in relevant_sources)
    has_money_fields = any(row.get("money_fields") for row in relevant_sources)
    candidates = [
        ("source_failed", failed_count, []),
        ("unmapped", len(unmapped), [record["id"] for record in unmapped]),
        ("income_status_unmapped", len(unmapped_income_status), [record["id"] for record in unmapped_income_status]),
        ("overdue", len(overdue), [record["id"] for record in overdue]),
        ("no_due", len(no_due), [record["id"] for record in no_due]),
    ]
    if has_money_fields:
        candidates.append(("no_income", len(missing_income), [record["id"] for record in missing_income]))
    else:
        candidates.append(("income_not_set_up", len(active), [record["id"] for record in active]))
    return [{"code": code, "n": count, "ids": ids[:20]} for code, count, ids in candidates if count > 0]


def _write_source_cache(cache_dir: Path, source: dict, records: List[dict], money_fields: bool, complete: bool) -> None:
    if not complete:
        return
    data = {"fetched_at": time.time(), "records": records, "money_fields": bool(money_fields), "complete": bool(complete)}
    _atomic_write(_cache_path(cache_dir, _source_id(source)), _json_bytes(data))


def _sync(config_path: Path, out: Path, env_file: Optional[str], now_value: Optional[str]) -> int:
    try:
        config = _load_config(config_path)
        timezone = ZoneInfo(config["timezone"])
        now = _parse_now(now_value, timezone)
    except ConfigError as exc:
        print("config error: {}".format(exc), file=sys.stderr)
        return 2
    try:
        out.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(str(out), 0o700)
    except OSError:
        print("cannot create output directory", file=sys.stderr)
        return 2
    lock_path = out / ".pulse.lock"
    lock_fd = None
    try:
        lock_fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
        os.fchmod(lock_fd, 0o600)
        try:
            import fcntl
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another sync is running", file=sys.stderr)
            os.close(lock_fd)
            return 3
        except OSError as exc:
            if getattr(exc, "errno", None) in (11, 35):
                print("another sync is running", file=sys.stderr)
                os.close(lock_fd)
                return 3
            raise
        tokens = _load_tokens(env_file)
        deadline = time.monotonic() + float(config["run_deadline_s"])
        cache_dir = out / "cache"
        source_rows: List[dict] = []
        all_records: List[dict] = []
        cache_updates: List[Tuple[dict, List[dict], bool, bool]] = []
        local_who: Dict[str, str] = {}
        local_unmapped: Dict[str, List[str]] = {}
        legacy_summaries: List[dict] = []
        for source in config["sources"]:
            source_id = _source_id(source)
            started = time.time()
            fetched_records: List[dict] = []
            raw_names: List[Tuple[str, Optional[str], str]] = []
            unmapped_raw: List[str] = []
            money_fields = False
            complete = False
            error = None
            try:
                if time.monotonic() >= deadline:
                    raise SourceError("deadline")
                token_key = "CLICKUP_API_TOKEN" if source["system"] == "clickup" else "AIRTABLE_API_KEY"
                token = tokens.get(token_key)
                if not token:
                    raise SourceError("token_missing")
                if source["system"] == "clickup":
                    raw_items, complete = _fetch_clickup(source, token, config, deadline)
                    for item in raw_items:
                        normalized, person_initials, raw_status, has_money = _normalise_clickup_task(item, source, config, now)
                        fetched_records.append(normalized)
                        raw_names.append((normalized["id"], person_initials, raw_status))
                        money_fields = money_fields or has_money
                        if normalized["bucket"] == "unmapped":
                            unmapped_raw.append(raw_status)
                else:
                    raw_items, complete = _fetch_airtable(source, token, config, deadline)
                    for item in raw_items:
                        normalized, person_initials, raw_status = _normalise_airtable_record(item, source, config, now)
                        fetched_records.append(normalized)
                        raw_names.append((normalized["id"], person_initials, raw_status))
                        if normalized["bucket"] == "unmapped":
                            unmapped_raw.append(raw_status)
                if complete:
                    cache_updates.append((source, fetched_records, money_fields, complete))
            except SourceError as exc:
                error = exc.code
            except Exception as exc:
                error = _response_error(exc)
            cached = None
            stale = False
            age_s = 0
            used_records = fetched_records
            if error is not None:
                cached = _read_cache(_cache_path(cache_dir, source_id))
                if cached:
                    stale = True
                    age_s = max(0, int(time.time() - float(cached["fetched_at"])))
                    money_fields = bool(cached.get("money_fields", False))
                    complete = bool(cached.get("complete", False))
                    used_records = [
                        _prepare_record(record, source, config, now)
                        for record in cached["records"] if isinstance(record, dict)
                    ]
                else:
                    age_s = None
                    money_fields = False
                    complete = False
                    used_records = []
            else:
                age_s = 0
            source_row = {
                "id": source_id,
                "system": source["system"],
                "name": source["name"],
                "business": source["business"],
                "kind": source["kind"],
                "legacy": bool(source.get("legacy", False)),
                "ok": error is None,
                "complete": bool(complete),
                "stale": stale,
                "age_s": age_s,
                "n": len(used_records),
                "error": error,
                "money_fields": bool(money_fields),
                "unmapped_n": sum(record.get("bucket") == "unmapped" for record in used_records),
            }
            source_rows.append(source_row)
            if error is None:
                for alias, person_initials, raw_status in raw_names:
                    matching = next((record for record in fetched_records if record["id"] == alias), None)
                    if matching and (
                        not source.get("legacy")
                        or (matching.get("age_d") is not None and matching["age_d"] <= config["lead_window_days"])
                    ):
                        if person_initials:
                            local_who[alias] = person_initials
                        if matching.get("bucket") == "unmapped":
                            local_unmapped.setdefault(source_id, [])
                            if raw_status not in local_unmapped[source_id]:
                                local_unmapped[source_id].append(raw_status)
            source_records_for_scope = []
            for record in used_records:
                prepared = _prepare_record(record, source, config, now)
                if source.get("legacy") and (
                    prepared.get("age_d") is None or prepared["age_d"] > config["lead_window_days"]
                ):
                    continue
                source_records_for_scope.append(prepared)
                all_records.append(prepared)
            if source.get("legacy"):
                source_updated = [_parse_iso(record.get("_updated"), timezone) for record in used_records]
                source_updated = [value for value in source_updated if value is not None]
                newest = max(source_updated) if source_updated else None
                legacy_summaries.append({
                    "source": source_id,
                    "n_total": len(used_records),
                    "n_counted": len(source_records_for_scope),
                    "last_touched": newest.date().isoformat() if newest else None,
                })
        businesses_out = []
        for business in config["businesses"]:
            businesses_out.append({
                "id": business["id"],
                "name": business["name"],
                "counted": business["counted"],
                "note_code": business.get("note_code"),
            })
        counted_ids = {business["id"] for business in config["businesses"] if business["counted"]}
        totals: Dict[str, dict] = {"all": _totals_for(all_records, counted_ids, source_rows, all_scope=True)}
        for business in config["businesses"]:
            totals[business["id"]] = _totals_for(all_records, {business["id"]}, source_rows)
        case_records = [
            record for record in all_records
            if record.get("_kind") == "cases" and (
                record.get("bucket") in ("open", "submitted", "unmapped")
                or (record.get("bucket") == "closed_won" and record.get("income_status") in ("pending", "unmapped"))
                or record.get("income_status") == "unmapped"
            )
        ]
        lead_records = [record for record in all_records if record.get("_kind") == "leads"]
        case_records.sort(key=_case_sort_key)
        lead_records.sort(key=_lead_sort_key)
        needs_out = _needs(all_records, source_rows, counted_ids)
        needed_ids = {record_id for need in needs_out for record_id in need.get("ids", [])}

        def select_records(records: List[dict], maximum: int, sort_key: Any) -> List[dict]:
            required = [record for record in records if record.get("id") in needed_ids]
            required_ids = {record.get("id") for record in required}
            selected = list(required)
            selected.extend(
                record for record in records
                if record.get("id") not in required_ids and len(selected) < maximum
            )
            selected.sort(key=sort_key)
            return selected

        cases_out = [_public_record(record) for record in select_records(case_records, int(config["max_cases"]), _case_sort_key)]
        leads_out = [_public_record(record) for record in select_records(lead_records, int(config["max_leads"]), _lead_sort_key)]
        pulse_data = {
            "v": 1,
            "at": now.isoformat(timespec="seconds"),
            "tz": config["timezone"],
            "currency": config["currency"],
            "businesses": businesses_out,
            "sources": source_rows,
            "totals": totals,
            "needs": needs_out,
            "cases": cases_out,
            "leads": leads_out,
            "legacy": legacy_summaries,
            "excluded": config.get("excluded", []),
            "unknowns": config.get("unknowns", []),
        }
        pulse_bytes = _json_bytes(pulse_data)
        while len(pulse_bytes) > 25 * 1024 and (
            any(record.get("id") not in needed_ids for record in pulse_data["cases"])
            or any(record.get("id") not in needed_ids for record in pulse_data["leads"])
        ):
            removable_cases = [row for row in pulse_data["cases"] if row.get("id") not in needed_ids]
            removable_leads = [row for row in pulse_data["leads"] if row.get("id") not in needed_ids]
            if len(removable_cases) >= len(removable_leads) and removable_cases:
                pulse_data["cases"].remove(removable_cases[-1])
            elif removable_leads:
                pulse_data["leads"].remove(removable_leads[-1])
            elif removable_cases:
                pulse_data["cases"].remove(removable_cases[-1])
            pulse_bytes = _json_bytes(pulse_data)
        if len(pulse_bytes) > 25 * 1024:
            print("pulse.json exceeds the 25 KB limit", file=sys.stderr)
            return 2
        violations = _violations(pulse_data, _allowlist(config))
        if violations:
            for item in violations:
                print("allowlist violation at {}".format(item), file=sys.stderr)
            return 2
        local_data = {"who": local_who, "unmapped": local_unmapped}
        for source, records, has_money_fields, complete in cache_updates:
            _write_source_cache(cache_dir, source, records, has_money_fields, complete)
        _atomic_write(out / "pulse.json", pulse_bytes)
        _atomic_write(out / "local.json", _json_bytes(local_data))
        case_count = sum(record.get("_kind") == "cases" for record in all_records)
        lead_count = sum(record.get("_kind") == "leads" for record in all_records)
        failed_count = sum(not row["ok"] for row in source_rows)
        print("sync complete: cases={} leads={} sources_failed={}".format(case_count, lead_count, failed_count))
        return 0
    except OSError:
        print("sync output error", file=sys.stderr)
        return 2
    finally:
        if lock_fd is not None:
            try:
                os.close(lock_fd)
            except OSError:
                pass


def _allowlist(config: dict) -> dict:
    source_ids = {_source_id(source) for source in config.get("sources", [])}
    stages = {"unmapped"}
    types = {"cases": set(), "leads": set()}
    for source in config.get("sources", []):
        stages.update(key.strip().lower() for key in source.get("statuses", {}))
        types[source["kind"]].add(source["type"])
    return {
        "business_ids": set(config.get("_business_ids", set())),
        "source_ids": source_ids,
        "business_names": {row["name"] for row in config.get("businesses", [])},
        "source_names": {row["name"] for row in config.get("sources", [])},
        "types": types,
        "stages": stages,
        "buckets": CASE_BUCKETS | LEAD_BUCKETS | {"unmapped"},
        "need_codes": NEED_CODES,
        "error_codes": ERROR_CODES,
        "note_codes": {row.get("note_code") for row in config.get("businesses", []) if row.get("note_code")},
        "income_statuses": {"pending", "paid", "clawed_back", "unmapped"},
        "currency": {config["currency"]},
        "timezone": {config["timezone"]},
        "excluded": set(config.get("excluded", [])),
        "unknowns": set(config.get("unknowns", [])),
        "special_totals_keys": set(config.get("_business_ids", set())) | source_ids,
        "airtable_tables": {(source["base"], source["table"]) for source in config.get("sources", []) if source["system"] == "airtable"},
    }


def _is_iso_string(value: str) -> bool:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            dt.date.fromisoformat(value)
            return True
        if "T" in value:
            text = value[:-1] + "+00:00" if value.endswith("Z") else value
            dt.datetime.fromisoformat(text)
            return True
    except ValueError:
        return False
    return False


def _url_allowed(value: str, path: str, data: Any, allowed: dict) -> bool:
    match = re.fullmatch(r"https://app\.clickup\.com/t/([A-Za-z0-9]+)", value)
    if match:
        record_match = re.fullmatch(r"\$\.(cases|leads)\[(\d+)\]\.url", path)
        if not record_match:
            return False
        rows = data.get(record_match.group(1), []) if isinstance(data, dict) else []
        index = int(record_match.group(2))
        if index >= len(rows) or not isinstance(rows[index], dict):
            return False
        return rows[index].get("id") == _alias_clickup(match.group(1))
    for base, table in allowed["airtable_tables"]:
        prefix = "https://airtable.com/{}/{}/".format(base, table)
        if value.startswith(prefix):
            record_match = re.fullmatch(re.escape(prefix) + r"([A-Za-z0-9]+)", value)
            row_match = re.fullmatch(r"\$\.(cases|leads)\[(\d+)\]\.url", path)
            if not record_match or not row_match:
                return False
            rows = data.get(row_match.group(1), [])
            index = int(row_match.group(2))
            if index >= len(rows) or not isinstance(rows[index], dict):
                return False
            return rows[index].get("id") == _alias_airtable(base, table, record_match.group(1))
    return False


def _value_allowed(value: str, path: str, data: Any, allowed: dict) -> bool:
    if path == "$.tz":
        return value in allowed["timezone"]
    if path == "$.currency":
        return value in allowed["currency"]
    if path == "$.at" or re.fullmatch(r"\$\.(cases|leads)\[\d+\]\.due", path) or re.fullmatch(r"\$\.legacy\[\d+\]\.last_touched", path):
        return _is_iso_string(value)
    if re.fullmatch(r"\$\.businesses\[\d+\]\.name", path):
        return value in allowed["business_names"]
    if re.fullmatch(r"\$\.sources\[\d+\]\.name", path):
        return value in allowed["source_names"]
    if re.fullmatch(r"\$\.(cases|leads)\[\d+\]\.type", path):
        kind = "cases" if path.startswith("$.cases[") else "leads"
        return value in allowed["types"][kind]
    if path.endswith(".name"):
        return False
    if re.fullmatch(r"\$\.needs\[\d+\]\.ids\[\d+\]", path):
        return bool(re.fullmatch(r"(?:CU|AT)-[0-9A-F]{10}", value))
    if path.endswith(".id"):
        if re.fullmatch(r"\$\.businesses\[\d+\]\.id", path):
            return value in allowed["business_ids"]
        if re.fullmatch(r"\$\.sources\[\d+\]\.id", path):
            return value in allowed["source_ids"]
        if re.fullmatch(r"\$\.(cases|leads)\[\d+\]\.id", path) or re.fullmatch(r"\$\.needs\[\d+\]\.ids\[\d+\]", path):
            return bool(re.fullmatch(r"(?:CU|AT)-[0-9A-F]{10}", value))
        return False
    field = re.sub(r"\[\d+\]$", "", path.rsplit(".", 1)[-1])
    if field == "business":
        if not re.fullmatch(r"\$\.sources\[\d+\]\.business", path) and not re.fullmatch(r"\$\.(cases|leads)\[\d+\]\.business", path):
            return False
        return value in allowed["business_ids"]
    if field == "source":
        if not re.fullmatch(r"\$\.legacy\[\d+\]\.source", path):
            return False
        return value in allowed["source_ids"]
    if field == "stage":
        if not re.fullmatch(r"\$\.(cases|leads)\[\d+\]\.stage", path):
            return False
        return value in allowed["stages"]
    if field == "bucket":
        if not re.fullmatch(r"\$\.(cases|leads)\[\d+\]\.bucket", path):
            return False
        return value in allowed["buckets"]
    if field == "code":
        if not re.fullmatch(r"\$\.needs\[\d+\]\.code", path):
            return False
        return value in allowed["need_codes"]
    if field == "error":
        if not re.fullmatch(r"\$\.sources\[\d+\]\.error", path):
            return False
        return value in allowed["error_codes"]
    if field == "system":
        if not re.fullmatch(r"\$\.sources\[\d+\]\.system", path):
            return False
        return value in ("clickup", "airtable")
    if field == "kind":
        if not re.fullmatch(r"\$\.sources\[\d+\]\.kind", path):
            return False
        return value in ("cases", "leads")
    if field == "income_status":
        if not re.fullmatch(r"\$\.cases\[\d+\]\.income_status", path):
            return False
        return value in allowed["income_statuses"]
    if field == "note_code":
        if not re.fullmatch(r"\$\.businesses\[\d+\]\.note_code", path):
            return False
        return value in allowed["note_codes"]
    if field in ("excluded", "unknowns"):
        if not re.fullmatch(r"\$\.%s\[\d+\]" % field, path):
            return False
        return value in allowed[field]
    if field == "url":
        return _url_allowed(value, path, data, allowed)
    return False


def _violations(data: Any, allowed: dict) -> List[str]:
    bad = []
    plain_key = re.compile(r"[a-z0-9_]+\Z")
    special_totals_keys = set(allowed["special_totals_keys"])
    if isinstance(data, dict):
        for collection in (data.get("cases", []), data.get("leads", [])):
            if isinstance(collection, list):
                special_totals_keys.update(
                    row.get("id") for row in collection
                    if isinstance(row, dict) and isinstance(row.get("id"), str)
                    and re.fullmatch(r"(?:CU|AT)-[0-9A-F]{10}", row["id"])
                )

    def walk(value: Any, path: str) -> None:
        if isinstance(value, str):
            if not _value_allowed(value, path, data, allowed):
                bad.append(path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, "{}[{}]".format(path, index))
        elif isinstance(value, dict):
            for key, child in value.items():
                key_path = "{}.{}".format(path, key)
                key_ok = isinstance(key, str) and bool(plain_key.fullmatch(key))
                if path == "$.totals" and key in special_totals_keys:
                    key_ok = True
                if not key_ok:
                    bad.append(path)
                    continue
                walk(child, key_path)

    walk(data, "$")
    return sorted(set(bad))


def _check(config_path: Path, out: Path) -> int:
    try:
        config = _load_config(config_path)
    except ConfigError as exc:
        print("config error: {}".format(exc), file=sys.stderr)
        return 2
    path = out / "pulse.json"
    try:
        raw = path.read_bytes()
    except OSError:
        print("pulse.json is missing or unreadable", file=sys.stderr)
        return 1
    size = len(raw)
    if size > 25 * 1024:
        print("pulse.json exceeds 25 KB", file=sys.stderr)
        return 1
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        print("pulse.json is not valid JSON", file=sys.stderr)
        return 1
    required_types = {
        "v": int, "at": str, "tz": str, "currency": str, "businesses": list, "sources": list,
        "totals": dict, "needs": list, "cases": list, "leads": list, "legacy": list,
        "excluded": list, "unknowns": list,
    }
    if not isinstance(data, dict):
        print("pulse.json must be an object", file=sys.stderr)
        return 1
    bad = []
    for key, expected in required_types.items():
        wrong_type = type(data.get(key)) is not expected if key == "v" else not isinstance(data.get(key), expected)
        if key not in data or wrong_type or (key == "v" and data[key] != 1):
            bad.append("$." + key)
    for key in ("excluded", "unknowns"):
        if key in data and any(not isinstance(item, str) for item in data[key]):
            bad.append("$." + key)
    if bad:
        for item in bad:
            print("invalid value at {}".format(item), file=sys.stderr)
        return 1
    bad.extend(_violations(data, _allowlist(config)))
    if bad:
        for item in bad:
            print("allowlist violation at {}".format(item), file=sys.stderr)
        return 1
    print("check ok ({} bytes)".format(size))
    return 0


def _install(dest: Path) -> int:
    try:
        dest.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(str(dest), 0o700)
        script_source = Path(__file__).resolve()
        shutil.copyfile(str(script_source), str(dest / "pulse.py"))
        print("copied pulse.py")
        template = script_source.with_name("template.html")
        if template.is_file():
            shutil.copyfile(str(template), str(dest / "template.html"))
            print("copied template.html")
        config_dest = dest / "config.json"
        if config_dest.exists():
            print("config.json kept")
        else:
            example = script_source.with_name("config.example.json")
            shutil.copyfile(str(example), str(config_dest))
            os.chmod(str(config_dest), 0o600)
            print("copied config.json; ids must be filled in")
        return 0
    except OSError:
        print("install failed", file=sys.stderr)
        return 1


def _format_money(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
        if not amount.is_finite():
            return None
        rounded = int(amount.quantize(Decimal("1"), rounding="ROUND_HALF_UP"))
    except (InvalidOperation, ValueError, OverflowError):
        return None
    return "S$" + format(rounded, ",d")


def _noscript_summary(pulse_data: dict) -> str:
    totals = pulse_data.get("totals", {}).get("all", {})
    pending = int(totals.get("cases_open") or 0) + int(totals.get("cases_submitted") or 0)
    income = _format_money(totals.get("income_outstanding")) or "not recorded yet"
    to_contact = int(totals.get("leads_to_contact") or 0)
    to_review = int(totals.get("leads_to_review") or 0)
    return (
        "Pending cases: {}. Outstanding income: {}. Leads to contact: {}. To review: {}."
        .format(pending, income, to_contact, to_review)
    )


def _render(out: Path) -> Optional[bytes]:
    try:
        pulse_data = json.loads((out / "pulse.json").read_text(encoding="utf-8"))
        local_data = json.loads((out / "local.json").read_text(encoding="utf-8"))
        if not isinstance(pulse_data, dict) or not isinstance(local_data, dict):
            raise ValueError("data roots must be objects")
        template = Path(__file__).resolve().with_name("template.html").read_text(encoding="utf-8")
        marker = '<script id="pulse-data" type="application/json">/*PULSE_DATA*/</script>'
        if template.count(marker) != 1 or template.count("/*PULSE_NOSCRIPT*/") != 1:
            raise ValueError("template placeholders are invalid")
        payload = json.dumps(
            {"pulse": pulse_data, "local": local_data},
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        page = template.replace(marker, marker.replace("/*PULSE_DATA*/", payload))
        page = page.replace("/*PULSE_NOSCRIPT*/", html.escape(_noscript_summary(pulse_data), quote=True))
        return page.encode("utf-8")
    except (OSError, ValueError, TypeError, InvalidOperation):
        return None


def _write_render(out: Path, announce: bool = True) -> int:
    page_bytes = _render(out)
    if page_bytes is None:
        if announce:
            print("render failed: pulse data or template is missing or invalid", file=sys.stderr)
        return 1
    try:
        _atomic_write(out / "pulse.html", page_bytes, 0o600)
    except OSError:
        if announce:
            print("render failed: pulse data or template is missing or invalid", file=sys.stderr)
        return 1
    if announce:
        print("render complete: pulse.html ({} bytes)".format(len(page_bytes)))
    return 0


def _json_response(ok: bool, code: Optional[str] = None) -> bytes:
    value = {"ok": ok}
    if code is not None:
        value["code"] = code
    return _json_bytes(value)


class _PulseRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 15
    server_version = "Pulse"
    sys_version = ""
    config_path: Path
    out: Path

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        if body:
            self.wfile.write(body)

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        body = b"Not found" if code == 404 else b"Request rejected"
        self._send(code, body, "text/plain; charset=utf-8")

    def _host_is_local(self) -> bool:
        port = int(self.server.server_port)
        expected = "127.0.0.1:{}".format(port)
        if port == 80:
            expected = "127.0.0.1"
        return self.headers.get("Host") == expected

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _unsupported_method(self) -> None:
        if not self._host_is_local():
            self._send(403, b"Forbidden", "text/plain; charset=utf-8")
        elif self._path() not in ("/", "/refresh"):
            self._send(404, b"Not found", "text/plain; charset=utf-8")
        else:
            self._send(405, b"Method not allowed", "text/plain; charset=utf-8")

    def do_HEAD(self) -> None:
        self._unsupported_method()

    def do_PUT(self) -> None:
        self._unsupported_method()

    def do_DELETE(self) -> None:
        self._unsupported_method()

    def do_PATCH(self) -> None:
        self._unsupported_method()

    def do_OPTIONS(self) -> None:
        self._unsupported_method()

    def do_TRACE(self) -> None:
        self._unsupported_method()

    def do_CONNECT(self) -> None:
        self._unsupported_method()

    def do_GET(self) -> None:
        if not self._host_is_local():
            self._send(403, b"Forbidden", "text/plain; charset=utf-8")
            return
        if self._path() != "/":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        body = _render(self.out)
        if body is None:
            self._send(503, b"Pulse data unavailable", "text/plain; charset=utf-8")
            return
        self._send(200, body, "text/html; charset=utf-8")

    def do_POST(self) -> None:
        if not self._host_is_local():
            self._send(403, _json_response(False, "forbidden"), "application/json; charset=utf-8")
            return
        if self._path() != "/refresh":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        expected_origin = "http://127.0.0.1:{}".format(int(self.server.server_port))
        origin = self.headers.get("Origin")
        if self.headers.get("X-Pulse") != "1" or (origin is not None and origin != expected_origin):
            self._send(403, _json_response(False, "forbidden"), "application/json; charset=utf-8")
            return
        sync_code = _sync(self.config_path, self.out, None, None)
        if sync_code != 0:
            code = "sync_busy" if sync_code == 3 else "sync_failed"
            status = 503 if sync_code == 3 else 500
            self._send(status, _json_response(False, code), "application/json; charset=utf-8")
            return
        if _render(self.out) is None:
            self._send(500, _json_response(False, "render_failed"), "application/json; charset=utf-8")
            return
        self._send(200, _json_response(True), "application/json; charset=utf-8")


def _make_server(config_path: Path, out: Path, port: int) -> HTTPServer:
    handler = type(
        "PulseRequestHandler",
        (_PulseRequestHandler,),
        {"config_path": config_path, "out": out},
    )
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server


def _serve(config_path: Path, out: Path, port: int) -> int:
    try:
        server = _make_server(config_path, out, port)
    except (OSError, OverflowError, ValueError):
        print("cannot bind Pulse server to 127.0.0.1", file=sys.stderr)
        return 1
    print("Pulse listening at http://127.0.0.1:{}".format(server.server_port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only Keystal Pulse data core")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("sync", "check", "render"):
        child = subparsers.add_parser(command)
        child.add_argument("--config")
        child.add_argument("--out")
        if command == "sync":
            child.add_argument("--env-file")
            child.add_argument("--now")
    serve_parser = subparsers.add_parser("serve")
    serve_parser.add_argument("--config")
    serve_parser.add_argument("--out")
    serve_parser.add_argument("--port", type=int, default=8770)
    install_parser = subparsers.add_parser("install")
    install_parser.add_argument("--dest", default="~/Keystal/outputs/keystal-pulse")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "install":
        return _install(Path(args.dest).expanduser().resolve())
    config_path = _config_path(args.config)
    out = _out_path(args.out, config_path)
    if args.command == "check":
        return _check(config_path, out)
    if args.command == "render":
        return _write_render(out)
    if args.command == "serve":
        return _serve(config_path, out, args.port)
    return _sync(config_path, out, args.env_file, args.now)


if __name__ == "__main__":
    raise SystemExit(main())
