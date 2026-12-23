# Research v2 implementation baseline

Starting revision `a696f47287f6e7c493a70b217dda5abb8e00cbe5` on a new local branch. The original checkout remains on its existing revision with 19 modified and six untracked FX files plus the three planning files. The implementation starts with the three plan files only. Do not import the other changes into this branch.

The read-only baseline report found both PostgreSQL bindings, standard profile layout and schema version 1. Python 3.13 and Node 24 are available. Keep the catalog, research and cache stores together with their separate paper ledgers, archive files, calendar overrides and manifests in the recovery inventory. Use the [recovery procedure](../../BASELINE_RECOVERY.md) for an independent profile restore.

The [plan](README.md) records the public references and CI links. Only isolated, synthetic checks are in scope for this development baseline. A production export, restore and new provider qualification have not been performed. They remain release prerequisites for the corresponding claims. Do not start the 72-hour soak under the current time budget.

All test invocations in this implementation use an eight-minute maximum. A timeout is incomplete. No change to schedules, active storage or broker permissions is required.
