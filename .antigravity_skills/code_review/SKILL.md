---
name: code_review
description: "Static analysis, linting, and code quality review for Python, JS, and shell scripts"
version: "1.0.0"
author: "Antigravity Built-in"
tools:
  - lint_python
  - check_syntax
  - analyze_complexity
dependencies:
  pip:
    - pylint
    - flake8
---
# Code Review Skill

Provides automated code quality analysis including linting, syntax checking, and complexity metrics.

## Tools

### `lint_python`
Run Python linting on a file or directory.
- **params**: `{"path": "file_or_dir.py"}`
- Runs flake8/pylint and returns issues

### `check_syntax`  
Verify syntax correctness of a source file.
- **params**: `{"path": "file.py", "language": "python"}`

### `analyze_complexity`
Calculate cyclomatic complexity and report hot spots.
- **params**: `{"path": "file.py"}`

## Usage
Activated when the agent needs to review code quality, find bugs, or ensure coding standards compliance.
