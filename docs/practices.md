# Project practices

These apply to every task and every branch.

## Plans

- Every task in a plan names its milestone (for example M0) and links to the PRD section of the
  feature it delivers.

## Documentation is part of the work

- User documentation lives in `docs/user/` and teaches a new user how to use the solution.
- It is written with the feature, on the same branch, not afterwards.
- A task that changes what a user sees, configures or runs is not done until the matching user
  documentation is added or updated.
- A task with no effect on usage says so.

## Definition of done

- The task's checks pass.
- Tests are included and pass.
- User documentation is updated, or the task states why none is needed.
- The PRD is updated if a requirement changed.
- The version number is increased for a milestone task.

## Versions

Version numbers follow PRD section 18.1.

## Branches

- Named `Fresh/<category>/<branch-name>`.
- For a milestone task, the branch name starts with the milestone and task ID, for example
  `Fresh/feature/M0-T1-project-structure`.
- `NewStart` is the stable version. The user manages merges into it.
- `main` is not used in the short term.
