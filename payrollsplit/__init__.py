"""Payroll Split prototype: read any payroll document, split payroll bank withdrawals into accounting lines."""
from .pipeline import apply_overrides, run, run_files  # noqa: F401
from .extract import extract_file  # noqa: F401
from .bank import BankTxn, parse_bank_csv  # noqa: F401

__version__ = "0.1.0"
