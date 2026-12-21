Feature: Artifact importer security invariants
  Importers reject unsafe artifacts without leaking prompts, documents,
  or outputs. Paths go through domain/paths.py. JSON is depth-capped.

  Scenario Outline: Missing case_id is rejected without leaking secrets
    Given a <kind> artifact that is missing case_id and contains secrets
    When I import that single artifact as <kind>
    Then the import fails
    And the error does not contain artifact secrets

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |
      | ragas-jsonl  |
      | ragas-csv    |

  Scenario Outline: Positional case_id is rejected without leaking secrets
    Given a <kind> artifact whose only id is positional and contains secrets
    When I import that single artifact as <kind>
    Then the import fails
    And the error mentions positional
    And the error does not contain artifact secrets

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |

  Scenario Outline: Duplicate case_id is rejected
    Given a <kind> artifact with duplicate case_id values
    When I import that single artifact as <kind>
    Then the import fails
    And the error mentions duplicate

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |
      | ragas-csv    |

  Scenario Outline: Path traversal is rejected
    Given a <kind> artifact path that traverses with dot-dot
    When I import that single artifact as <kind>
    Then the import fails
    And the error does not contain artifact secrets

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |

  Scenario Outline: Symlink input is rejected without leaking secrets
    Given a <kind> artifact behind a symlink that contains secrets
    When I import that single artifact as <kind>
    Then the import fails
    And the error does not contain artifact secrets

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |
      | ragas-csv    |

  Scenario Outline: Deeply nested JSON is rejected without leaking secrets
    Given a <kind> artifact with JSON nesting deeper than 128
    When I import that single artifact as <kind>
    Then the import fails
    And the error does not contain artifact secrets

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |

  Scenario Outline: Oversize payload is rejected
    Given an oversized <kind> artifact
    When I import that single artifact as <kind>
    Then the import fails
    And the error mentions size

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-csv    |

  Scenario Outline: Huge integer is rejected without leaking digits
    Given a <kind> artifact containing an integer with more than 4300 digits
    When I import that single artifact as <kind>
    Then the import fails
    And the error does not contain the huge integer

    Examples:
      | kind         |
      | promptfoo    |
      | openai-evals |
      | ragas-json   |

  Scenario: Symlink output destination is refused
    Given paired Promptfoo artifacts that improve on holdout
    And an output path that is a symlink
    When I import them as promptfoo with split holdout
    Then the import fails
    And the symlink target is unchanged
    And the error does not contain artifact secrets
