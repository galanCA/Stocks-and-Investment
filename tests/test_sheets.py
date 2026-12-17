"""The in-repo research-sheet wrapper (ticket #36, ADR-0009).

The wrapper is config-driven — spreadsheet id, tab name and the
service-account JSON path live in the gitignored key=value config file
— and append-only: a screening run appends ONE dated run block (run
header with its date, column headers, one row per Candidate) and
existing rows are never modified. The Google API transport is
injectable (the ADR-0002 boundary shape), so the suite runs offline
(ADR-0006) against a recording fake: no live write is possible yet
(the maintainer's service account is still being set up).
"""

import datetime
from unittest.mock import Mock

import pytest

from stocks_investment.sheets import (
	GoogleSheetsTransport,
	SheetsClient,
	SheetsTransport,
	build_run_block,
	sheet_config,
	write_run_block,
)


def test_google_run_append_is_atomic_and_handles_a_concurrent_retry():
	from googleapiclient.errors import HttpError
	from httplib2 import Response

	transport = object.__new__(GoogleSheetsTransport)
	transport.service = Mock()
	api = transport.service.spreadsheets.return_value
	sheet = {"sheets": [{"properties": {"sheetId": 7, "title": "Research"}}]}
	reserved = dict(sheet, namedRanges=[{"namedRangeId": "scanner_run_abc"}])
	api.get.return_value.execute.side_effect = [sheet, reserved]
	api.batchUpdate.return_value.execute.side_effect = HttpError(
		Response({"status": "400"}), b'{"error": {"message": "ID already exists"}}'
	)

	transport.append_run("spreadsheet", "Research", [["ABC", 10.0]], "abc")

	requests = api.batchUpdate.call_args.kwargs["body"]["requests"]
	assert requests[0]["addNamedRange"]["namedRange"]["namedRangeId"] == "scanner_run_abc"
	assert requests[1] == {"appendCells": {
		"sheetId": 7, "fields": "userEnteredValue", "rows": [
			{"values": [
				{"userEnteredValue": {"stringValue": "ABC"}},
				{"userEnteredValue": {"numberValue": 10.0}},
			]},
		],
	}}
	assert api.batchUpdate.call_count == 1


RUN_DATE = "2026-12-16"

# The ADR-0009 column schema, pinned here as expected output.
SHEET_COLUMNS = [
	"Ticker", "Close", "Book value per share", "Percent to book value",
	"Trailing PE", "Current ratio", "Revenue", "EPS growth percent",
]

# Two Candidates in run order (see the screener's run output).
CANDIDATES = [
	{
		"ticker": "AAA",
		"close": 60.0,
		"book_value_per_share": 100.0,
		"percent_to_book": 0.6,
		"trailing_pe": 20.0,
		"current_ratio": 2.5,
		"revenue": 50000000000.0,
		"eps_growth_percent": 45.0,
	},
	{
		"ticker": "BBB",
		"close": 12.5,
		"book_value_per_share": 25.0,
		"percent_to_book": 0.5,
		"trailing_pe": None,  # missing criterion value
		"current_ratio": 1.8,
		"revenue": 6000000000.0,
		"eps_growth_percent": 30.0,
	},
]

FULL_CONFIG = (
	"from_email=x@y.com\n"
	"pwd_email=not-a-secret-anymore\n"
	"sheet=SPREADSHEET-ID-123\n"
	"sheet_tab=Research\n"
	"google_service_account=/home/me/keys/service-account.json\n"
)


def write_config(tmp_path, text):
	path = tmp_path / "config.init"
	path.write_text(text)
	return str(path)


class FakeSheetsTransport(SheetsTransport):
	"""Fixture boundary (ADR-0006): records call kinds and arguments.

	Mimics Google Sheets value semantics: get returns the current rows,
	append lands AFTER the existing rows and never rewrites them.
	"""

	def __init__(self, values=None):
		self.values = values if values is not None else []
		self.calls = []

	def get(self, spreadsheet_id, tab):
		self.calls.append(("get", spreadsheet_id, tab))
		return [list(row) for row in self.values]

	def append(self, spreadsheet_id, tab, rows):
		self.calls.append(("append", spreadsheet_id, tab, rows))
		start = len(self.values) + 1  # append lands after the last used row
		self.values = self.values + [list(row) for row in rows]
		# like the real API, the range covers the rows that landed; the
		# fake simplifies it to the row extent of column A
		return {
			"updates": {
				"updatedRange": "'" + tab + "'!A" + str(start)
					+ ":A" + str(len(self.values)),
				"updatedRows": len(rows),
			}
		}


class TestSheetConfig:
	def test_reads_the_config_keys(self, tmp_path):
		path = write_config(tmp_path, FULL_CONFIG)
		spreadsheet_id, tab, credentials_path = sheet_config(path)
		assert spreadsheet_id == "SPREADSHEET-ID-123"
		assert tab == "Research"
		assert credentials_path == "/home/me/keys/service-account.json"

	def test_surrounding_whitespace_is_trimmed(self, tmp_path, monkeypatch):
		# the service-account key is unrelated to what is pinned here
		monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/env/keys/sa.json")
		path = write_config(tmp_path, "sheet = SPREADSHEET-ID-123 \nsheet_tab= Research \n")
		spreadsheet_id, tab, _credentials_path = sheet_config(path)
		assert spreadsheet_id == "SPREADSHEET-ID-123"
		assert tab == "Research"

	def test_blank_lines_and_comments_are_skipped(self, tmp_path, monkeypatch):
		monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/env/keys/sa.json")
		path = write_config(tmp_path, "\n# the research sheet\nsheet=S1\n\nsheet_tab=T1\n")
		spreadsheet_id, tab, credentials_path = sheet_config(path)
		assert (spreadsheet_id, tab, credentials_path) == ("S1", "T1", "/env/keys/sa.json")

	def test_the_service_account_falls_back_to_the_environment_variable(
			self, tmp_path, monkeypatch):
		monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/env/keys/sa.json")
		path = write_config(tmp_path, "sheet=SPREADSHEET-ID-123\nsheet_tab=Research\n")
		_spreadsheet_id, _tab, credentials_path = sheet_config(path)
		assert credentials_path == "/env/keys/sa.json"

	def test_a_missing_config_file_raises_a_clear_error(self, tmp_path):
		missing = str(tmp_path / "no-such-config.init")
		with pytest.raises(ValueError) as info:
			sheet_config(missing)
		assert missing in str(info.value)
		assert "sheet" in str(info.value)

	def test_missing_keys_raise_a_clear_error(self, tmp_path, monkeypatch):
		monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
		path = write_config(tmp_path, "sheet=SPREADSHEET-ID-123\n")
		with pytest.raises(ValueError) as info:
			sheet_config(path)
		message = str(info.value)
		assert "sheet_tab" in message

	def test_an_empty_value_counts_as_missing(self, tmp_path, monkeypatch):
		monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
		path = write_config(tmp_path, "sheet=\nsheet_tab=Research\n")
		with pytest.raises(ValueError) as info:
			sheet_config(path)
		assert "sheet" in str(info.value)

	def test_a_malformed_line_raises_a_clear_error(self, tmp_path):
		path = write_config(tmp_path, "sheet=OK-this-line-is-fine\nno-equals-sign-here\n")
		with pytest.raises(ValueError) as info:
			sheet_config(path)
		assert "no-equals-sign-here" in str(info.value)

	def test_no_config_credentials_and_no_environment_variable_raises(
			self, tmp_path, monkeypatch):
		monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
		path = write_config(tmp_path, "sheet=S\nsheet_tab=T\n")
		with pytest.raises(ValueError) as info:
			sheet_config(path)
		message = str(info.value)
		assert "google_service_account" in message
		assert "GOOGLE_APPLICATION_CREDENTIALS" in message


class TestBuildRunBlock:
	def test_a_two_candidate_block_matches_exactly(self):
		block = build_run_block(RUN_DATE, CANDIDATES)
		assert block == [
			["Run 2026-12-16"],
			SHEET_COLUMNS,
			["AAA", 60.0, 100.0, 0.6, 20.0, 2.5, 50000000000.0, 45.0],
			["BBB", 12.5, 25.0, 0.5, "", 1.8, 6000000000.0, 30.0],
		]

	def test_the_run_header_carries_the_run_date(self):
		block = build_run_block(datetime.date(2026, 3, 1), [])
		assert block[0] == ["Run 2026-03-01"]

	def test_a_run_with_no_candidates_still_gets_header_and_columns(self):
		block = build_run_block(RUN_DATE, [])
		assert block == [["Run 2026-12-16"], SHEET_COLUMNS]

	def test_candidate_order_is_preserved(self):
		block = build_run_block(RUN_DATE, CANDIDATES)
		reversed_block = build_run_block(RUN_DATE, list(reversed(CANDIDATES)))
		assert [row[0] for row in block[2:]] == ["AAA", "BBB"]
		assert [row[0] for row in reversed_block[2:]] == ["BBB", "AAA"]

	def test_missing_values_render_as_empty_strings_never_none(self):
		candidate = {"ticker": "CCC", "close": 7.25}
		block = build_run_block(RUN_DATE, [candidate])
		assert block[2] == ["CCC", 7.25, "", "", "", "", "", ""]
		assert all(value is not None for row in block for value in row)


class TestSheetsClient:
	def test_get_values_returns_the_tab_rows_through_the_transport(self):
		existing = [["Run 2026-12-09"], ["Ticker", "Close"], ["ZZZ", 99.0]]
		transport = FakeSheetsTransport(values=existing)
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		assert client.get_values() == existing
		assert transport.calls == [("get", "SPREADSHEET-ID-123", "Research")]

	def test_append_rows_lands_after_the_last_used_row_of_the_tab(self):
		existing = [["Run 2026-12-09"], ["Ticker", "Close"], ["ZZZ", 99.0]]
		transport = FakeSheetsTransport(values=existing)
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		rows = [["Run 2026-12-16"], ["AAA", 60.0]]
		response = client.append_rows(rows)
		# appended after the existing rows, not merged into them
		assert transport.values == existing + rows
		assert transport.calls[-1] == ("append", "SPREADSHEET-ID-123", "Research", rows)
		assert response["updates"]["updatedRows"] == 2
		assert response["updates"]["updatedRange"] == "'Research'!A4:A5"

	def test_appending_a_run_block_never_modifies_existing_rows(self):
		existing = [["Run 2026-12-09"], ["AAA", 60.0]]
		transport = FakeSheetsTransport(values=existing)
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		client.append_rows(build_run_block(RUN_DATE, CANDIDATES))
		assert transport.values[:2] == existing
		assert transport.values == existing + build_run_block(RUN_DATE, CANDIDATES)

	def test_the_client_only_ever_gets_or_appends(self):
		# get + append are the whole vocabulary: nothing that could
		# modify existing rows (no update, no clear, no delete) exists
		transport = FakeSheetsTransport()
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		client.get_values()
		client.append_rows([["Run 2026-12-16"], ["AAA", 60.0]])
		assert [call[0] for call in transport.calls] == ["get", "append"]

	def test_no_transport_and_no_credentials_raises_a_clear_error(self):
		with pytest.raises(ValueError) as info:
			SheetsClient("SPREADSHEET-ID-123", "Research")
		message = str(info.value)
		assert "google_service_account" in message
		assert "GOOGLE_APPLICATION_CREDENTIALS" in message


class TestSheetsClientFromConfig:
	def test_the_factory_reads_the_config_file(self, tmp_path):
		path = write_config(tmp_path, FULL_CONFIG)
		transport = FakeSheetsTransport()
		client = SheetsClient.from_config(path, transport=transport)
		assert client.spreadsheet_id == "SPREADSHEET-ID-123"
		assert client.tab == "Research"
		assert client.transport is transport

	def test_the_factory_keeps_the_configured_credentials_path(self, tmp_path):
		path = write_config(tmp_path, FULL_CONFIG)
		client = SheetsClient.from_config(path, transport=FakeSheetsTransport())
		# the default transport, when built, loads this JSON path
		assert client.credentials_path == "/home/me/keys/service-account.json"


class TestGoogleSheetsTransport:
	def test_a_missing_credentials_file_raises_a_clear_error(self):
		with pytest.raises(ValueError) as info:
			GoogleSheetsTransport("/definitely/not/here.json")
		message = str(info.value)
		assert "/definitely/not/here.json" in message
		assert "service-account" in message

	def test_no_credentials_path_at_all_raises_a_clear_error(self):
		with pytest.raises(ValueError) as info:
			GoogleSheetsTransport(None)
		message = str(info.value)
		assert "google_service_account" in message
		assert "GOOGLE_APPLICATION_CREDENTIALS" in message

	def test_tab_names_become_quoted_a1_ranges(self):
		assert GoogleSheetsTransport.a1_range("Research tab") == "'Research tab'"
		assert GoogleSheetsTransport.a1_range("Research") == "'Research'"


class TestWriteRunBlock:
	def test_one_run_block_per_run(self):
		transport = FakeSheetsTransport(values=[["Run 2026-12-09"], ["Z", 1.0]])
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		write_run_block(client, CANDIDATES, run_date=RUN_DATE)
		appends = [call for call in transport.calls if call[0] == "append"]
		assert len(appends) == 1  # ADR-0009: ONE dated block per run
		block = appends[0][3]
		assert block[0] == ["Run 2026-12-16"]
		assert block[1] == SHEET_COLUMNS
		assert block[-1] == ["BBB", 12.5, 25.0, 0.5, "", 1.8, 6000000000.0, 30.0]

	def test_many_candidates_go_out_in_a_single_append(self):
		transport = FakeSheetsTransport()
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		write_run_block(client, [{"ticker": str(i)} for i in range(5)])
		assert len(transport.calls) == 1
		assert len(transport.calls[0][3]) == 7  # header + columns + 5 rows

	def test_the_run_date_defaults_to_today(self):
		transport = FakeSheetsTransport()
		client = SheetsClient("SPREADSHEET-ID-123", "Research", transport=transport)
		write_run_block(client, [{"ticker": "AAA"}])
		block = transport.calls[0][3]
		assert block[0] == ["Run " + datetime.date.today().isoformat()]


class TestRunBlockFlow:
	def test_config_to_appended_block_offline(self, tmp_path):
		existing = [["Run 2026-12-09"], ["Ticker", "Close"], ["ZZZ", 99.0]]
		transport = FakeSheetsTransport(values=existing)
		client = SheetsClient.from_config(
			write_config(tmp_path, FULL_CONFIG), transport=transport)
		write_run_block(client, CANDIDATES, run_date=RUN_DATE)
		expected = existing + build_run_block(RUN_DATE, CANDIDATES)
		# append-only history: the earlier run's rows first, then this run block
		assert transport.values == expected
		assert client.get_values() == expected
		# the block went to the configured spreadsheet tab and nowhere
		# else: one append — the whole run block — plus the read-back get
		assert transport.calls == [
			("append", "SPREADSHEET-ID-123", "Research",
			 build_run_block(RUN_DATE, CANDIDATES)),
			("get", "SPREADSHEET-ID-123", "Research"),
		]
