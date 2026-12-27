---
name: project_init
description: "Project scaffolding for Python, Node.js, Rust, and general projects"
version: "1.0.0"
author: "Antigravity Built-in"
tools:
  - init_python_project
  - init_node_project
  - init_rust_project
  - init_generic_project
dependencies:
  system:
    - python3
    - node
    - cargo
---
# Project Initialization Skill

Scaffold new projects with best-practice directory structure.

## Tools

### `init_python_project`
Create a Python project with pyproject.toml, src layout, tests, venv.
- **params**: `{"name": "my_project", "path": ".", "style": "src|flat"}`

### `init_node_project`
Create a Node.js project with package.json, src, tests.
- **params**: `{"name": "my_app", "path": ".", "framework": "express|vite|next"}`

### `init_rust_project`
Create a Rust project with cargo.
- **params**: `{"name": "my_crate", "path": ".", "type": "bin|lib"}`

### `init_generic_project`
Create a generic project structure with README, LICENSE, .gitignore.
- **params**: `{"name": "project", "path": ".", "license": "MIT"}`

## Usage
Activated when scaffolding new software projects from scratch.
