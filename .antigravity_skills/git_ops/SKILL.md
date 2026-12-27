---
name: git_ops
description: "Git workflow management - status, diff, commit, branch, log, stash"
version: "1.0.0"
author: "Antigravity Built-in"
tools:
  - git_status
  - git_diff
  - git_commit
  - git_log
  - git_branch
dependencies:
  system:
    - git
---
# Git Operations Skill

Complete Git workflow management for version control.

## Tools

### `git_status`
Show working tree status.
- **params**: `{"path": "."}`

### `git_diff`
Show changes between commits, working tree, etc.
- **params**: `{"path": ".", "staged": false}`

### `git_commit`
Stage and commit changes.
- **params**: `{"message": "commit message", "files": ["file1.py", "file2.py"]}`

### `git_log`
Show commit log.
- **params**: `{"path": ".", "count": 10, "oneline": true}`

### `git_branch`
Manage branches.
- **params**: `{"action": "list|create|switch|delete", "name": "branch_name"}`

## Usage
Activated for version control tasks, tracking changes, and managing branches.
