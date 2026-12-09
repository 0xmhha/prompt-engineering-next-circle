"""Independent post-build HTML auditor for HR Insight dashboards (FR-42, FR-38)."""

from __future__ import annotations

import datetime
import html
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Mapping, Sequence

from pii_masker.detectors import scan_text_for_hard_drop

_K_MIN: int = 5

_FORBIDDEN_JSON_KEYS: frozenset[str] = frozenset(
    {
        "sex",
        "birth_date",
        "age",
        "age_band",
        "nationality",
        "marital_status",
        "residence_district",
        "residence_region",
        "sick_days",
        "health_leave_12m",
        "health_leave_requests",
        "attendance_sick_days",
        "fairness_audit",
        "audit_tables",
        "employee_id",
        "employee_ids",
        "employee_records",
        "identifiers_by_id",
        "name",
        "names",
        "person_records",
        "hr_employee_context",
    }
)

_EXEMPT_DATE_KEYS: frozenset[str] = frozenset(
    {
        "build_time",
        "generated_at",
        "effective_to",
        "horizon_end",
    }
)

_URL_ATTRS: frozenset[str] = frozenset(
    {"src", "href", "xlink:href", "action", "data", "poster", "srcset", "formaction"}
)
_DISALLOWED_TAGS: frozenset[str] = frozenset({"iframe", "object", "embed", "frame", "base"})
_EXTERNAL_URI_RE = re.compile(
    r"^\s*(?:https?:|//|ws:|wss:|ftp:|javascript:|vbscript:)",
    re.IGNORECASE,
)
_CSS_URL_RE = re.compile(r"url\s*\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE | re.DOTALL)
_CSS_IMPORT_RE = re.compile(r"@import\b", re.IGNORECASE)
_JS_NETWORK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("fetch", re.compile(r"\bfetch\s*\(", re.IGNORECASE)),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")),
    ("WebSocket", re.compile(r"\bWebSocket\b")),
    ("dynamic_import", re.compile(r"\bimport\s*\(")),
    ("sendBeacon", re.compile(r"\bsendBeacon\s*\(")),
    ("EventSource", re.compile(r"\bEventSource\b")),
    ("external_url_in_script", re.compile(r"https?://", re.IGNORECASE)),
)
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s].*)?$")
_ISO_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


@dataclass(frozen=True)
class HtmlAuditResult:
    """Result of post-build HTML privacy, security, and suppression verification."""

    passed: bool
    violations: tuple[dict[str, str], ...]


class _HtmlInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.csp_values: list[str] = []
        self.bad_tags: list[tuple[str, str]] = []
        self.url_violations: list[tuple[str, str]] = []
        self.inline_handlers: list[tuple[str, str]] = []
        self.style_blocks: list[str] = []
        self.style_attrs: list[str] = []
        self.script_blocks: list[dict[str, Any]] = []
        self.visible_text_parts: list[str] = []
        self.attr_text_parts: list[str] = []
        self.tag_ids: set[str] = set()
        self._in_script: dict[str, Any] | None = None
        self._in_style: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t_low = tag.lower()
        attr_map: dict[str, str] = {}
        for k, v in attrs:
            k_low = k.lower()
            val = "" if v is None else v
            attr_map[k_low] = val
            if k_low == "id" and val:
                self.tag_ids.add(val)
            if k_low.startswith("on"):
                self.inline_handlers.append((t_low, k_low))
            if k_low in ("title", "alt", "aria-label", "data-division", "data-search", "value"):
                if val:
                    self.attr_text_parts.append(html.unescape(val))
            if k_low == "style" and val:
                self.style_attrs.append(val)
            if k_low in _URL_ATTRS and val:
                self._check_url_attr(t_low, k_low, val)

        if t_low in _DISALLOWED_TAGS:
            self.bad_tags.append((t_low, "disallowed_tag"))
        if t_low == "link":
            self.bad_tags.append((t_low, "link_tag_disallowed"))
        if t_low == "meta" and attr_map.get("http-equiv", "").strip().lower() == "content-security-policy":
            self.csp_values.append(attr_map.get("content", ""))

        if t_low == "script":
            if "src" in attr_map:
                self.url_violations.append(("script.src", attr_map["src"]))
            self._in_script = {
                "id": attr_map.get("id", ""),
                "type": attr_map.get("type", "").strip().lower(),
                "parts": [],
            }
        elif t_low == "style":
            self._in_style = []

    def _check_url_attr(self, tag: str, attr: str, raw_val: str) -> None:
        cleaned = html.unescape(raw_val).strip()
        if not cleaned or cleaned.startswith("#"):
            return
        if _EXTERNAL_URI_RE.match(cleaned):
            self.url_violations.append((f"{tag}.{attr}", raw_val))
            return
        if cleaned.lower().startswith("data:"):
            if tag == "img" and cleaned.lower().startswith("data:image/"):
                return
            self.url_violations.append((f"{tag}.{attr}", raw_val))
            return
        # Any non-fragment URL in src/href (like relative external asset) is forbidden in self-contained HTML
        self.url_violations.append((f"{tag}.{attr}", raw_val))

    def handle_endtag(self, tag: str) -> None:
        t_low = tag.lower()
        if t_low == "script" and self._in_script is not None:
            self._in_script["text"] = "".join(self._in_script.pop("parts"))
            self.script_blocks.append(self._in_script)
            self._in_script = None
        elif t_low == "style" and self._in_style is not None:
            self.style_blocks.append("".join(self._in_style))
            self._in_style = None

    def handle_data(self, data: str) -> None:
        if self._in_script is not None:
            self._in_script["parts"].append(data)
        elif self._in_style is not None:
            self._in_style.append(data)
        else:
            self.visible_text_parts.append(html.unescape(data))

    def handle_entityref(self, name: str) -> None:
        ch = html.unescape(f"&{name};")
        self.handle_data(ch)

    def handle_charref(self, name: str) -> None:
        ch = html.unescape(f"&#{name};")
        self.handle_data(ch)


def _add_violation(
    violations: list[dict[str, str]],
    rule: str,
    detail: str,
) -> None:
    violations.append({"rule": rule, "detail": detail})


def _parse_as_of_arg(as_of: datetime.date | str | None) -> datetime.date | None:
    if as_of is None:
        return None
    if isinstance(as_of, datetime.datetime):
        return as_of.date()
    if isinstance(as_of, datetime.date):
        return as_of
    text = str(as_of).strip()
    if not text:
        return None
    return datetime.date.fromisoformat(text)


def _parse_csp_directives(csp: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in csp.split(";"):
        stripped = part.strip()
        if not stripped:
            continue
        tokens = stripped.split(None, 1)
        directive = tokens[0].lower()
        value = tokens[1].lower() if len(tokens) > 1 else ""
        out[directive] = value
    return out


def _check_csp_and_resources(
    inspector: _HtmlInspector,
    violations: list[dict[str, str]],
) -> None:
    if not inspector.csp_values:
        _add_violation(violations, "csp_missing", "Missing Content-Security-Policy meta tag.")
    else:
        csp_raw = inspector.csp_values[0]
        directives = _parse_csp_directives(csp_raw)
        if directives.get("default-src") != "'none'":
            _add_violation(violations, "csp_policy", "CSP default-src must be 'none'.")
        if directives.get("object-src") != "'none'":
            _add_violation(violations, "csp_policy", "CSP object-src must be 'none'.")
        if directives.get("base-uri") != "'none'":
            _add_violation(violations, "csp_policy", "CSP base-uri must be 'none'.")
        if directives.get("form-action") != "'none'":
            _add_violation(violations, "csp_policy", "CSP form-action must be 'none'.")
        if "http:" in csp_raw.lower() or "https:" in csp_raw.lower() or "*" in csp_raw:
            _add_violation(violations, "csp_policy", "CSP must not allow network schemes or wildcards.")

    for tag, reason in inspector.bad_tags:
        _add_violation(violations, reason, f"Forbidden HTML tag <{tag}> found.")

    for where, val in inspector.url_violations:
        _add_violation(violations, "external_url", f"External or disallowed URL in {where}: {val!r}")

    for tag, attr in inspector.inline_handlers:
        _add_violation(violations, "inline_event_handler", f"Disallowed inline handler {attr} on <{tag}>.")

    for css_text in inspector.style_blocks + inspector.style_attrs:
        if _CSS_IMPORT_RE.search(css_text):
            _add_violation(violations, "css_import", "CSS @import is forbidden.")
        for m in _CSS_URL_RE.finditer(css_text):
            url_val = m.group(2).strip()
            if not url_val or url_val.startswith("#") or url_val.lower().startswith("data:image/"):
                continue
            _add_violation(violations, "css_external_url", f"Disallowed CSS url({url_val!r}).")

    for block in inspector.script_blocks:
        if block.get("type") == "application/json":
            continue
        code = block.get("text") or ""
        for label, pattern in _JS_NETWORK_PATTERNS:
            if pattern.search(code):
                _add_violation(violations, "script_network_api", f"Disallowed script construct {label!r} found.")


def _collect_json_strings_and_check_structure(
    obj: Any,
    *,
    cutoff_date: datetime.date | None,
    violations: list[dict[str, str]],
    strings_out: list[str],
    path: str = "root",
) -> None:
    if isinstance(obj, Mapping):
        if "prob_bucket" in obj or ("band" in obj and "score" in obj):
            _add_violation(
                violations,
                "per_person_record",
                f"Per-person record fields detected in embedded JSON at {path}",
            )
        for key, val in obj.items():
            k_str = str(key)
            k_low = k_str.lower()
            strings_out.append(k_str)
            if k_low in _FORBIDDEN_JSON_KEYS:
                _add_violation(
                    violations,
                    "forbidden_json_field",
                    f"Forbidden audit_only/identifier field {k_str!r} at {path}",
                )

            exempt_date = k_low in _EXEMPT_DATE_KEYS or k_low.startswith("contract_end")
            next_path = f"{path}.{k_str}"
            if isinstance(val, str) and not exempt_date and cutoff_date is not None:
                s_val = val.strip()
                m_date = _ISO_DATE_RE.match(s_val)
                if m_date:
                    try:
                        dt = datetime.date(int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3)))
                        if dt > cutoff_date:
                            _add_violation(
                                violations,
                                "post_as_of_date",
                                f"Post-as_of date {s_val!r} (> {cutoff_date.isoformat()}) at {next_path}",
                            )
                    except ValueError:
                        pass
                else:
                    m_month = _ISO_MONTH_RE.match(s_val)
                    if m_month:
                        y, mo = int(m_month.group(1)), int(m_month.group(2))
                        if 1 <= mo <= 12 and (y, mo) > (cutoff_date.year, cutoff_date.month):
                            _add_violation(
                                violations,
                                "post_as_of_date",
                                f"Post-as_of month {s_val!r} (> {cutoff_date.strftime('%Y-%m')}) at {next_path}",
                            )

            _collect_json_strings_and_check_structure(
                val,
                cutoff_date=cutoff_date,
                violations=violations,
                strings_out=strings_out,
                path=next_path,
            )
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _collect_json_strings_and_check_structure(
                item,
                cutoff_date=cutoff_date,
                violations=violations,
                strings_out=strings_out,
                path=f"{path}[{idx}]",
            )
    elif isinstance(obj, str):
        strings_out.append(obj)


def _check_band_counts_entry(
    label: str,
    n_val: int,
    entry: Mapping[str, Any],
    *,
    is_fallback: bool,
    violations: list[dict[str, str]],
) -> None:
    if is_fallback:
        for bad_k in ("band_counts", "band_shares", "expected_exits", "expected_exit_rate"):
            if bad_k in entry and entry[bad_k] is not None:
                _add_violation(
                    violations,
                    "fallback_risk_leak",
                    f"Fallback mode must not include {bad_k!r} at {label}",
                )
        return

    if entry.get("suppressed"):
        for k in ("band_counts", "band_shares"):
            sub = entry.get(k)
            if isinstance(sub, Mapping) and any(v is not None for v in sub.values()):
                _add_violation(violations, "suppressed_band_leak", f"Suppressed unit {label} leaked {k}")
        if entry.get("expected_exits") is not None or entry.get("expected_exit_rate") is not None:
            _add_violation(violations, "suppressed_exit_leak", f"Suppressed unit {label} leaked expected exits")
        return

    bc = entry.get("band_counts")
    bs = entry.get("band_shares")
    if not isinstance(bc, Mapping):
        return
    bands = ("High", "Medium", "Low")
    hidden_b = [b for b in bands if bc.get(b) is None]
    shown_b = [b for b in bands if bc.get(b) is not None]
    for b in shown_b:
        c = int(bc[b])
        if c < _K_MIN or (n_val - c) < _K_MIN:
            _add_violation(
                violations,
                "band_count_suppression",
                f"Band {b} count={c} out of n={n_val} violates k={_K_MIN} / n-c<{_K_MIN} at {label}",
            )
    if len(hidden_b) == 1:
        _add_violation(
            violations,
            "band_complement_suppression",
            f"Single hidden band {hidden_b[0]} recoverable at {label}",
        )
    elif hidden_b:
        residual = n_val - sum(int(bc[b]) for b in shown_b)
        if residual < _K_MIN:
            _add_violation(
                violations,
                "band_complement_suppression",
                f"Hidden bands sum {residual} < {_K_MIN} at {label}",
            )
    if isinstance(bs, Mapping):
        for b in hidden_b:
            if bs.get(b) is not None:
                _add_violation(
                    violations,
                    "suppressed_band_share_leak",
                    f"Hidden band {b} share leaked at {label}",
                )


def _check_cross_unit_band_complements(
    label: str,
    parent_bc: Mapping[str, Any] | None,
    parent_suppressed: bool,
    children: Sequence[Mapping[str, Any]],
    *,
    has_parent_total: bool,
    violations: list[dict[str, str]],
) -> None:
    if not children:
        return
    for b in ("High", "Medium", "Low"):
        p_val = None if (parent_suppressed or not isinstance(parent_bc, Mapping)) else parent_bc.get(b)
        hidden_c = [
            c
            for c in children
            if c.get("suppressed") or not isinstance(c.get("band_counts"), Mapping) or c["band_counts"].get(b) is None
        ]
        shown_c = [
            c
            for c in children
            if not c.get("suppressed") and isinstance(c.get("band_counts"), Mapping) and c["band_counts"].get(b) is not None
        ]
        if p_val is not None:
            if len(hidden_c) == 1:
                _add_violation(
                    violations,
                    "band_hierarchy_complement",
                    f"Single hidden child band {b} under shown parent at {label}",
                )
            elif hidden_c:
                residual = int(p_val) - sum(int(c["band_counts"][b]) for c in shown_c)
                if residual < _K_MIN:
                    _add_violation(
                        violations,
                        "band_hierarchy_complement",
                        f"Hidden child band {b} sum {residual} < {_K_MIN} at {label}",
                    )
        elif has_parent_total and parent_suppressed and not hidden_c:
            # All children show band b while parent hides band b -> parent band b is recoverable
            _add_violation(
                violations,
                "band_hierarchy_complement",
                f"Hidden parent band {b} recoverable by summing children at {label}",
            )


def _check_metric_suppression_tree(
    metric_name: str,
    metric_block: Mapping[str, Any],
    violations: list[dict[str, str]],
    *,
    count_field: str = "count",
) -> None:
    org_row = metric_block.get("org")
    org_sup = True
    org_cnt: int | None = None
    if isinstance(org_row, Mapping):
        org_sup = bool(org_row.get("suppressed")) or org_row.get(count_field) is None
        if not org_sup:
            org_cnt = int(org_row[count_field])
            if 0 < org_cnt < _K_MIN:
                _add_violation(violations, "small_cell", f"{metric_name}.org count {org_cnt} < {_K_MIN}")

    div_rows = list(metric_block.get("division") or ())
    div_map = {str(d.get("key") or ""): d for d in div_rows}
    for dim in ("division", "org_unit", "job_family", "grade", "tenure_band"):
        items = list(metric_block.get(dim) or ())
        for item in items:
            if item.get("suppressed"):
                if item.get(count_field) is not None:
                    _add_violation(violations, "suppressed_leak", f"{metric_name}.{dim}:{item.get('key')} leaked count")
            else:
                cnt = item.get(count_field)
                if cnt is None or int(cnt) < _K_MIN:
                    _add_violation(violations, "small_cell", f"{metric_name}.{dim}:{item.get('key')} count={cnt} < {_K_MIN}")
        if dim != "org_unit" and org_cnt is not None and items:
            hidden = [x for x in items if x.get("suppressed") or x.get(count_field) is None]
            shown = [x for x in items if not x.get("suppressed") and x.get(count_field) is not None]
            if len(hidden) == 1:
                _add_violation(violations, "complement_1d", f"{metric_name}.{dim} has single hidden entry")
            elif hidden and (org_cnt - sum(int(x[count_field]) for x in shown)) < _K_MIN:
                _add_violation(violations, "complement_1d", f"{metric_name}.{dim} hidden sum < {_K_MIN}")

    # Division -> org_unit hierarchy
    teams_by_div: dict[str, list[Mapping[str, Any]]] = {}
    for t in metric_block.get("org_unit") or ():
        teams_by_div.setdefault(str(t.get("division_name") or ""), []).append(t)
    for div, teams in teams_by_div.items():
        d_entry = div_map.get(div)
        d_shown = d_entry is not None and not d_entry.get("suppressed") and d_entry.get(count_field) is not None
        hidden_t = [t for t in teams if t.get("suppressed") or t.get(count_field) is None]
        shown_t = [t for t in teams if not t.get("suppressed") and t.get(count_field) is not None]
        if d_shown:
            d_cnt = int(d_entry[count_field])  # type: ignore[index]
            if len(hidden_t) == 1:
                _add_violation(violations, "hierarchy_complement", f"{metric_name}.org_unit single hidden team in {div}")
            elif hidden_t and (d_cnt - sum(int(t[count_field]) for t in shown_t)) < _K_MIN:
                _add_violation(violations, "hierarchy_complement", f"{metric_name}.org_unit hidden sum < {_K_MIN} in {div}")
        elif d_entry is not None and org_cnt is not None and teams and not hidden_t:
            _add_violation(violations, "hierarchy_complement", f"{metric_name} hidden div {div} recoverable from open teams")


def _verify_suppression_independently(
    data: Mapping[str, Any],
    *,
    is_fallback: bool,
    violations: list[dict[str, str]],
) -> None:
    key_counts = data.get("key_counts") if isinstance(data.get("key_counts"), Mapping) else {}
    active_cnt = key_counts.get("active_employees")
    scored_cnt = key_counts.get("scored")
    if active_cnt is not None and 0 < int(active_cnt) < _K_MIN:
        _add_violation(violations, "small_cell", f"key_counts.active_employees={active_cnt} < {_K_MIN}")
    if not is_fallback and scored_cnt is not None and 0 < int(scored_cnt) < _K_MIN:
        _add_violation(violations, "small_cell", f"key_counts.scored={scored_cnt} < {_K_MIN}")

    ce = key_counts.get("contract_ends")
    if isinstance(ce, Mapping):
        if ce.get("suppressed"):
            if ce.get("count") is not None:
                _add_violation(violations, "suppressed_leak", "Suppressed contract_ends leaked count")
        elif ce.get("count") is not None:
            ce_cnt = int(ce["count"])
            if 0 < ce_cnt < _K_MIN:
                _add_violation(violations, "small_cell", f"contract_ends count={ce_cnt} < {_K_MIN}")
            if active_cnt is not None and ce_cnt > 0 and (int(active_cnt) - ce_cnt) < _K_MIN:
                _add_violation(violations, "small_cell", f"contract_ends n-c={int(active_cnt) - ce_cnt} < {_K_MIN}")

    if is_fallback:
        for bad_k in ("band_counts", "band_shares"):
            if bad_k in key_counts and key_counts[bad_k] is not None:
                _add_violation(violations, "fallback_risk_leak", f"Fallback key_counts must not contain {bad_k}")
    elif active_cnt is not None and int(active_cnt) >= _K_MIN:
        _check_band_counts_entry("key_counts", int(active_cnt), key_counts, is_fallback=False, violations=violations)

    slices_1d = data.get("slices_1d") if isinstance(data.get("slices_1d"), Mapping) else {}
    org_list = slices_1d.get("org") or []
    org_entry = org_list[0] if org_list else None
    org_sup = True if org_entry is None else bool(org_entry.get("suppressed"))
    org_cnt: int | None = None
    if isinstance(org_entry, Mapping):
        if not org_sup and org_entry.get("count") is not None:
            org_cnt = int(org_entry["count"])
            if 0 < org_cnt < _K_MIN:
                _add_violation(violations, "small_cell", f"slices_1d.org count={org_cnt} < {_K_MIN}")
            _check_band_counts_entry("slices_1d.org", org_cnt, org_entry, is_fallback=is_fallback, violations=violations)
        elif org_sup and org_entry.get("count") is not None:
            _add_violation(violations, "suppressed_leak", "Suppressed slices_1d.org leaked count")

    dim_maps: dict[str, dict[str, Mapping[str, Any]]] = {}
    for dim in ("division", "org_unit", "job_family", "grade", "tenure_band"):
        items = list(slices_1d.get(dim) or ())
        dmap: dict[str, Mapping[str, Any]] = {}
        for item in items:
            key = str(item.get("key") or "")
            dmap[key] = item
            if "cost_base_krw" in item:
                _add_violation(violations, "cost_scope_violation", f"cost_base_krw forbidden in slices_1d.{dim}")
            if item.get("suppressed"):
                if item.get("count") is not None:
                    _add_violation(violations, "suppressed_leak", f"Suppressed {dim}:{key} leaked count")
                _check_band_counts_entry(f"{dim}:{key}", 0, item, is_fallback=is_fallback, violations=violations)
            else:
                cnt = item.get("count")
                if cnt is None or int(cnt) < _K_MIN:
                    _add_violation(violations, "small_cell", f"{dim}:{key} count={cnt} < {_K_MIN}")
                else:
                    _check_band_counts_entry(
                        f"{dim}:{key}", int(cnt), item, is_fallback=is_fallback, violations=violations
                    )
        dim_maps[dim] = dmap

        if dim != "org_unit" and org_cnt is not None and items:
            hidden = [x for x in items if x.get("suppressed") or x.get("count") is None]
            shown = [x for x in items if not x.get("suppressed") and x.get("count") is not None]
            if len(hidden) == 1:
                _add_violation(
                    violations,
                    "complement_1d",
                    f"Single hidden item in slices_1d.{dim} is recoverable from org total",
                )
            elif hidden:
                residual = org_cnt - sum(int(x["count"]) for x in shown)
                if residual < _K_MIN:
                    _add_violation(
                        violations,
                        "complement_1d",
                        f"Hidden items sum {residual} < {_K_MIN} in slices_1d.{dim}",
                    )
            if not is_fallback and org_entry is not None:
                _check_cross_unit_band_complements(
                    f"slices_1d.{dim}",
                    org_entry.get("band_counts"),
                    org_sup,
                    items,
                    has_parent_total=(org_cnt is not None),
                    violations=violations,
                )

    # Hierarchy suppression: division <-> org_unit
    teams_by_div: dict[str, list[Mapping[str, Any]]] = {}
    sup_team_keys: set[tuple[str, str]] = set()
    for t in slices_1d.get("org_unit") or ():
        div = str(t.get("division_name") or "")
        tname = str(t.get("org_unit_name") or t.get("key") or "")
        teams_by_div.setdefault(div, []).append(t)
        if t.get("suppressed") or t.get("count") is None:
            sup_team_keys.add((div, tname))

    div_map = dim_maps.get("division", {})
    for div, teams in teams_by_div.items():
        d_entry = div_map.get(div)
        d_sup = True if d_entry is None else (bool(d_entry.get("suppressed")) or d_entry.get("count") is None)
        hidden_t = [t for t in teams if t.get("suppressed") or t.get("count") is None]
        shown_t = [t for t in teams if not t.get("suppressed") and t.get("count") is not None]
        if not d_sup and d_entry is not None:
            d_cnt = int(d_entry["count"])
            if len(hidden_t) == 1:
                _add_violation(
                    violations,
                    "hierarchy_complement",
                    f"Single hidden team in division {div!r} is recoverable from division total",
                )
            elif hidden_t:
                residual = d_cnt - sum(int(t["count"]) for t in shown_t)
                if residual < _K_MIN:
                    _add_violation(
                        violations,
                        "hierarchy_complement",
                        f"Hidden teams sum {residual} < {_K_MIN} in division {div!r}",
                    )
            if not is_fallback:
                _check_cross_unit_band_complements(
                    f"hierarchy:{div}",
                    d_entry.get("band_counts"),
                    False,
                    teams,
                    has_parent_total=True,
                    violations=violations,
                )
        elif d_entry is not None and org_cnt is not None and teams:
            if len(hidden_t) == 0:
                _add_violation(
                    violations,
                    "hierarchy_complement",
                    f"Suppressed division {div!r} is recoverable by summing its open teams",
                )

    if org_cnt is not None:
        hidden_div_names = {
            str(d.get("key") or "")
            for d in (slices_1d.get("division") or ())
            if d.get("suppressed") or d.get("count") is None
        }
        if hidden_div_names:
            open_divs_sum = sum(
                int(d["count"])
                for d in (slices_1d.get("division") or ())
                if not d.get("suppressed") and d.get("count") is not None
            )
            hidden_divs_sum = org_cnt - open_divs_sum
            teams_under_hidden = [
                t for t in (slices_1d.get("org_unit") or ()) if str(t.get("division_name") or "") in hidden_div_names
            ]
            hidden_under = [t for t in teams_under_hidden if t.get("suppressed") or t.get("count") is None]
            shown_under_sum = sum(
                int(t["count"])
                for t in teams_under_hidden
                if not t.get("suppressed") and t.get("count") is not None
            )
            if len(hidden_under) == 1:
                _add_violation(
                    violations,
                    "hierarchy_complement",
                    "Single hidden team under suppressed divisions is recoverable from org total",
                )
            elif hidden_under and (hidden_divs_sum - shown_under_sum) < _K_MIN:
                _add_violation(
                    violations,
                    "hierarchy_complement",
                    f"Hidden teams under suppressed divisions sum {hidden_divs_sum - shown_under_sum} < {_K_MIN}",
                )

    # 2D division slices ONLY (FR-34)
    slices_2d = data.get("slices_2d_division") if isinstance(data.get("slices_2d_division"), Mapping) else {}
    for tbl_name, tbl in slices_2d.items():
        if "org_unit" in str(tbl_name) or "team" in str(tbl_name):
            _add_violation(violations, "2d_team_slice_forbidden", f"2D slice {tbl_name!r} is forbidden inside teams")
        if not isinstance(tbl, Mapping):
            continue
        col_dim = str(tbl.get("col_dim") or "")
        col_map = dim_maps.get(col_dim, {})
        cells = list(tbl.get("cells") or ())
        rows = sorted({str(c.get("row") or "") for c in cells})
        cols = sorted({str(c.get("col") or "") for c in cells})
        by_rc: dict[tuple[str, str], Mapping[str, Any]] = {}
        for cell in cells:
            r, c = str(cell.get("row") or ""), str(cell.get("col") or "")
            by_rc[(r, c)] = cell
            if "cost_base_krw" in cell:
                _add_violation(violations, "cost_scope_violation", f"cost_base_krw forbidden in 2D cell {tbl_name}:{r}/{c}")
            if cell.get("suppressed"):
                if cell.get("count") is not None:
                    _add_violation(violations, "suppressed_leak", f"Suppressed 2D cell {tbl_name}:{r}/{c} leaked count")
                _check_band_counts_entry(f"{tbl_name}:{r}/{c}", 0, cell, is_fallback=is_fallback, violations=violations)
            else:
                cnt = cell.get("count")
                if cnt is None or int(cnt) < _K_MIN:
                    _add_violation(violations, "small_cell", f"2D cell {tbl_name}:{r}/{c} count={cnt} < {_K_MIN}")
                else:
                    _check_band_counts_entry(
                        f"{tbl_name}:{r}/{c}", int(cnt), cell, is_fallback=is_fallback, violations=violations
                    )

        for r in rows:
            rcells = [by_rc[(r, c)] for c in cols if (r, c) in by_rc]
            hidden_r = [cell for cell in rcells if cell.get("suppressed") or cell.get("count") is None]
            shown_r = [cell for cell in rcells if not cell.get("suppressed") and cell.get("count") is not None]
            if len(hidden_r) == 1:
                _add_violation(violations, "complement_2d_row", f"Single hidden cell in 2D {tbl_name} row {r!r}")
            d_entry = div_map.get(r)
            if d_entry is not None:
                d_sup = bool(d_entry.get("suppressed")) or d_entry.get("count") is None
                if not d_sup and hidden_r:
                    res = int(d_entry["count"]) - sum(int(cell["count"]) for cell in shown_r)
                    if res < _K_MIN:
                        _add_violation(violations, "complement_2d_row", f"2D {tbl_name} row {r!r} hidden sum {res} < {_K_MIN}")
                elif d_sup and rcells and not hidden_r:
                    _add_violation(violations, "complement_2d_marginal", f"Hidden division {r!r} recoverable from 2D row {tbl_name}")
                if not is_fallback:
                    _check_cross_unit_band_complements(
                        f"{tbl_name}:row={r}",
                        d_entry.get("band_counts"),
                        d_sup,
                        rcells,
                        has_parent_total=True,
                        violations=violations,
                    )

        for c in cols:
            ccells = [by_rc[(r, c)] for r in rows if (r, c) in by_rc]
            hidden_c = [cell for cell in ccells if cell.get("suppressed") or cell.get("count") is None]
            shown_c = [cell for cell in ccells if not cell.get("suppressed") and cell.get("count") is not None]
            if len(hidden_c) == 1:
                _add_violation(violations, "complement_2d_col", f"Single hidden cell in 2D {tbl_name} col {c!r}")
            c_entry = col_map.get(c)
            if c_entry is not None:
                c_sup = bool(c_entry.get("suppressed")) or c_entry.get("count") is None
                if not c_sup and hidden_c:
                    res = int(c_entry["count"]) - sum(int(cell["count"]) for cell in shown_c)
                    if res < _K_MIN:
                        _add_violation(violations, "complement_2d_col", f"2D {tbl_name} col {c!r} hidden sum {res} < {_K_MIN}")
                elif c_sup and ccells and not hidden_c:
                    _add_violation(violations, "complement_2d_marginal", f"Hidden col {c!r} recoverable from 2D col {tbl_name}")
                if not is_fallback:
                    _check_cross_unit_band_complements(
                        f"{tbl_name}:col={c}",
                        c_entry.get("band_counts"),
                        c_sup,
                        ccells,
                        has_parent_total=True,
                        violations=violations,
                    )

    if is_fallback:
        for forbidden_fb_key in ("funnel_plot", "replacement_cost", "driver_themes"):
            if data.get(forbidden_fb_key) is not None:
                _add_violation(
                    violations,
                    "fallback_forbidden_block",
                    f"Fallback JSON must not contain {forbidden_fb_key!r}",
                )
        fbm = data.get("fallback_metrics")
        if isinstance(fbm, Mapping):
            for mkey in ("overtime_change_pct", "leave_use_ratio", "pay_band_position"):
                if isinstance(fbm.get(mkey), Mapping):
                    _check_metric_suppression_tree(mkey, fbm[mkey], violations, count_field="count")
            sv = fbm.get("survey_means")
            if isinstance(sv, Mapping) and sv.get("available"):
                _check_metric_suppression_tree("survey_means", sv, violations, count_field="n_respondents")
            pbd = fbm.get("pay_band_position_distribution")
            if isinstance(pbd, list) and pbd:
                pb_hidden = [x for x in pbd if x.get("suppressed") or x.get("count") is None]
                pb_shown = [x for x in pbd if not x.get("suppressed") and x.get("count") is not None]
                for x in pb_shown:
                    if int(x["count"]) < _K_MIN:
                        _add_violation(violations, "small_cell", f"pay_band_dist {x.get('bucket')} count < {_K_MIN}")
                if len(pb_hidden) == 1:
                    _add_violation(violations, "complement_1d", "pay_band_position_distribution single hidden bucket")
        return

    # Full mode checks: funnel_plot, driver_themes, replacement_cost
    fp = data.get("funnel_plot")
    if isinstance(fp, Mapping):
        for team in fp.get("teams") or ():
            div = str(team.get("division_name") or "")
            tname = str(team.get("org_unit_name") or "")
            tn = team.get("n")
            if tn is None or int(tn) < _K_MIN:
                _add_violation(violations, "funnel_small_team", f"Funnel plot includes team {div}/{tname} with n={tn} < {_K_MIN}")
            if (div, tname) in sup_team_keys:
                _add_violation(violations, "funnel_suppressed_team", f"Suppressed team {div}/{tname} leaked into funnel_plot")

    themes = data.get("driver_themes")
    if isinstance(themes, list):
        for th in themes:
            if th.get("suppressed"):
                if th.get("count") is not None or th.get("share") is not None:
                    _add_violation(violations, "suppressed_leak", f"Suppressed driver_theme {th.get('signal_id')} leaked count/share")
            else:
                cnt = th.get("count")
                if cnt is None or int(cnt) < _K_MIN:
                    _add_violation(violations, "small_cell", f"driver_theme {th.get('signal_id')} count={cnt} < {_K_MIN}")
                elif active_cnt is not None and (int(active_cnt) - int(cnt)) < _K_MIN:
                    _add_violation(
                        violations,
                        "near_total_leak",
                        f"driver_theme {th.get('signal_id')} n-c={int(active_cnt) - int(cnt)} < {_K_MIN}",
                    )

    rc = data.get("replacement_cost")
    if isinstance(rc, Mapping) and rc.get("available"):
        org_rc = rc.get("org")
        if not isinstance(org_rc, Mapping) or org_rc.get("salaried_count") is None or int(org_rc["salaried_count"]) < _K_MIN:
            _add_violation(violations, "replacement_cost_small_org", "Replacement cost org salaried_count < 5")
        else:
            org_sal = int(org_rc["salaried_count"])
            org_sc = int(org_rc.get("scored_count") or rc.get("scored_count") or 0)
            rc_divs = list(rc.get("divisions") or ())
            sup_rc = [d for d in rc_divs if d.get("suppressed") or d.get("cost_base_krw") is None]
            shown_rc = [d for d in rc_divs if not d.get("suppressed") and d.get("cost_base_krw") is not None]
            for d in sup_rc:
                if d.get("cost_base_krw") is not None or d.get("salaried_count") is not None or d.get("scored_count") is not None:
                    _add_violation(violations, "suppressed_leak", f"Suppressed replacement_cost division {d.get('division_name')} leaked values")
            for d in shown_rc:
                dname = str(d.get("division_name") or "")
                dsal = d.get("salaried_count")
                dsc = d.get("scored_count")
                if dsal is None or int(dsal) < _K_MIN or dsc is None or int(dsc) < _K_MIN:
                    _add_violation(violations, "replacement_cost_small_div", f"Replacement cost division {dname} < {_K_MIN}")
                div_entry = div_map.get(dname)
                if div_entry is not None and (div_entry.get("suppressed") or div_entry.get("count") is None):
                    _add_violation(
                        violations,
                        "replacement_cost_suppressed_div",
                        f"1D-suppressed division {dname} appeared in replacement_cost",
                    )
            if len(sup_rc) == 1:
                _add_violation(
                    violations,
                    "replacement_cost_complement",
                    "Single hidden division in replacement_cost is recoverable from org total",
                )
            elif sup_rc:
                res_sal = org_sal - sum(int(d["salaried_count"]) for d in shown_rc)
                res_sc = org_sc - sum(int(d["scored_count"]) for d in shown_rc)
                if res_sal < _K_MIN or (org_sc > 0 and res_sc < _K_MIN):
                    _add_violation(
                        violations,
                        "replacement_cost_complement",
                        f"Hidden divisions in replacement_cost sum below {_K_MIN} (salaried={res_sal}, scored={res_sc})",
                    )


def audit_org_html(
    html_text: str,
    *,
    as_of: datetime.date | str | None = None,
    forbidden_identifiers: Sequence[str] = (),
    fallback_mode: bool | None = None,
    enforce_suppression: bool | None = None,
) -> HtmlAuditResult:
    """Independently audit a generated organization HTML dashboard (FR-42, FR-38)."""
    violations: list[dict[str, str]] = []
    if not isinstance(html_text, str) or not html_text.strip():
        _add_violation(violations, "empty_html", "HTML document is empty.")
        return HtmlAuditResult(passed=False, violations=tuple(violations))

    inspector = _HtmlInspector()
    inspector.feed(html_text)
    inspector.close()

    _check_csp_and_resources(inspector, violations)

    # Parse embedded JSON block
    json_blocks = [
        b
        for b in inspector.script_blocks
        if b.get("id") == "hr-insight-data" and b.get("type") == "application/json"
    ]
    embedded_json: dict[str, Any] | None = None
    json_strings: list[str] = []
    if len(json_blocks) != 1:
        _add_violation(
            violations,
            "missing_embedded_json",
            f"Expected exactly 1 #hr-insight-data JSON block, found {len(json_blocks)}.",
        )
    else:
        raw_json = json_blocks[0].get("text") or ""
        try:
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                _add_violation(violations, "invalid_embedded_json", "#hr-insight-data must decode to a JSON object.")
            else:
                embedded_json = parsed
        except json.JSONDecodeError as exc:
            _add_violation(violations, "invalid_embedded_json", f"Invalid embedded JSON: {exc}")

    cutoff_date = _parse_as_of_arg(as_of)
    if cutoff_date is None and embedded_json is not None:
        raw_asof = embedded_json.get("as_of_date")
        if isinstance(raw_asof, str) and raw_asof.strip():
            try:
                cutoff_date = datetime.date.fromisoformat(raw_asof.strip())
            except ValueError:
                pass

    if embedded_json is not None:
        _collect_json_strings_and_check_structure(
            embedded_json,
            cutoff_date=cutoff_date,
            violations=violations,
            strings_out=json_strings,
        )

    # Check forbidden identifiers against visible text, attrs, scripts, and parsed JSON
    clean_idents = [str(x).strip() for x in forbidden_identifiers if x is not None and str(x).strip()]
    if clean_idents:
        non_style_texts = (
            inspector.visible_text_parts
            + inspector.attr_text_parts
            + [b.get("text") or "" for b in inspector.script_blocks if b.get("type") != "application/json"]
            + json_strings
        )
        combined_casefold = "\n".join(non_style_texts).casefold()
        for ident in clean_idents:
            if ident.casefold() in combined_casefold:
                _add_violation(
                    violations,
                    "identifier_leak",
                    f"Workbook identifier {ident!r} leaked into HTML output.",
                )

    # Check hard_drop PII across visible text, attributes, non-JSON scripts, and parsed JSON strings
    pii_scan_chunks = (
        inspector.visible_text_parts
        + inspector.attr_text_parts
        + [b.get("text") or "" for b in inspector.script_blocks if b.get("type") != "application/json"]
        + json_strings
    )
    for kind, matched in scan_text_for_hard_drop("\n".join(pii_scan_chunks)):
        _add_violation(
            violations,
            "hard_drop_pii_leak",
            f"Detected hard_drop PII pattern ({kind}: {matched!r}) in HTML.",
        )

    if embedded_json is not None:
        declared_mode = embedded_json.get("mode")
        if fallback_mode is True and declared_mode != "fallback":
            _add_violation(
                violations,
                "fallback_mode_mismatch",
                f"Expected fallback mode HTML, found mode={declared_mode!r}.",
            )
        elif fallback_mode is False and declared_mode == "fallback":
            _add_violation(
                violations,
                "fallback_mode_mismatch",
                "Expected full/dev mode HTML, found fallback mode.",
            )

        is_fallback = (fallback_mode is True) or (fallback_mode is None and declared_mode == "fallback")
        if enforce_suppression is None:
            # Default True when flag absent so legacy strict payloads remain audited strictly.
            should_check_sup = bool(embedded_json.get("suppression_enabled", True))
        else:
            should_check_sup = bool(enforce_suppression)
        if should_check_sup:
            _verify_suppression_independently(embedded_json, is_fallback=is_fallback, violations=violations)
        elif is_fallback:
            for forbidden_fb_key in ("funnel_plot", "replacement_cost", "driver_themes"):
                if embedded_json.get(forbidden_fb_key) is not None:
                    _add_violation(
                        violations,
                        "fallback_forbidden_block",
                        f"Fallback JSON must not contain {forbidden_fb_key!r}",
                    )
            kc = embedded_json.get("key_counts") or {}
            if "band_counts" in kc or "band_shares" in kc:
                _add_violation(violations, "fallback_risk_leak", "Fallback key_counts must not contain band counts/shares.")
            for items in (embedded_json.get("slices_1d") or {}).values():
                for entry in items or ():
                    if "band_counts" in entry or "expected_exits" in entry or "expected_exit_rate" in entry:
                        _add_violation(violations, "fallback_risk_leak", "Fallback 1D slice leaked risk metrics.")
            for tbl in (embedded_json.get("slices_2d_division") or {}).values():
                for cell in tbl.get("cells") or ():
                    if "band_counts" in cell or "expected_exits" in cell or "expected_exit_rate" in cell:
                        _add_violation(violations, "fallback_risk_leak", "Fallback 2D cell leaked risk metrics.")

        if is_fallback:
            visible_joined = "\n".join(inspector.visible_text_parts)
            if "모델 미사용" not in visible_joined:
                _add_violation(violations, "fallback_header_missing", "Fallback HTML must state '모델 미사용'.")
            if "funnel-plot" in inspector.tag_ids or "replacement-cost" in inspector.tag_ids:
                _add_violation(violations, "fallback_forbidden_dom", "Fallback HTML must not contain funnel-plot or replacement-cost sections.")
            for forbidden_txt in ("Spiegelhalter", "대체비용 시나리오"):
                if forbidden_txt in visible_joined:
                    _add_violation(violations, "fallback_forbidden_text", f"Fallback HTML must not display {forbidden_txt!r}.")

    return HtmlAuditResult(passed=(len(violations) == 0), violations=tuple(violations))


def audit_hr_html(
    html_text: str,
    *,
    raw_names: Sequence[str] = (),
    as_of: datetime.date | str | None = None,
) -> HtmlAuditResult:
    """Independently audit HR-local HTML for CSP, zero external URLs, hard-drop PII, and D34 name masking."""
    violations: list[dict[str, str]] = []
    if not isinstance(html_text, str) or not html_text.strip():
        _add_violation(violations, "empty_html", "HR HTML document is empty.")
        return HtmlAuditResult(passed=False, violations=tuple(violations))

    inspector = _HtmlInspector()
    inspector.feed(html_text)
    inspector.close()

    _check_csp_and_resources(inspector, violations)

    json_strings: list[str] = []
    for block in inspector.script_blocks:
        if block.get("id") == "hr-insight-data" and block.get("type") == "application/json":
            raw_json = block.get("text") or ""
            try:
                parsed = json.loads(raw_json)
            except json.JSONDecodeError as exc:
                _add_violation(violations, "invalid_embedded_json", f"Invalid HR embedded JSON: {exc}")
                parsed = None
            if parsed is not None:
                stack: list[Any] = [parsed]
                while stack:
                    cur = stack.pop()
                    if isinstance(cur, Mapping):
                        stack.extend(cur.values())
                    elif isinstance(cur, list):
                        stack.extend(cur)
                    elif isinstance(cur, str):
                        json_strings.append(cur)

    all_text_chunks = (
        inspector.visible_text_parts
        + inspector.attr_text_parts
        + [b.get("text") or "" for b in inspector.script_blocks if b.get("type") != "application/json"]
        + json_strings
    )
    combined = "\n".join(all_text_chunks)

    for kind, matched in scan_text_for_hard_drop(combined):
        _add_violation(
            violations,
            "hard_drop_pii_leak",
            f"Detected hard_drop PII pattern ({kind}: {matched!r}) in HR HTML.",
        )

    combined_cf = combined.casefold()
    seen_names: set[str] = set()
    for raw in raw_names:
        cleaned = str(raw or "").strip()
        # Only check unmasked multi-character names (single chars collide with ordinary Korean text)
        if len(cleaned) < 2 or "*" in cleaned:
            continue
        cf = cleaned.casefold()
        if cf in seen_names:
            continue
        seen_names.add(cf)
        if cf in combined_cf:
            _add_violation(
                violations,
                "unmasked_name_leak",
                f"Unmasked employee name leaked into HR HTML output (length={len(cleaned)}).",
            )

    _ = _parse_as_of_arg(as_of)
    return HtmlAuditResult(passed=(len(violations) == 0), violations=tuple(violations))
