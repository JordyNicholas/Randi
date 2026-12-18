Feature: GitHub Action, fork policy, and reporting
  M4 refuses untrusted fork events, publishes aggregates-only GitHub
  reports, and maps CLI exit codes onto Actions jobs.

  Scenario: Untrusted fork pull_request fails closed
    Given a GitHub pull_request event from a fork
    When the fork policy is evaluated
    Then holdout execution is denied

  Scenario: pull_request_target fails closed
    Given a GitHub pull_request_target event with an untrusted checkout
    When the fork policy is evaluated
    Then holdout execution is denied

  Scenario: workflow_dispatch with mutable ref fails closed
    Given a GitHub workflow_dispatch event pinned to "main"
    When the fork policy is evaluated
    Then holdout execution is denied

  Scenario: workflow_dispatch with immutable SHA-1 succeeds
    Given a GitHub workflow_dispatch event pinned to a 40-character commit SHA
    When the fork policy is evaluated
    Then holdout execution is allowed

  Scenario: workflow_dispatch with immutable SHA-256 succeeds
    Given a GitHub workflow_dispatch event pinned to a 64-character commit SHA
    When the fork policy is evaluated
    Then holdout execution is allowed

  Scenario: GitHubReporter writes GITHUB_STEP_SUMMARY
    Given a gate report with untrusted metadata
    When the GitHub reporter writes the step summary
    Then the summary file contains the sticky marker
    And the summary leaks no holdout or candidate text

  Scenario: GitHubReporter creates a sticky PR comment
    Given a gate report with untrusted metadata
    And no existing sticky comment
    When the GitHub reporter upserts a sticky comment
    Then a new issue comment is created with the sticky marker

  Scenario: GitHubReporter updates an existing sticky comment
    Given a gate report with untrusted metadata
    And an existing sticky comment
    When the GitHub reporter upserts a sticky comment
    Then the existing issue comment is patched

  Scenario: GitHubReporter maps Check Run conclusions
    Given a gate report with untrusted metadata
    When Check Run conclusions are mapped
    Then APPROVE is success, INCONCLUSIVE is neutral, and BLOCK is failure
    And INCONCLUSIVE is failure when strict is true

  Scenario: Action exit 0 passes
    When the GitHub Action maps CLI exit 0
    Then the Actions job succeeds without a warning

  Scenario: Action exit 10 is a non-blocking warning by default
    When the GitHub Action maps CLI exit 10
    Then the Actions job succeeds with an INCONCLUSIVE warning

  Scenario: Action exit 10 fails when strict is true
    When the GitHub Action maps CLI exit 10 with strict true
    Then the Actions job fails with an INCONCLUSIVE warning

  Scenario: Action exit 20 fails
    When the GitHub Action maps CLI exit 20
    Then the Actions job fails without a warning

  Scenario: Action exit 2 fails
    When the GitHub Action maps CLI exit 2
    Then the Actions job fails without a warning
