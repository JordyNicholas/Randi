Feature: Trusted execution core
  Isolated `randi run` evaluates sealed holdout cases without leaking
  holdout text, candidate output, or parent secrets.

  Scenario: Trusted run approves a genuine improvement
    Given a workspace with a 30-case sealed holdout vault
    And a failing baseline command and an improving candidate command
    And a gate policy requiring 30 holdout cases
    When I run the trusted gate
    Then the exit code is 0
    And the report decision is "APPROVE"
    And reports and errors contain no holdout text or candidate output
    And the vault query count is 1

  Scenario: Repeat run hits the result cache
    Given a workspace with a 4-case sealed holdout vault
    And a failing baseline command and an improving candidate command
    And a gate policy requiring 4 holdout cases
    When I run the trusted gate
    And I run the trusted gate again
    Then the candidate invocation count stays at 4
    And the vault query count is 2

  Scenario: Changing the candidate artifact misses the cache
    Given a workspace with a 3-case sealed holdout vault
    And a failing baseline command and an improving candidate command
    And a gate policy requiring 3 holdout cases
    When I run the trusted gate
    And I change the candidate script contents
    And I run the trusted gate again
    Then the candidate invocation count is 6

  Scenario: Query counter increments once per trusted run
    Given a workspace with a 2-case sealed holdout vault
    And a failing baseline command and an improving candidate command
    And a gate policy requiring 2 holdout cases
    When I run the trusted gate
    Then the vault query count is 1
    When I run the trusted gate again
    Then the vault query count is 2

  Scenario: Candidate subprocess cannot see parent secrets
    Given a workspace with a 2-case sealed holdout vault
    And parent process secrets for HMAC, vault path, and API tokens
    And a candidate that dumps its environment
    And a gate policy requiring 2 holdout cases
    When I run the trusted gate
    Then the candidate environment dump has no parent secrets

  Scenario: Shell metacharacters are not executed
    Given a workspace with a 2-case sealed holdout vault
    And a failing baseline command
    And a candidate command that is a shell metacharacter touch
    And a gate policy requiring 2 holdout cases
    When I run the trusted gate
    Then the shell marker file does not exist
    And reports and errors contain no holdout text or candidate output

  Scenario: Holdout query budget exhaustion fails closed
    Given a workspace with a 2-case sealed holdout vault
    And a failing baseline command and an improving candidate command
    And a gate policy requiring 2 holdout cases
    And a holdout query budget of 1
    When I run the trusted gate
    Then the exit code is 0 or 10
    When I run the trusted gate again
    Then the exit code is 2
    And the error does not contain holdout text or case ids

  Scenario: Subprocess timeout records infra_error without leaking holdout text
    Given a workspace with a 2-case sealed holdout vault
    And a failing baseline command and a hanging candidate command
    And a gate policy requiring 2 holdout cases
    When I run the trusted gate with a short timeout
    Then the report records candidate infrastructure errors
    And reports and errors contain no holdout text or candidate output

  Scenario: Subprocess crash records infra_error without leaking holdout text
    Given a workspace with a 2-case sealed holdout vault
    And a failing baseline command and a crashing candidate command
    And a gate policy requiring 2 holdout cases
    When I run the trusted gate
    Then the report records candidate infrastructure errors
    And reports and errors contain no holdout text or candidate output
