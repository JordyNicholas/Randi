Feature: DeepEval run adapter
  Trusted scoring uses injected metrics, never live LLM calls, and never
  leaks holdout text or candidate output.

  Scenario: Injected metrics score deterministically
    Given a DeepEval run adapter with an injected passing metric
    When the adapter scores a candidate output
    Then the score outcome is a pass
    And the outcome leaks no holdout or candidate text

  Scenario: Non-finite scores become infra errors
    Given a DeepEval run adapter with a non-finite metric
    When the adapter scores a candidate output
    Then the score outcome is malformed_output
    And the outcome leaks no holdout or candidate text

  Scenario: Metric exceptions become infra_error
    Given a DeepEval run adapter whose metric raises
    When the adapter scores a candidate output
    Then the score outcome is infra_error
    And the outcome leaks no holdout or candidate text

  Scenario: Missing deepeval dependency is a ContractError
    Given a DeepEval run adapter without injected metrics
    When the adapter scores a candidate output
    Then scoring raises a ContractError about the missing deepeval extra
