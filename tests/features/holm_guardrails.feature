Feature: Holm-Bonferroni global guardrails
  Multiple named guardrail metrics are tested as one family with
  Holm-Bonferroni multiplicity control. A real regression still
  blocks; a family of null metrics does not.

  Scenario: A real guardrail regression blocks after Holm adjustment
    Given paired holdout results that improve on the primary metric
    And five named guardrail metrics of which one regresses
    When the gate evaluates with those guardrail metrics
    Then the guardrail family decision is BLOCK
    And the reasons include GUARD_REGRESSION
    And the regressing guardrail status is REGRESSION
    And the null guardrails have status PASS

  Scenario: Null guardrails do not false-block
    Given paired holdout results that improve on the primary metric
    And five named guardrail metrics that are unchanged
    When the gate evaluates with those guardrail metrics
    Then the guardrail family decision is APPROVE
    And the reasons do not include GUARD_REGRESSION
    And every guardrail status is PASS
