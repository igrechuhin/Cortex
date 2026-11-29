"""Reject the legacy agent-originated manual plan block."""

import json

from cortex.tools.files.guarded_mutation_evidence import GuardedMutationEvidence
from cortex.tools.files.guarded_operation_refusal import GuardedOperationRefusal


def reject_manual_block() -> str:
    """Keep old callers actionable without accepting agent-provided approval."""
    refusal = GuardedOperationRefusal(
        "Manual plan blocks require host administrator approval in "
        + "/etc/cortex-plan-holds.json. Use plan(register) to reconcile an approved hold."
    )
    return json.dumps(
        {
            "operation": "mark_blocked",
            **GuardedMutationEvidence().error_fields(refusal),
        }
    )
