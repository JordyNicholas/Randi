Feature: Pre-declared slice evaluation
  Only slices declared in policy are tested. Insufficient n is a
  warning unless strict_slices is true. Undeclared tags cannot be
  shopped after the fact.

  Scenario: A declared slice regression blocks promotion
    Given paired holdout results that improve overall
    And a declared slice with a clear candidate regression
    When the gate evaluates with that slice
    Then the slice gate decision is BLOCK
    And the reasons include SLICE_REGRESSION
    And the slice status is REGRESSION

  Scenario: A declared improving slice passes
    Given paired holdout results tagged with a declared improving slice
    When the gate evaluates with that slice
    Then the slice gate decision is APPROVE
    And the slice status is PASS

  Scenario: Insufficient n is a warning when strict_slices is false
    Given paired holdout results that improve overall
    And a declared slice with fewer cases than min_slice_n
    When the gate evaluates with that slice and strict_slices false
    Then the slice gate decision is APPROVE
    And the warnings include SLICE_INSUFFICIENT_N
    And the slice status is INSUFFICIENT_N

  Scenario: Insufficient n is inconclusive when strict_slices is true
    Given paired holdout results that improve overall
    And a declared slice with fewer cases than min_slice_n
    When the gate evaluates with that slice and strict_slices true
    Then the slice gate decision is INCONCLUSIVE
    And the reasons include SLICE_INSUFFICIENT_N

  Scenario: Undeclared slice tags are ignored
    Given paired holdout results that improve overall
    And undeclared regressing slice tags on some cases
    When the gate evaluates with a different declared slice
    Then the reasons do not include SLICE_REGRESSION
    And the evaluated slice name is the declared name

  Scenario: Infra-errored cases do not satisfy min_slice_n
    Given paired holdout results that improve overall
    And a declared slice whose paired valid n is below min_slice_n because of infra errors
    When the gate evaluates with that slice and strict_slices false
    Then the slice status is INSUFFICIENT_N
    And the slice n_cases equals the paired valid count
