"""The research-sheet boundary (ADR-0009).

This module is the ONLY place in the package that talks to the Google
Sheets API. Everything else — the screener, the entry scripts — consumes
it through :class:`SheetsClient` and never fetches itself; the transport
is injectable (the ADR-0002 boundary shape), so tests and dry runs work
offline (ADR-0006) against a recording fake.

Shape (ADR-0009): the Research sheet is append-only run blocks. Each
Run appends ONE dated block to the single config-named tab — a run
header with its date, the column headers, then one row per Candidate —
and existing rows are never modified. The sheet identity (spreadsheet
id, tab name) and the service-account JSON path live in the gitignored
key=value config file (see :func:`sheet_config`); nothing personal or
credential-like lives in code.
"""

import datetime
import os


# The config keys, in the same key=value file the email module reads
# (see email_msg.email_information for the format).
SHEET_KEY = "sheet"
SHEET_TAB_KEY = "sheet_tab"
SERVICE_ACCOUNT_KEY = "google_service_account"
ENV_CREDENTIALS = "GOOGLE_APPLICATION_CREDENTIALS"

# The run-block schema (ADR-0009): the criterion values carried per
# Candidate, in column order. Candidate dicts use CANDIDATE_KEYS,
# columns use CANDIDATE_COLUMNS — the lists stay aligned.
CANDIDATE_COLUMNS = (
	"Ticker", "Close", "Book value per share", "Percent to book value",
	"Trailing PE", "Current ratio", "Revenue", "EPS growth percent",
)
CANDIDATE_KEYS = (
	"ticker", "close", "book_value_per_share", "percent_to_book",
	"trailing_pe", "current_ratio", "revenue", "eps_growth_percent",
)
RUN_HEADER_FORMAT = "Run {date}"

# Read/write scope — write access is what appending run blocks needs.
SPREADSHEET_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _read_config(config_path):
	"""Read the config file into key value pairs, one per line.

	Mirrors email_msg.email_information's simple key=value style; the
	reader trims whitespace, skips blank and #-comment lines, and
	splits on the first ``=`` so values keep any later ones.
	"""
	try:
		with open(config_path) as handle:
			lines = handle.readlines()
	except OSError:
		raise ValueError(
			"config file '%s' could not be read; expected the keys '%s=', "
			"'%s=' and '%s='" % (config_path, SHEET_KEY, SHEET_TAB_KEY,
				SERVICE_ACCOUNT_KEY)
		)
	pairs = {}
	for full_line in lines:
		line = full_line.strip()
		if not line or line.startswith("#"):
			continue
		if "=" not in line:
			raise ValueError(
				"config file '%s' has a malformed line '%s': expected "
				"key=value" % (config_path, line)
			)
		key, value = line.split("=", 1)
		pairs[key.strip()] = value.strip()
	return pairs


def sheet_config(config_path):
	"""Read the research-sheet identity from the config file.

	Returns (spreadsheet id, tab name, service-account JSON path) from
	the keys ``sheet=``, ``sheet_tab=`` and ``google_service_account=``.
	The service-account path falls back to the
	GOOGLE_APPLICATION_CREDENTIALS environment variable when the key is
	absent. A missing file, an unknown-line, or an empty/missing key
	raises a ValueError naming what is missing.
	"""
	pairs = _read_config(config_path)
	missing = [
		key for key in (SHEET_KEY, SHEET_TAB_KEY) if not pairs.get(key)
	]
	if missing:
		raise ValueError(
			"config file '%s' is missing %s: the research sheet needs "
			"'%s=' (the spreadsheet id) and '%s=' (the tab name)"
			% (config_path, " and ".join("'%s='" % key for key in missing),
				SHEET_KEY, SHEET_TAB_KEY)
		)
	credentials_path = pairs.get(SERVICE_ACCOUNT_KEY) or os.environ.get(
		ENV_CREDENTIALS
	)
	if not credentials_path:
		raise ValueError(
			"no Google service-account credentials: set '%s=' in the "
			"config file (pointing to the service-account JSON, kept "
			"outside the repo) or the %s environment variable"
			% (SERVICE_ACCOUNT_KEY, ENV_CREDENTIALS)
		)
	return pairs[SHEET_KEY], pairs[SHEET_TAB_KEY], credentials_path


class SheetsTransport:
	"""The Google-Sheets transport boundary.

	Implementations translate (spreadsheet id, tab, rows) into the
	API's calls and return plain values. Two operations only — read
	and append — so nothing in this boundary can modify existing rows
	(ADR-0009). The default implementation drives the real service;
	tests inject recording fakes (ADR-0006).
	"""

	def get(self, spreadsheet_id, tab):
		"""Return every row of the tab as a list of lists."""
		raise NotImplementedError

	def append(self, spreadsheet_id, tab, rows):
		"""Append rows after the last used row of the tab.

		Returns the API's response (its 'updates' block carries the
		range the rows landed in).
		"""
		raise NotImplementedError

	def append_run(self, spreadsheet_id, tab, rows, run_id):
		"""Append a Run once. In-memory transports can check the header."""
		if not any(row[:2] == rows[0] for row in self.get(spreadsheet_id, tab)):
			return self.append(spreadsheet_id, tab, rows)


class GoogleSheetsTransport(SheetsTransport):
	"""The default transport: the real Sheets API over a service account.

	Credentials come from google.oauth2.service_account, loaded from the
	service-account JSON path (kept outside the repo — see
	:func:`sheet_config`). The google libraries are imported lazily
	inside the constructor so the module imports cleanly on the slim
	dependency tier, which does not carry them (ADR-0005, and ADR-0007's
	import-guard rule). Building a real service needs network access;
	tests never take this path, they inject a transport.
	"""

	def __init__(self, credentials_path=None):
		if not credentials_path:
			raise ValueError(
				"no Google service-account credentials: set '%s=' in the "
				"config file or the %s environment variable"
				% (SERVICE_ACCOUNT_KEY, ENV_CREDENTIALS)
			)
		if not os.path.isfile(credentials_path):
			raise ValueError(
				"Google service-account credentials file not found: '%s' "
				"(check the '%s=' config key)" % (credentials_path,
					SERVICE_ACCOUNT_KEY)
			)
		from google.oauth2 import service_account
		from googleapiclient.discovery import build
		credentials = service_account.Credentials.from_service_account_file(
			credentials_path, scopes=SPREADSHEET_SCOPES
		)
		self.service = build(
			"sheets", "v4", credentials=credentials, cache_discovery=False
		)

	@staticmethod
	def a1_range(tab):
		"""The whole tab as an A1 range, quoted for spaces and quotes."""
		return "'" + str(tab).replace("'", "''") + "'"

	def get(self, spreadsheet_id, tab):
		response = self.service.spreadsheets().values().get(
			spreadsheetId=spreadsheet_id, range=self.a1_range(tab)
		).execute()
		return response.get("values", [])

	def append(self, spreadsheet_id, tab, rows):
		"""Append after the last used row (Google Sheets append
		semantics). INSERT_ROWS appends fresh rows only — the write the
		append-only run-block contract (ADR-0009) rests on."""
		return self.service.spreadsheets().values().append(
			spreadsheetId=spreadsheet_id, range=self.a1_range(tab),
			valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
			body={"values": rows},
		).execute()

	def append_run(self, spreadsheet_id, tab, rows, run_id):
		"""Append and reserve the unique Run ID in one atomic Sheets update."""
		from googleapiclient.errors import HttpError

		spreadsheets = self.service.spreadsheets()
		range_id = "scanner_run_" + run_id

		def metadata():
			return spreadsheets.get(
				spreadsheetId=spreadsheet_id,
				fields="sheets(properties(sheetId,title)),namedRanges(namedRangeId)",
			).execute()

		def already_appended(properties):
			return any(item["namedRangeId"] == range_id
				for item in properties.get("namedRanges", []))

		properties = metadata()
		if already_appended(properties):
			return
		sheet_id = next((sheet["properties"]["sheetId"] for sheet in properties["sheets"]
			if sheet["properties"]["title"] == tab), None)
		if sheet_id is None:
			raise ValueError(f"Research tab {tab!r} does not exist")

		cell_rows = [
			{"values": [
				{"userEnteredValue": {"stringValue": value} if isinstance(value, str)
					else {"numberValue": value}}
				for value in row
			]}
			for row in rows
		]
		requests = [
			{"addNamedRange": {"namedRange": {
				"namedRangeId": range_id,
				"name": range_id,
				"range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1,
					"startColumnIndex": 0, "endColumnIndex": 1},
			}}},
			{"appendCells": {"sheetId": sheet_id, "rows": cell_rows, "fields": "userEnteredValue"}},
		]
		try:
			return spreadsheets.batchUpdate(
				spreadsheetId=spreadsheet_id, body={"requests": requests}
			).execute()
		except HttpError as error:
			# A concurrent attempt may have won after the first ID check.
			if error.resp.status not in (400, 409) or not already_appended(metadata()):
				raise


class SheetsClient:
	"""The research-sheet client: read the tab, append run blocks.

	Construct with (spreadsheet id, tab, credentials path) and the
	default Google transport is built from the service-account JSON;
	pass ``transport=`` instead for offline or replayed use — the
	injected transport wins over credentials either way.
	"""

	def __init__(self, spreadsheet_id, tab, credentials_path=None,
			transport=None):
		self.spreadsheet_id = spreadsheet_id
		self.tab = tab
		self.credentials_path = credentials_path
		if transport is not None:
			self.transport = transport
		else:
			self.transport = GoogleSheetsTransport(credentials_path)

	@classmethod
	def from_config(cls, config_path, transport=None):
		"""Build the client from the gitignored key=value config file.

		Reads the spreadsheet id, tab name and service-account path
		(:func:`sheet_config`); pass ``transport=`` to keep offline
		(credential checks then never run).
		"""
		spreadsheet_id, tab, credentials_path = sheet_config(config_path)
		return cls(spreadsheet_id, tab, credentials_path, transport=transport)

	def get_values(self):
		"""Every row of the configured research-sheet tab."""
		return self.transport.get(self.spreadsheet_id, self.tab)

	def append_rows(self, rows):
		"""Append rows after the last used row of the configured tab."""
		return self.transport.append(self.spreadsheet_id, self.tab, rows)

	def append_run(self, rows, run_id):
		"""Append one Run, allowing the same ID to be retried."""
		return self.transport.append_run(self.spreadsheet_id, self.tab, rows, run_id)


def build_run_block(run_date, candidates, run_id=None):
	"""The exact rows of one run block (see GLOSSARY) — a pure function.

	Given the run date and the Candidates in run order, returns the
	list to append: a run-header row carrying the run date, the column
	headers, then one row per Candidate under the CANDIDATE_COLUMNS
	schema. Missing criterion values render as empty strings, never
	None. No I/O happens here; :func:`write_run_block` appends the
	result.
	"""
	header = RUN_HEADER_FORMAT.format(date=_run_date_text(run_date))
	block = [[header], list(CANDIDATE_COLUMNS)]
	if run_id is not None:
		block[0].append("Run ID: " + run_id)
	block.extend(_candidate_row(candidate) for candidate in candidates)
	return block


def write_run_block(client, candidates, run_date=None, run_id=None):
	"""Append the run block for one screening run to the research sheet.

	Builds the block (:func:`build_run_block`) and appends it through
	the client in one append — one dated block per run, after the last
	used row, existing rows untouched (ADR-0009). The run date defaults
	to today.
	"""
	if run_date is None:
		run_date = datetime.date.today()
	rows = build_run_block(run_date, candidates, run_id=run_id)
	if run_id is not None:
		return client.append_run(rows, run_id)
	return client.append_rows(rows)


def _candidate_row(candidate):
	"""One candidate's row: values under the column schema, '' for missing."""
	return [
		"" if candidate.get(key) is None else candidate.get(key)
		for key in CANDIDATE_KEYS
	]


def _run_date_text(run_date):
	"""Render the run date: ISO text for a date, str passthrough else."""
	if hasattr(run_date, "isoformat"):
		return run_date.isoformat()
	return str(run_date)
