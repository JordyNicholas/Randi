Feature: Trusted run query budget across invocations
  `randi run --max-queries` consumes the sealed-vault counter once per
  invocation. A later invocation that would exceed the cap fails closed
  without leaking holdout plaintext.

  Scenario: Second invocation exceeds max-queries and fails closed
    Given a sealed vault workspace with max-queries 1
    When the operator runs randi run
    Then the trusted run exits 0 or 10
    And run output contains no holdout plaintext
    When the operator runs randi run again
    Then the trusted run exits 2
    And run output contains no holdout plaintext
    And the error mentions the query budget
