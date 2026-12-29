# Copyright (c) 2025 Cortex and contributors. All rights reserved.
# SPDX-License-Identifier: MIT

"""Project setup status for the lazy prompt registry."""

from cortex.tools.config import (
    ProjectConfigStatus,
    get_project_config_status,
)


def should_mount_setup(config: ProjectConfigStatus | None = None) -> bool:
    """Check for pending project setup, including optional integrations."""
    status = config if config is not None else get_project_config_status()
    return (
        not status.memory_bank_initialized
        or not status.structure_configured
        or status.migration_needed
        or not status.tiktoken_cache_available
        or not status.codegraph_configured
    )


__all__ = ["get_project_config_status", "ProjectConfigStatus", "should_mount_setup"]
