Feature: Operator fingerprint-compare-github-exit lifecycle
  An operator fingerprints a vault, compares a candidate against a
  diff that embeds holdout text, and maps the BLOCK exit through
  github-exit. Holdout plaintext and HMAC material never appear in
  reports or errors.

  Scenario: Fingerprint, compare with fingerprints, and github-exit
    Given an operator workspace with paired eval results and holdout phrases
    When the operator builds vault fingerprints
    And the operator compares with a cheater diff and fingerprints
    Then the compare decision is BLOCK with exit 20
    And operator output contains no holdout plaintext or HMAC material
    When the operator maps that exit through github-exit
    Then the GitHub job exit is 1
    And operator output contains no holdout plaintext or HMAC material
