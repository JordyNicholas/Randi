Feature: Bounded worker-pool concurrency for trusted run
  `randi run --max-workers` executes sealed cases concurrently but
  emits a deterministic verdict. Invalid worker counts fail closed.

  Scenario: Four workers match the sequential verdict
    Given a max-workers workspace with a 4-case sealed holdout vault
    And a failing baseline command and an improving delayed candidate
    And a max-workers policy requiring 4 holdout cases
    When I run the trusted gate with 1 worker
    And I run the trusted gate with 4 workers in a sibling workspace
    Then both trusted runs share the same decision
    And both trusted runs share the same per-case identities
    And recorded latency_ms values are finite and non-negative

  Scenario: Invalid max-workers fail closed
    Given a max-workers workspace with a 2-case sealed holdout vault
    And a failing baseline command and an improving delayed candidate
    And a max-workers policy requiring 2 holdout cases
    When I run the trusted gate with 0 workers
    Then the max-workers exit code is 2
    And the max-workers error is content-free
    When I run the trusted gate with 33 workers
    Then the max-workers exit code is 2
    And the max-workers error is content-free
