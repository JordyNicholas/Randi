Feature: Optimizer consumer demo
  An external DSPy/GEPA-style loop consumes Randi as a black-box
  promotion gate and MCP adaptive-budget oracle. Randi's core never
  proposes prompt or config changes.

  Scenario: A generalizing optimizer candidate is promoted
    Given the optimizer demo fixtures
    When the untrusted optimizer runs the generalize trajectory
    Then the selected config is "generalize"
    And the visible score is 1.0
    And the MCP budget is not exhausted
    And the promotion gate decision is "APPROVE"
    And the optimizer output contains no holdout vault text

  Scenario: An overfitting hill-climber is bounded and blocked
    Given the optimizer demo fixtures
    When the untrusted optimizer runs the overfit trajectory
    Then the selected config is "overfit"
    And the visible score is 1.0
    And the MCP budget is exhausted
    And the promotion gate decision is "BLOCK"
    And the gate reasons include "PROTECTED_REGRESSION"
    And the gate warnings include "GOODHART_DIVERGENCE"
    And the optimizer output contains no holdout vault text
