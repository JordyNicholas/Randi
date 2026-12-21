Feature: Auditable holdout vault rotation
  Rotating a vault mints a new epoch, a new HMAC key, and a fresh
  evaluation budget. Retired epochs stay readable. Overlap is
  fail-closed unless an audited reason is supplied. Holdout
  plaintext never appears in errors or the epoch ledger.

  Scenario: Rotate installs a new epoch with a new HMAC key and fresh budget
    Given a vault directory with an installed holdout epoch
    And the active epoch has consumed one query
    When the operator rotates to a disjoint holdout
    Then the new epoch_id is previous plus one
    And the new hmac_key_id differs from the previous epoch
    And the new epoch query count is 0
    And the previous epoch query count remains 1
    And the previous epoch cases are retained read-only
    And rotation output contains no holdout plaintext

  Scenario: Exact overlap is refused by default without mutating the vault
    Given a vault directory with an installed holdout epoch
    When the operator rotates using the same holdout
    Then rotation fails with overlap_count in the error
    And the epoch ledger still has one epoch
    And rotation output contains no holdout plaintext

  Scenario: Allow-overlap requires a non-empty reason and is audited
    Given a vault directory with an installed holdout epoch
    When the operator rotates with allow-overlap and reason calendar-refresh
    Then rotation succeeds with a recorded override reason
    And vault epochs listing includes the override reason
    And rotation output contains no holdout plaintext

  Scenario: Vault epochs lists active and retired records without plaintext
    Given a vault directory with two disjoint holdout epochs
    When the operator lists vault epochs as json
    Then the listing includes epoch 1 and epoch 2
    And the listing contains no holdout plaintext

  Scenario: Listing epochs on a legacy vault does not mutate the directory
    Given a legacy vault directory with cases.jsonl and no epoch ledger
    When the operator lists vault epochs as json
    Then the listing includes synthesized epoch 1
    And the vault directory files and mtimes are unchanged
    And the listing contains no holdout plaintext

  Scenario: Rotate rolls back on partial failure
    Given a vault directory with an installed holdout epoch
    When rotation fails after writing the new holdout
    Then the vault remains on the previous epoch
    And rotation output contains no holdout plaintext
