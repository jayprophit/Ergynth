# Technical Specification: Deterministic File Summary Helper

## Goal
Provide a deterministic helper in `fullstack_templates.py` that summarises a mapping of project file paths to text content without changing existing behaviour.

## Requirements
- REQ-1: The system must add a top-level function `summarise_files(files)` to `fullstack_templates.py` returning `{'count': int, 'total_bytes': int, 'paths': sorted list of keys}`.
- REQ-2: The function must compute `total_bytes` using UTF-8 encoding of each content string and must not mutate the input mapping.
- REQ-3: The function must preserve all existing behaviour of `generate_fullstack_files`.

## Acceptance Criteria
- Acceptance test 1 verifies empty input returns `{'count': 0, 'total_bytes': 0, 'paths': []}`.
- Acceptance test 2 verifies multiple files including non-ASCII text return accurate count and UTF-8 byte total.
- Acceptance test 3 verifies unsorted input keys return sorted path output.
- Added unittest file `test_summarise.py` must pass alongside existing baseline tests.

## Constraints
- Must not require external dependencies or credentials.
- Must not modify unrelated functions or behaviour.
