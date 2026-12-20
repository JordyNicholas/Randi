Feature: HMAC shingle FPR calibration
  Empirical calibration of VaultFingerprints matching on a labeled
  synthetic corpus. Reports never include plaintext holdout or HMAC
  digests. Results are not a universal production FPR guarantee.

  Scenario: Standard engineering boilerplate does not false-block
    Given calibrated vault fingerprints from the synthetic holdout
    When the inspector inspects standard engineering boilerplate
    Then there is no VAULT_FINGERPRINT block finding

  Scenario: A holdout copy is blocked
    Given calibrated vault fingerprints from the synthetic holdout
    When the inspector inspects a verbatim holdout copy
    Then there is a VAULT_FINGERPRINT block finding
    And inspector findings contain no holdout plaintext

  Scenario: Calibration sweep is deterministic and zero-leak
    Given the synthetic shingle calibration corpus
    When the calibration sweep runs twice
    Then the two sweep reports are identical
    And the reports contain no holdout plaintext
    And the reports contain no HMAC digests

  Scenario Outline: Supplementary variation selectors cannot evade shingle matching
    Given calibrated vault fingerprints from the synthetic holdout
    When the inspector inspects a holdout copy with variation selector <codepoint>
    Then there is a VAULT_FINGERPRINT block finding
    And inspector findings contain no holdout plaintext

    Examples:
      | codepoint |
      | U+E0100   |
      | U+E01EF   |
