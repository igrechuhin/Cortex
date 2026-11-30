"""Expose the category and current reason on archive-aware Plan reads."""

from pathlib import Path

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_archive_category import reversible_archive_category
from cortex.tools.plans.completion_transaction_io import read_required_text
from cortex.tools.plans.completion_transaction_models import ReversibleArchiveAction
from cortex.tools.plans.crud_models import GetPlanResult
from cortex.tools.plans.reversible_archive_paths import reversible_archive_paths
from cortex.tools.plans.reversible_archive_prepare import read_archive_history


def annotate_archive_result(
    root: Path, path: Path, result: GetPlanResult
) -> GetPlanResult:
    """Report advisory lifecycle history without accepting it as authority."""
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    category = reversible_archive_category(path.relative_to(plans).as_posix())
    if category is None:
        return result
    result.archive_category = category
    try:
        _, _, history = reversible_archive_paths(root, path.name, category)
        last = read_archive_history(
            read_required_text(history, root, exact=True)
        ).records[-1]
    except (OSError, ValueError):
        return result
    if (
        last.request.plan_file_name == path.name
        and last.request.category == category
        and last.request.action == ReversibleArchiveAction.ARCHIVE
    ):
        result.archive_reason = last.request.reason
    return result
