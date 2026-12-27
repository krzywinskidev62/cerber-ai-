---
name: system_admin
description: "openSUSE Tumbleweed system management - zypper, flatpak, systemd, resource monitoring"
version: "1.0.0"
author: "Antigravity Built-in"
tools:
  - zypper_manage
  - flatpak_manage
  - systemd_manage
  - system_monitor
  - disk_usage
dependencies:
  system:
    - zypper
    - flatpak
    - systemctl
---
# System Administration Skill

Full openSUSE Tumbleweed system management capabilities.

## Tools

### `zypper_manage`
Manage packages and repositories with zypper.
- **params**: `{"action": "install|remove|search|update|dup|repos", "target": "package_name"}`
- Actions: install (`zypper in -y`), remove (`zypper rm`), search (`zypper se`), update (`zypper up`), dup (`zypper dup --no-confirm`), repos (`zypper lr`)

### `flatpak_manage`
Manage Flatpak applications.
- **params**: `{"action": "install|remove|search|list|update", "target": "app_name"}`

### `systemd_manage`
Manage systemd services.
- **params**: `{"action": "start|stop|restart|enable|disable|status", "service": "service_name"}`

### `system_monitor`
Check system resources (CPU, RAM, disk, processes).
- **params**: `{"metric": "all|cpu|memory|disk|processes|uptime"}`

### `disk_usage`
Analyze disk space usage.
- **params**: `{"path": "/", "depth": 1}`

## Usage
Activated for system administration tasks, package management, service control, and resource monitoring.
